"""Spoločné rozhranie pre poskytovateľov dát. Každý adaptér vracia normalizované záznamy."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class OddsRecord:
    bookmaker: str
    market: str  # 1X2 / OU / BTTS / DC
    selection: str
    price: float
    line: float | None = None
    is_opening: bool = False
    is_closing: bool = False
    captured_at: datetime | None = None


@dataclass
class TeamStatsRecord:
    shots: int | None = None
    shots_on_target: int | None = None
    corners: int | None = None
    fouls: int | None = None
    yellow_cards: int | None = None
    red_cards: int | None = None
    possession: float | None = None
    pass_accuracy: float | None = None
    xg: float | None = None


@dataclass
class MatchRecord:
    competition_code: str
    season: str
    kickoff_utc: datetime
    home_team: str
    away_team: str
    status: str = "scheduled"
    home_goals: int | None = None
    away_goals: int | None = None
    ht_home_goals: int | None = None
    ht_away_goals: int | None = None
    round: str | None = None
    provider: str = "unknown"
    provider_match_id: str | None = None
    home_provider_id: str | None = None
    away_provider_id: str | None = None
    home_stats: TeamStatsRecord | None = None
    away_stats: TeamStatsRecord | None = None
    odds: list[OddsRecord] = field(default_factory=list)
    reliability: float = 0.9


@dataclass
class InjuryRecord:
    team: str
    player_name: str
    absence_type: str
    reason: str | None
    provider_player_id: str | None = None
    provider_team_id: str | None = None


class ProviderError(RuntimeError):
    pass


def normalize_name(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b(fc|cf|afc|ac|as|ss|sc|fk|mfk|msk|sk|ssc|cd|ud|rcd|real club|calcio|1\.)\b", " ", s)
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()
