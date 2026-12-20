"""Vytvorenie schémy, append-only triggerov a základných súťaží.

Spustenie: python -m app.init_db
"""
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import Base, engine
from app import models  # noqa: F401  (registruje tabuľky)
from app.models import BankrollAccount, Competition

# Ligy sú konfigurácia. Novú ligu pridáš ďalším riadkom (alebo cez API /api/competitions).
# api_football: ID ligy v API-Football (None = dohľadá sa automaticky podľa krajiny a názvu)
# football_data: kód CSV na football-data.co.uk
# odds_api: sport key v The Odds API
DEFAULT_COMPETITIONS = [
    dict(code="SVK1", name="Niké liga", country="Slovakia", tier=1, is_top_league=False, has_xg=False,
         provider_ids={"api_football": 332, "api_football_search": "Super Liga", "football_data": None, "odds_api": None}),
    dict(code="SVK2", name="MONACObet liga", country="Slovakia", tier=2, is_top_league=False, has_xg=False,
         provider_ids={"api_football": None, "api_football_search": "2. Liga", "football_data": None, "odds_api": None}),
    dict(code="EPL", name="Premier League", country="England", tier=1, is_top_league=True, has_xg=True,
         provider_ids={"api_football": 39, "football_data": "E0", "odds_api": "soccer_epl", "understat": "EPL"}),
    dict(code="SA", name="Serie A", country="Italy", tier=1, is_top_league=True, has_xg=True,
         provider_ids={"api_football": 135, "football_data": "I1", "odds_api": "soccer_italy_serie_a", "understat": "Serie_A"}),
    dict(code="LL", name="La Liga", country="Spain", tier=1, is_top_league=True, has_xg=True,
         provider_ids={"api_football": 140, "football_data": "SP1", "odds_api": "soccer_spain_la_liga", "understat": "La_liga"}),
]

APPEND_ONLY_SQL = """
CREATE OR REPLACE FUNCTION forbid_modification() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'Tabuľka % je append-only: predikcie sa nesmú spätne meniť ani mazať', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS predictions_append_only ON predictions;
CREATE TRIGGER predictions_append_only BEFORE UPDATE OR DELETE ON predictions
  FOR EACH ROW EXECUTE FUNCTION forbid_modification();

DROP TRIGGER IF EXISTS prediction_markets_append_only ON prediction_markets;
CREATE TRIGGER prediction_markets_append_only BEFORE UPDATE OR DELETE ON prediction_markets
  FOR EACH ROW EXECUTE FUNCTION forbid_modification();
"""


def init_db() -> None:
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text(APPEND_ONLY_SQL))
    with Session(engine) as db:
        for c in DEFAULT_COMPETITIONS:
            if not db.query(Competition).filter_by(code=c["code"]).first():
                db.add(Competition(**c))
        if not db.query(BankrollAccount).first():
            db.add(BankrollAccount(name="Paper bankroll", mode="paper", starting_balance=1000.0))
        db.commit()


if __name__ == "__main__":
    init_db()
    print("Databáza pripravená.")
