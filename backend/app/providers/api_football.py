"""API-Football (api-sports.io) – zápasy, výsledky, štatistiky, zostavy, zranenia a kurzy pre všetky ligy
vrátane Niké ligy a 2. ligy.

Potrebné nakonfigurovať: API_FOOTBALL_KEY (https://dashboard.api-football.com).
Free plán: 100 požiadaviek/deň a obmedzené sezóny; Pro: 7 500/deň.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone

import httpx

from app.config import get_settings
from app.providers.base import InjuryRecord, MatchRecord, OddsRecord, ProviderError, TeamStatsRecord

BASE_URL = "https://v3.football.api-sports.io"
SOURCE = "api-football"

FINISHED = {"FT", "AET", "PEN"}
LIVE = {"1H", "HT", "2H", "ET", "BT", "P", "LIVE", "INT", "SUSP"}
POSTPONED = {"PST", "CANC", "ABD", "AWD", "WO"}


class ApiFootball:
    def __init__(self, api_key: str | None = None):
        self.api_key = api_key or get_settings().api_football_key
        if not self.api_key:
            raise ProviderError("Chýba API_FOOTBALL_KEY – nastav ho v .env (server).")
        self.client = httpx.Client(base_url=BASE_URL, headers={"x-apisports-key": self.api_key}, timeout=30)

    def _get(self, path: str, **params) -> list[dict]:
        results: list[dict] = []
        page = 1
        while True:
            if page > 1:
                params["page"] = page
            try:
                r = self.client.get(path, params=params)
                r.raise_for_status()
            except httpx.HTTPError as e:
                raise ProviderError(f"API-Football {path}: {e}") from e
            data = r.json()
            errors = data.get("errors")
            if errors and (isinstance(errors, dict) and errors or isinstance(errors, list) and errors):
                raise ProviderError(f"API-Football {path}: {errors}")
            results.extend(data.get("response", []))
            paging = data.get("paging") or {}
            if paging.get("current", 1) >= paging.get("total", 1):
                break
            page += 1
            time.sleep(0.3)
        return results

    # ------------------------------------------------------------------ ligy
    def find_league(self, country: str, name_contains: str) -> int | None:
        for item in self._get("/leagues", country=country):
            if name_contains.lower() in item["league"]["name"].lower():
                return int(item["league"]["id"])
        return None

    def status(self) -> dict:
        r = self.client.get("/status")
        r.raise_for_status()
        return r.json().get("response", {})

    # ------------------------------------------------------------------ zápasy
    def fixtures(self, league_id: int, season: int, competition_code: str, **filters) -> list[MatchRecord]:
        items = self._get("/fixtures", league=league_id, season=season, **filters)
        return [self._to_match(i, competition_code, season) for i in items]

    def fixtures_by_date(self, league_id: int, season: int, date: str, competition_code: str) -> list[MatchRecord]:
        return self.fixtures(league_id, season, competition_code, date=date)

    def _to_match(self, item: dict, competition_code: str, season: int) -> MatchRecord:
        fx, teams, goals, score = item["fixture"], item["teams"], item["goals"], item.get("score", {})
        short = fx["status"]["short"]
        status = "finished" if short in FINISHED else "live" if short in LIVE else "postponed" if short in POSTPONED else "scheduled"
        ht = score.get("halftime") or {}
        return MatchRecord(
            competition_code=competition_code,
            season=f"{season}/{season + 1}",
            kickoff_utc=datetime.fromisoformat(fx["date"]).astimezone(timezone.utc),
            home_team=teams["home"]["name"],
            away_team=teams["away"]["name"],
            status=status,
            home_goals=goals["home"] if status == "finished" else None,
            away_goals=goals["away"] if status == "finished" else None,
            ht_home_goals=ht.get("home") if status == "finished" else None,
            ht_away_goals=ht.get("away") if status == "finished" else None,
            round=item.get("league", {}).get("round"),
            provider=SOURCE,
            provider_match_id=str(fx["id"]),
            home_provider_id=str(teams["home"]["id"]),
            away_provider_id=str(teams["away"]["id"]),
            reliability=0.9,
        )

    def fixture_statistics(self, fixture_id: str) -> dict[str, TeamStatsRecord]:
        out: dict[str, TeamStatsRecord] = {}
        for t in self._get("/fixtures/statistics", fixture=fixture_id):
            s = {x["type"]: x["value"] for x in t["statistics"]}

            def pct(v):
                return float(str(v).rstrip("%")) if v not in (None, "") else None

            out[str(t["team"]["id"])] = TeamStatsRecord(
                shots=s.get("Total Shots"), shots_on_target=s.get("Shots on Goal"), corners=s.get("Corner Kicks"),
                fouls=s.get("Fouls"), yellow_cards=s.get("Yellow Cards"), red_cards=s.get("Red Cards"),
                possession=pct(s.get("Ball Possession")), pass_accuracy=pct(s.get("Passes %")),
                xg=float(s["expected_goals"]) if s.get("expected_goals") not in (None, "") else None,
            )
        return out

    def lineups(self, fixture_id: str) -> list[dict]:
        out = []
        for t in self._get("/fixtures/lineups", fixture=fixture_id):
            for p in t.get("startXI", []):
                out.append({"team_provider_id": str(t["team"]["id"]), "team": t["team"]["name"],
                            "player": p["player"]["name"], "player_provider_id": str(p["player"]["id"]), "is_starter": True})
            for p in t.get("substitutes", []):
                out.append({"team_provider_id": str(t["team"]["id"]), "team": t["team"]["name"],
                            "player": p["player"]["name"], "player_provider_id": str(p["player"]["id"]), "is_starter": False})
        return out

    def injuries(self, fixture_id: str) -> list[InjuryRecord]:
        out = []
        for i in self._get("/injuries", fixture=fixture_id):
            typ = (i["player"].get("type") or "").lower()
            reason = i["player"].get("reason")
            absence = "suspension" if "suspend" in (reason or "").lower() or "card" in (reason or "").lower() else (
                "doubtful" if "question" in typ or "doubt" in typ else "injury")
            out.append(InjuryRecord(team=i["team"]["name"], player_name=i["player"]["name"], absence_type=absence,
                                    reason=reason, provider_player_id=str(i["player"]["id"]),
                                    provider_team_id=str(i["team"]["id"])))
        return out

    def player_season_stats(self, team_id: str, season: int) -> list[dict]:
        out = []
        for p in self._get("/players", team=team_id, season=season):
            st = (p.get("statistics") or [{}])[0]
            games, goals = st.get("games", {}), st.get("goals", {})
            out.append({
                "provider_player_id": str(p["player"]["id"]), "name": p["player"]["name"],
                "position": games.get("position"), "minutes": games.get("minutes") or 0,
                "appearances": games.get("appearences") or 0, "goals": goals.get("total") or 0,
                "assists": goals.get("assists") or 0, "rating": float(games["rating"]) if games.get("rating") else None,
            })
        return out

    # ------------------------------------------------------------------ kurzy
    def odds(self, fixture_id: str) -> list[OddsRecord]:
        now = datetime.now(timezone.utc)
        out: list[OddsRecord] = []
        for item in self._get("/odds", fixture=fixture_id):
            for bm in item.get("bookmakers", []):
                for bet in bm.get("bets", []):
                    name = bet["name"]
                    for v in bet.get("values", []):
                        try:
                            price = float(v["odd"])
                        except (TypeError, ValueError):
                            continue
                        val = str(v["value"])
                        rec = None
                        if name == "Match Winner":
                            rec = OddsRecord(bm["name"], "1X2", {"Home": "H", "Draw": "D", "Away": "A"}.get(val, val), price)
                        elif name == "Goals Over/Under":
                            side, _, line = val.partition(" ")
                            if line in ("1.5", "2.5", "3.5"):
                                rec = OddsRecord(bm["name"], "OU", side.upper(), price, float(line))
                        elif name == "Both Teams Score":
                            rec = OddsRecord(bm["name"], "BTTS", val.upper(), price)
                        elif name == "Double Chance":
                            rec = OddsRecord(bm["name"], "DC", {"Home/Draw": "1X", "Home/Away": "12", "Draw/Away": "X2"}.get(val, val), price)
                        if rec:
                            rec.captured_at = now
                            out.append(rec)
        return out
