"""Úlohy automatizácie. Spúšťa ich Celery Beat podľa harmonogramu alebo ručne cez API (sekcia Settings).

Každý beh sa zapisuje do job_runs (audit).
"""
from __future__ import annotations

import traceback
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.models import Competition, JobRun, Match
from app.providers import football_data_uk as fduk
from app.providers.base import ProviderError

JOBS = {}


def job(name):
    def deco(fn):
        def wrapper(**kwargs):
            db = SessionLocal()
            run = JobRun(job_name=name, status="running", details={})
            db.add(run)
            db.commit()
            try:
                details = fn(db, **kwargs) or {}
                run.status, run.details = "ok", details
            except Exception as e:  # noqa: BLE001
                db.rollback()
                run.status, run.details = "error", {"error": str(e), "trace": traceback.format_exc()[-2000:]}
            run.finished_at = datetime.now(timezone.utc)
            db.add(run)
            db.commit()
            result = {"job": name, "status": run.status, **run.details}
            db.close()
            return result

        JOBS[name] = wrapper
        return wrapper

    return deco


def current_season_start(now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    return now.year if now.month >= 7 else now.year - 1


def _api_football():
    from app.providers.api_football import ApiFootball

    return ApiFootball() if get_settings().api_football_key else None


def _af_league_id(db: Session, api, comp: Competition) -> int | None:
    pid = (comp.provider_ids or {}).get("api_football")
    if pid:
        return int(pid)
    search = (comp.provider_ids or {}).get("api_football_search")
    if not search:
        return None
    found = api.find_league(comp.country, search)
    if found:
        comp.provider_ids = {**comp.provider_ids, "api_football": found}
        db.commit()
    return found


# ---------------------------------------------------------------------- zber dát
@job("ingest_history")
def ingest_history(db: Session, seasons: int = 6) -> dict:
    """Historické dáta: football-data.co.uk pre top ligy, API-Football pre ostatné (ak je kľúč)."""
    from app.services.ingest import upsert_matches

    out = {}
    start = current_season_start()
    api = _api_football()
    for comp in db.scalars(select(Competition).where(Competition.is_active.is_(True))):
        fd = (comp.provider_ids or {}).get("football_data")
        total = {"created": 0, "updated": 0, "odds": 0, "errors": []}
        for y in range(start - seasons + 1, start + 1):
            try:
                if fd:
                    recs = fduk.fetch_season(fd, comp.code, y)
                elif api:
                    lid = _af_league_id(db, api, comp)
                    recs = api.fixtures(lid, y, comp.code) if lid else []
                else:
                    total["errors"].append("Chýba API_FOOTBALL_KEY – história tejto ligy sa nedá stiahnuť.")
                    break
                r = upsert_matches(db, recs)
                for k in ("created", "updated", "odds"):
                    total[k] += r[k]
            except ProviderError as e:
                total["errors"].append(f"{y}: {e}")
        out[comp.code] = total
    return out


@job("refresh_fixtures")
def refresh_fixtures(db: Session, days: int = 7) -> dict:
    """Nadchádzajúce zápasy + výsledky posledných dní."""
    from app.services.ingest import upsert_matches

    out = {}
    comps = list(db.scalars(select(Competition).where(Competition.is_active.is_(True))))
    fd_codes = {c.provider_ids["football_data"]: c.code for c in comps if (c.provider_ids or {}).get("football_data")}
    try:
        out["fd_fixtures"] = upsert_matches(db, fduk.fetch_fixtures(fd_codes))
    except ProviderError as e:
        out["fd_fixtures"] = {"error": str(e)}
    # výsledky aktuálnej sezóny (football-data.co.uk aktualizuje 2× týždenne)
    for c in comps:
        fd = (c.provider_ids or {}).get("football_data")
        if fd:
            try:
                out[f"fd_results_{c.code}"] = upsert_matches(db, fduk.fetch_season(fd, c.code, current_season_start()))
            except ProviderError as e:
                out[f"fd_results_{c.code}"] = {"error": str(e)}
    api = _api_football()
    if api:
        today = datetime.now(timezone.utc).date()
        for c in comps:
            lid = _af_league_id(db, api, c)
            if not lid:
                continue
            try:
                recs = api.fixtures(lid, current_season_start(), c.code, **{"from": (today - timedelta(days=3)).isoformat(),
                                                                         "to": (today + timedelta(days=days)).isoformat()})
                out[f"af_{c.code}"] = upsert_matches(db, recs)
            except ProviderError as e:
                out[f"af_{c.code}"] = {"error": str(e)}
    else:
        out["api_football"] = "nenakonfigurované (Niké liga a 2. liga sa nebudú aktualizovať)"
    return out


@job("refresh_odds")
def refresh_odds(db: Session, hours: int = 72) -> dict:
    from app.providers import odds_api
    from app.services.ingest import add_odds, match_by_teams

    out = {"odds_api": 0, "api_football": 0, "errors": []}
    now = datetime.now(timezone.utc)
    settings = get_settings()
    comps = list(db.scalars(select(Competition).where(Competition.is_active.is_(True))))
    if settings.odds_api_key:
        for c in comps:
            key = (c.provider_ids or {}).get("odds_api")
            if not key:
                continue
            try:
                for ev in odds_api.fetch_odds(key):
                    m = match_by_teams(db, c, ev["home_team"], ev["away_team"], ev["kickoff_utc"], odds_api.SOURCE)
                    if m and m.status == "scheduled":
                        out["odds_api"] += add_odds(db, m, ev["odds"], odds_api.SOURCE)
                db.commit()
            except ProviderError as e:
                out["errors"].append(str(e))
    api = _api_football()
    if api:
        soon = db.scalars(select(Match).where(Match.status == "scheduled", Match.kickoff_utc > now,
                                              Match.kickoff_utc <= now + timedelta(hours=hours))).all()
        for m in soon:
            fid = (m.provider_ids or {}).get("api-football")
            comp = db.get(Competition, m.competition_id)
            # pre top ligy s The Odds API šetríme požiadavky
            if not fid or (settings.odds_api_key and (comp.provider_ids or {}).get("odds_api")):
                continue
            try:
                out["api_football"] += add_odds(db, m, api.odds(fid), "api-football")
                db.commit()
            except ProviderError as e:
                out["errors"].append(str(e))
    return out


@job("refresh_team_news")
def refresh_team_news(db: Session, hours: int = 48) -> dict:
    """Zranenia, tresty a zostavy (API-Football) + správy (RSS + Claude)."""
    from app.services.ingest import replace_injuries, replace_lineups
    from app.services.news import fetch_news

    out = {"injuries": 0, "lineups": 0, "errors": []}
    api = _api_football()
    now = datetime.now(timezone.utc)
    if api:
        soon = db.scalars(select(Match).where(Match.status == "scheduled", Match.kickoff_utc > now,
                                              Match.kickoff_utc <= now + timedelta(hours=hours))).all()
        for m in soon:
            fid = (m.provider_ids or {}).get("api-football")
            if not fid:
                continue
            try:
                out["injuries"] += replace_injuries(db, m, api.injuries(fid), "api-football")
                if m.kickoff_utc - now <= timedelta(minutes=90):
                    lu = api.lineups(fid)
                    if lu:
                        out["lineups"] += replace_lineups(db, m, lu, "api-football")
            except ProviderError as e:
                out["errors"].append(str(e))
    else:
        out["errors"].append("API_FOOTBALL_KEY nie je nastavený – zranenia a zostavy nie sú dostupné.")
    out["news"] = fetch_news(db)
    return out


# ---------------------------------------------------------------------- predikcie a vyhodnotenie
@job("predict")
def predict(db: Session, hours_ahead: int = 168) -> dict:
    from app.services.predict import predict_upcoming

    return predict_upcoming(db, hours_ahead=hours_ahead)


@job("final_predictions")
def final_predictions(db: Session) -> dict:
    """Tesne pred zápasom: zostavy, zranenia, kurzy → finálna zamknutá predikcia."""
    from app.services.predict import FINAL_WINDOW_MIN, predict_upcoming

    now = datetime.now(timezone.utc)
    due = db.scalars(select(Match).where(Match.status == "scheduled", Match.kickoff_utc > now,
                                         Match.kickoff_utc <= now + timedelta(minutes=FINAL_WINDOW_MIN))).all()
    if not due:
        return {"due": 0}
    db.close()
    refresh_team_news(hours=2)
    refresh_odds(hours=2)
    db2 = SessionLocal()
    try:
        return {"due": len(due), **predict_upcoming(db2, hours_ahead=2, only_final=True)}
    finally:
        db2.close()


@job("settle")
def settle(db: Session) -> dict:
    from app.services.settle import settle_finished

    return settle_finished(db)


@job("train")
def train(db: Session) -> dict:
    from app.ml.train import run_training

    run = run_training(db)
    return {"training_run": run.id, "status": run.status, "promoted": run.promoted, "decision": run.decision}


@job("morning")
def morning(db: Session) -> dict:
    db.close()
    return {"fixtures": refresh_fixtures(), "odds": refresh_odds(), "news": refresh_team_news(), "settle": settle(), "predict": predict()}


@job("daytime_update")
def daytime_update(db: Session) -> dict:
    db.close()
    return {"news": refresh_team_news(), "odds": refresh_odds(), "predict": predict(hours_ahead=36)}
