"""Player Availability Model.

Odhad, o koľko absencie oslabia útok/obranu tímu:
- dôležitosť hráča = podiel na góloch+asistenciách tímu v sezóne (z player_match_stats / API-Football),
- útok tímu × (1 − coef × súčet podielov chýbajúcich hráčov), strop −25 %,
- chýbajúci brankár/obranca s veľkým počtom minút zvyšuje očakávané góly súpera,
- ak štatistiky hráčov nie sú k dispozícii, každá potvrdená absencia = −1,5 % (strop −8 %) – konzervatívny prior.
`coef` (predvolene 0,6) je v Settings a vyhodnocovanie ho porovnáva so skutočným dopadom.
Pochybní hráči (doubtful) sa počítajú polovičnou váhou.
"""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Injury, Match, Player, PlayerMatchStats
from app.services.settings_store import get_effective_settings


def _player_shares(db: Session, team_id: int, season_matches: list[int]) -> dict[str, dict]:
    if not season_matches:
        return {}
    rows = db.execute(
        select(Player.name, Player.position, func.sum(PlayerMatchStats.goals), func.sum(PlayerMatchStats.assists),
               func.sum(PlayerMatchStats.minutes))
        .join(Player, Player.id == PlayerMatchStats.player_id)
        .where(PlayerMatchStats.team_id == team_id, PlayerMatchStats.match_id.in_(season_matches))
        .group_by(Player.name, Player.position)
    ).all()
    total_ga = sum((g or 0) + (a or 0) for _, _, g, a, _ in rows) or 1
    max_min = max((mins or 0) for *_, mins in rows) if rows else 1
    return {name.lower(): {"share": ((g or 0) + (a or 0)) / total_ga, "position": pos, "minutes_share": (mins or 0) / max(max_min, 1)}
            for name, pos, g, a, mins in rows}


def availability_adjustment(db: Session, match: Match) -> dict:
    s = get_effective_settings(db)
    coef = float(s.get("availability_coef", 0.6))
    out = {"home_attack_mult": 1.0, "away_attack_mult": 1.0, "home_defence_mult": 1.0, "away_defence_mult": 1.0, "absences": []}
    injuries = db.scalars(select(Injury).where(Injury.match_id == match.id, Injury.status == "active")).all()
    if not injuries:
        return out
    season_ids = db.scalars(select(Match.id).where(Match.competition_id == match.competition_id, Match.season == match.season,
                                                   Match.status == "finished")).all()
    for side, team_id in (("home", match.home_team_id), ("away", match.away_team_id)):
        shares = _player_shares(db, team_id, list(season_ids))
        att_loss, def_loss, generic = 0.0, 0.0, 0
        for inj in [i for i in injuries if i.team_id == team_id]:
            w = 0.5 if inj.absence_type == "doubtful" else 1.0
            info = shares.get(inj.player_name.lower())
            impact = None
            if info:
                att_loss += w * coef * info["share"]
                if (info["position"] or "").lower().startswith(("g", "d")) and info["minutes_share"] > 0.6:
                    def_loss += w * (0.06 if (info["position"] or "").lower().startswith("g") else 0.03)
                impact = round(info["share"], 3)
            else:
                generic += w
            out["absences"].append({"team": side, "player": inj.player_name, "type": inj.absence_type, "reason": inj.reason,
                                    "source": inj.source, "fetched_at": inj.fetched_at.isoformat(), "reliability": inj.reliability,
                                    "goal_involvement_share": impact})
        att_loss += min(generic * 0.015, 0.08)
        out[f"{side}_attack_mult"] = max(1.0 - att_loss, 0.75)
        # oslabená obrana = vyššie lambdy súpera
        out[f"{side}_defence_mult"] = min(1.0 + def_loss, 1.15)
    return out
