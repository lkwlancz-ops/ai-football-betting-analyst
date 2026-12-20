"""Confidence Score 0–100 = spoľahlivosť analýzy, NIE pravdepodobnosť výhry.

Zložky (váhy):
- úplnosť dát 35 %   (história tímov, štatistiky, xG, kurzy, zostavy, absencie)
- čerstvosť dát 20 % (zostavy/absencie z posledných 24 h, aktuálne kurzy)
- zhoda modelov 20 % (Dixon-Coles vs Elo vs ML)
- historická kalibrácia 15 % (ECE modelu v danej lige)
- veľkosť vzorky 10 % (počet zápasov tímov v modeli)
"""
from __future__ import annotations


def band(score: int) -> str:
    if score >= 90:
        return "Veľmi vysoká kvalita dát"
    if score >= 80:
        return "Vysoká"
    if score >= 70:
        return "Dobrá"
    if score >= 60:
        return "Priemerná"
    return "Nízka"


def compute_confidence(
    *,
    has_history_home: bool,
    has_history_away: bool,
    has_shot_stats: bool,
    has_xg: bool,
    has_odds: bool,
    has_lineups: bool,
    has_injury_data: bool,
    odds_age_hours: float | None,
    injuries_age_hours: float | None,
    model_disagreement: float,  # max. absolútny rozdiel 1X2 pravdepodobností medzi modelmi
    league_ece: float | None,
    min_team_matches: int,
) -> dict:
    completeness = (
        0.25 * has_history_home
        + 0.25 * has_history_away
        + 0.10 * has_shot_stats
        + 0.10 * has_xg
        + 0.15 * has_odds
        + 0.05 * has_lineups
        + 0.10 * has_injury_data
    )
    fresh_parts = []
    fresh_parts.append(1.0 if odds_age_hours is not None and odds_age_hours <= 6 else 0.5 if odds_age_hours is not None and odds_age_hours <= 24 else 0.0)
    fresh_parts.append(1.0 if injuries_age_hours is not None and injuries_age_hours <= 24 else 0.3 if injuries_age_hours is not None else 0.0)
    freshness = sum(fresh_parts) / len(fresh_parts)
    agreement = max(0.0, 1.0 - model_disagreement / 0.20)  # 20 p.b. rozdiel = 0
    calibration = 0.5 if league_ece is None else max(0.0, 1.0 - league_ece / 0.08)
    sample = min(min_team_matches / 60.0, 1.0)

    parts = {
        "completeness": round(completeness * 35, 1),
        "freshness": round(freshness * 20, 1),
        "model_agreement": round(agreement * 20, 1),
        "calibration": round(calibration * 15, 1),
        "sample_size": round(sample * 10, 1),
    }
    score = int(round(sum(parts.values())))
    return {"score": score, "band": band(score), "breakdown": parts}


def risk_level(confidence: int, probability: float | None, price: float | None) -> str:
    """Rizikovosť tipu: kombinácia spoľahlivosti a variancie kurzu."""
    if confidence < 60:
        return "vysoká"
    if price is not None and price >= 3.0:
        return "vysoká" if confidence < 80 else "stredná"
    if price is not None and price >= 2.2:
        return "stredná"
    return "nízka" if confidence >= 75 else "stredná"
