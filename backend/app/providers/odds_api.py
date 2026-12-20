"""The Odds API – aktuálne kurzy (Pinnacle, Betfair, Unibet …) pre top ligy. Slúži na EV a CLV.

Potrebné nakonfigurovať: ODDS_API_KEY (https://the-odds-api.com). Free: 500 kreditov/mesiac.
"""
from __future__ import annotations

from datetime import datetime, timezone

import httpx

from app.config import get_settings
from app.providers.base import OddsRecord, ProviderError

BASE_URL = "https://api.the-odds-api.com/v4"
SOURCE = "the-odds-api"


def fetch_odds(sport_key: str, api_key: str | None = None) -> list[dict]:
    """Vráti [{home_team, away_team, kickoff_utc, odds: [OddsRecord]}]."""
    key = api_key or get_settings().odds_api_key
    if not key:
        raise ProviderError("Chýba ODDS_API_KEY – nastav ho v .env (server).")
    try:
        r = httpx.get(
            f"{BASE_URL}/sports/{sport_key}/odds",
            params={"apiKey": key, "regions": "eu,uk", "markets": "h2h,totals", "oddsFormat": "decimal"},
            timeout=30,
        )
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise ProviderError(f"The Odds API: {e}") from e
    now = datetime.now(timezone.utc)
    events = []
    for ev in r.json():
        odds: list[OddsRecord] = []
        for bm in ev.get("bookmakers", []):
            for mk in bm.get("markets", []):
                for o in mk.get("outcomes", []):
                    if mk["key"] == "h2h":
                        sel = "H" if o["name"] == ev["home_team"] else "A" if o["name"] == ev["away_team"] else "D"
                        odds.append(OddsRecord(bm["title"], "1X2", sel, float(o["price"]), captured_at=now))
                    elif mk["key"] == "totals" and o.get("point") in (1.5, 2.5, 3.5):
                        odds.append(OddsRecord(bm["title"], "OU", o["name"].upper(), float(o["price"]), float(o["point"]), captured_at=now))
        events.append({
            "home_team": ev["home_team"],
            "away_team": ev["away_team"],
            "kickoff_utc": datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00")),
            "odds": odds,
        })
    return events
