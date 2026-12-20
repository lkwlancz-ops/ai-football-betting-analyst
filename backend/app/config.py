"""Konfigurácia aplikácie. Všetky tajné kľúče sa čítajú výhradne z environment variables."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://afba:afba@localhost:5432/afba"
    redis_url: str = "redis://localhost:6379/0"
    timezone: str = "Europe/Bratislava"

    # Prístup do aplikácie (jeden používateľ)
    app_password: str = "change-me"
    secret_key: str = "change-me-too"

    # Externé API (voliteľné, bez nich beží história z football-data.co.uk)
    api_football_key: str | None = None
    odds_api_key: str | None = None
    anthropic_api_key: str | None = None

    model_dir: str = "./model_store"

    # Value betting – predvolené kritériá (prepisujú sa v Settings v aplikácii)
    min_ev_top: float = 0.04
    min_ev_other: float = 0.07
    min_confidence: int = 70
    min_odds: float = 1.40
    max_odds: float = 5.00
    max_edge_vs_market: float = 0.15
    max_tips_per_day: int = 5
    kelly_fraction: float = 0.25
    max_stake_pct: float = 0.02
    max_daily_exposure_pct: float = 0.06


@lru_cache
def get_settings() -> Settings:
    return Settings()
