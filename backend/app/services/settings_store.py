"""Nastavenia aplikácie: predvolené hodnoty z env, prepísateľné v databáze (sekcia Settings)."""
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import AppSetting

EDITABLE = {
    "min_ev_top": float, "min_ev_other": float, "min_confidence": int, "min_odds": float, "max_odds": float,
    "max_edge_vs_market": float, "max_tips_per_day": int, "kelly_fraction": float, "max_stake_pct": float,
    "max_daily_exposure_pct": float, "availability_coef": float, "news_feeds": list,
}
DEFAULT_FEEDS = ["https://feeds.bbci.co.uk/sport/football/rss.xml"]


def get_effective_settings(db: Session) -> dict:
    base = get_settings()
    out = {k: getattr(base, k) for k in EDITABLE if hasattr(base, k)}
    out.setdefault("availability_coef", 0.6)
    out.setdefault("news_feeds", DEFAULT_FEEDS)
    row = db.get(AppSetting, "user")
    if row:
        out.update({k: v for k, v in row.value.items() if k in EDITABLE})
    out["kelly_fraction"] = min(float(out["kelly_fraction"]), 0.25)  # nikdy viac ako 0,25 Kelly
    return out


def update_settings(db: Session, values: dict) -> dict:
    clean = {}
    for k, v in values.items():
        if k in EDITABLE and v is not None:
            clean[k] = EDITABLE[k](v) if EDITABLE[k] is not list else list(v)
    if "kelly_fraction" in clean:
        clean["kelly_fraction"] = max(0.0, min(clean["kelly_fraction"], 0.25))
    if "max_stake_pct" in clean:
        clean["max_stake_pct"] = max(0.0, min(clean["max_stake_pct"], 0.05))
    row = db.get(AppSetting, "user")
    if row is None:
        row = AppSetting(key="user", value={})
        db.add(row)
    row.value = {**row.value, **clean}
    db.commit()
    return get_effective_settings(db)
