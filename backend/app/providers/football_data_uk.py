"""football-data.co.uk – bezplatné historické výsledky, štatistiky a kurzy (vrátane záverečných) pre top ligy.

Zdroj: https://www.football-data.co.uk  (CSV, žiadny API kľúč)
- história: /mmz4281/{YYZZ}/{kód}.csv   napr. 2425/E0.csv
- nadchádzajúce zápasy s kurzami: /fixtures.csv
Pinnacle (PS*) používame ako ostrý trh; PSC* sú záverečné kurzy pre CLV.
"""
from __future__ import annotations

import io
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import httpx
import pandas as pd

from app.providers.base import MatchRecord, OddsRecord, ProviderError, TeamStatsRecord

BASE_URL = "https://www.football-data.co.uk"
UK = ZoneInfo("Europe/London")
SOURCE = "football-data.co.uk"


def season_code(start_year: int) -> str:
    return f"{start_year % 100:02d}{(start_year + 1) % 100:02d}"


def _get_csv(url: str) -> pd.DataFrame:
    try:
        r = httpx.get(url, timeout=30, follow_redirects=True, headers={"User-Agent": "afba/1.0"})
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise ProviderError(f"football-data.co.uk: {e}") from e
    text = r.content.decode("utf-8-sig", errors="replace")
    return pd.read_csv(io.StringIO(text), on_bad_lines="skip")


def _num(row, col, cast=float):
    v = row.get(col)
    if v is None or (isinstance(v, float) and pd.isna(v)) or v == "":
        return None
    try:
        return cast(v)
    except (TypeError, ValueError):
        return None


def _kickoff(row) -> datetime | None:
    d = str(row.get("Date", "")).strip()
    if not d or d == "nan":
        return None
    t = str(row.get("Time", "15:00")).strip()
    if t in ("", "nan"):
        t = "15:00"
    for fmt in ("%d/%m/%Y %H:%M", "%d/%m/%y %H:%M"):
        try:
            return datetime.strptime(f"{d} {t}", fmt).replace(tzinfo=UK).astimezone(timezone.utc)
        except ValueError:
            continue
    return None


def _odds(row, closing_available: bool) -> list[OddsRecord]:
    out: list[OddsRecord] = []

    def add(book, market, sel, col, line=None, closing=False):
        p = _num(row, col)
        if p and p > 1.0:
            out.append(OddsRecord(book, market, sel, p, line, is_opening=not closing, is_closing=closing))

    for book, prefix in (("Pinnacle", "PS"), ("Bet365", "B365"), ("Average", "Avg"), ("Max", "Max")):
        add(book, "1X2", "H", f"{prefix}H")
        add(book, "1X2", "D", f"{prefix}D")
        add(book, "1X2", "A", f"{prefix}A")
        if closing_available:
            add(book, "1X2", "H", f"{prefix}CH", closing=True)
            add(book, "1X2", "D", f"{prefix}CD", closing=True)
            add(book, "1X2", "A", f"{prefix}CA", closing=True)
    for book, pre, prec in (("Pinnacle", "P", "PC"), ("Bet365", "B365", "B365C"), ("Average", "Avg", "AvgC"), ("Max", "Max", "MaxC")):
        add(book, "OU", "OVER", f"{pre}>2.5", 2.5)
        add(book, "OU", "UNDER", f"{pre}<2.5", 2.5)
        if closing_available:
            add(book, "OU", "OVER", f"{prec}>2.5", 2.5, closing=True)
            add(book, "OU", "UNDER", f"{prec}<2.5", 2.5, closing=True)
    return out


def parse_frame(df: pd.DataFrame, competition_code: str, season: str, finished: bool) -> list[MatchRecord]:
    records: list[MatchRecord] = []
    closing_available = "PSCH" in df.columns or "AvgCH" in df.columns
    for _, row in df.iterrows():
        row = row.to_dict()
        ko = _kickoff(row)
        if ko is None or not row.get("HomeTeam") or str(row.get("HomeTeam")) == "nan":
            continue
        hg, ag = _num(row, "FTHG", int), _num(row, "FTAG", int)
        rec = MatchRecord(
            competition_code=competition_code,
            season=season,
            kickoff_utc=ko,
            home_team=str(row["HomeTeam"]).strip(),
            away_team=str(row["AwayTeam"]).strip(),
            status="finished" if finished and hg is not None else "scheduled",
            home_goals=hg if finished else None,
            away_goals=ag if finished else None,
            ht_home_goals=_num(row, "HTHG", int) if finished else None,
            ht_away_goals=_num(row, "HTAG", int) if finished else None,
            provider=SOURCE,
            reliability=0.95,
            odds=_odds(row, closing_available and finished),
        )
        if finished:
            rec.home_stats = TeamStatsRecord(
                shots=_num(row, "HS", int), shots_on_target=_num(row, "HST", int), corners=_num(row, "HC", int),
                fouls=_num(row, "HF", int), yellow_cards=_num(row, "HY", int), red_cards=_num(row, "HR", int),
            )
            rec.away_stats = TeamStatsRecord(
                shots=_num(row, "AS", int), shots_on_target=_num(row, "AST", int), corners=_num(row, "AC", int),
                fouls=_num(row, "AF", int), yellow_cards=_num(row, "AY", int), red_cards=_num(row, "AR", int),
            )
        records.append(rec)
    return records


def fetch_season(fd_code: str, competition_code: str, start_year: int) -> list[MatchRecord]:
    df = _get_csv(f"{BASE_URL}/mmz4281/{season_code(start_year)}/{fd_code}.csv")
    return parse_frame(df, competition_code, f"{start_year}/{start_year + 1}", finished=True)


def fetch_fixtures(fd_codes: dict[str, str]) -> list[MatchRecord]:
    """fd_codes: {kód FD -> kód súťaže}. Vráti nadchádzajúce zápasy s aktuálnymi kurzami."""
    df = _get_csv(f"{BASE_URL}/fixtures.csv")
    if "Div" not in df.columns:
        return []
    out: list[MatchRecord] = []
    now = datetime.now(timezone.utc)
    season_start = now.year if now.month >= 7 else now.year - 1
    for fd_code, comp_code in fd_codes.items():
        part = df[df["Div"] == fd_code]
        for rec in parse_frame(part, comp_code, f"{season_start}/{season_start + 1}", finished=False):
            for o in rec.odds:
                o.is_opening = False
                o.captured_at = now
            out.append(rec)
    return out
