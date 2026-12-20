"""End-to-end test na syntetickej lige: ingest → tréning → predikcie → append-only → vyhodnotenie → API."""
from datetime import timedelta

import pytest
from sqlalchemy import select, text

from app.db import Base, SessionLocal, engine
from app.init_db import init_db
from app.models import BankrollAccount, Bet, Match, ModelVersion, Prediction, PredictionMarket, TrainingRun
from tests.synthetic import make_league


@pytest.fixture(scope="module")
def db():
    Base.metadata.drop_all(engine)
    init_db()
    s = SessionLocal()
    yield s
    s.close()


def test_full_flow(db):
    from datetime import datetime, timezone

    from app.ml.train import run_training
    from app.services.ingest import upsert_matches
    from app.services.performance import performance
    from app.services.predict import predict_upcoming
    from app.services.settle import settle_finished

    cutoff = datetime(2024, 10, 1, tzinfo=timezone.utc)
    recs, truth = make_league("EPL", n_teams=14, seasons=4, start_year=2021, upcoming_from=cutoff)
    stats = upsert_matches(db, recs)
    assert stats["created"] == len(recs)
    # opätovný import nevytvára duplicity
    assert upsert_matches(db, recs[:50])["created"] == 0

    run = run_training(db, min_matches=300)
    assert run.status == "finished", run.decision
    assert run.n_test > 50 and run.metrics["logloss_1x2"] < 1.1
    assert "Log-loss" in run.decision

    now = cutoff - timedelta(hours=1)
    res = predict_upcoming(db, hours_ahead=24 * 10, now=now)
    assert res["predicted"] > 0
    pred = db.scalar(select(Prediction).order_by(Prediction.id))
    p = pred.probabilities
    assert abs(p["1X2"]["H"] + p["1X2"]["D"] + p["1X2"]["A"] - 1) < 1e-9
    assert pred.recommendation["verdict"] in ("BET", "NO BET")
    if pred.recommendation["verdict"] == "NO BET":
        assert pred.recommendation["no_bet_reason"]

    # append-only: úprava aj zmazanie predikcie sú zakázané na úrovni databázy
    with pytest.raises(Exception):
        db.execute(text("UPDATE predictions SET confidence_score = 99 WHERE id = :i"), {"i": pred.id})
        db.commit()
    db.rollback()
    with pytest.raises(Exception):
        db.execute(text("DELETE FROM prediction_markets WHERE prediction_id = :i"), {"i": pred.id})
        db.commit()
    db.rollback()

    # finálne predikcie tesne pred výkopom + automatické paper stávky
    first = db.scalar(select(Match).where(Match.status == "scheduled").order_by(Match.kickoff_utc))
    res_final = predict_upcoming(db, hours_ahead=2, only_final=True, now=first.kickoff_utc - timedelta(minutes=30))
    assert res_final["predicted"] >= 1
    final = db.scalar(select(Prediction).where(Prediction.match_id == first.id, Prediction.is_final.is_(True)))
    assert final is not None and final.revision >= 2
    # zamknutá: ďalší beh už nevytvorí novú revíziu
    again = predict_upcoming(db, hours_ahead=2, only_final=True, now=first.kickoff_utc - timedelta(minutes=10))
    assert again["skipped"] >= 1

    # výsledky a vyhodnotenie
    for m in db.scalars(select(Match).where(Match.status == "scheduled", Match.kickoff_utc <= first.kickoff_utc + timedelta(days=3))):
        m.status, m.home_goals, m.away_goals = "finished", 2, 1
    db.commit()
    out = settle_finished(db)
    assert out["settled_markets"] > 0 and out["error_analyses"] >= 1

    perf = performance(db, "all")
    assert perf["predictions"]["final_predictions"] >= 1
    acc = db.scalar(select(BankrollAccount))
    assert all(b.status != "open" for b in db.scalars(select(Bet).where(Bet.match_id == first.id)))


def test_api(db):
    from fastapi.testclient import TestClient

    from app.main import app

    c = TestClient(app)
    assert c.get("/api/dashboard").status_code == 401
    tok = c.post("/api/auth/login", json={"password": "change-me"}).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    for path in ("/api/dashboard", "/api/predictions?scope=all", "/api/value-bets", "/api/performance?period=all",
                 "/api/learning", "/api/bankroll", "/api/history", "/api/settings", "/api/jobs", "/api/matches?day=2024-09-25&days=7"):
        r = c.get(path, headers=h)
        assert r.status_code == 200, (path, r.text[:500])
    mid = db.scalar(select(Prediction.match_id).order_by(Prediction.id))
    r = c.get(f"/api/matches/{mid}/analysis", headers=h)
    assert r.status_code == 200 and r.json()["prediction"]["markets"]
    v = db.scalar(select(ModelVersion).where(ModelVersion.status != "production"))
    if v:
        assert c.post(f"/api/learning/models/{v.id}/activate", headers=h).status_code == 200
    # vklad nad limit je odmietnutý
    acc_id = c.get("/api/bankroll", headers=h).json()[0]["account"]["id"]
    assert c.post("/api/bankroll/bets", headers=h, json={"account_id": acc_id, "price": 2.0, "stake": 999}).status_code == 400
    assert c.post("/api/bankroll/bets", headers=h, json={"account_id": acc_id, "price": 2.0, "stake": 10}).status_code == 200
