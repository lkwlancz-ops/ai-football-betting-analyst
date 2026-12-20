"""REST API pre frontend. Všetky endpointy (okrem /health a /auth/login) vyžadujú token."""
from __future__ import annotations

import hashlib
import hmac
import threading
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.engine.staking import recommended_stake
from app.models import (
    AgentMemory,
    BankrollAccount,
    BankrollLedger,
    Bet,
    CalibrationBin,
    Competition,
    ErrorAnalysis,
    FeatureImportance,
    Injury,
    JobRun,
    Lineup,
    Match,
    MatchStatistics,
    ModelVersion,
    NewsEvent,
    NewsItem,
    OddsSnapshot,
    Prediction,
    PredictionMarket,
    PredictionResult,
    StandingsSnapshot,
    TrainingRun,
)
from app.services.bankroll import account_balance, bankroll_curve, remaining_daily_exposure
from app.services.performance import performance
from app.services.settings_store import get_effective_settings, update_settings

router = APIRouter(prefix="/api")
TZ = ZoneInfo(get_settings().timezone)


# ---------------------------------------------------------------------- auth (jeden používateľ)
def _token() -> str:
    s = get_settings()
    return hmac.new(s.secret_key.encode(), f"afba:{s.app_password}".encode(), hashlib.sha256).hexdigest()


def require_auth(authorization: str | None = Header(default=None)):
    if not authorization or not hmac.compare_digest(authorization.removeprefix("Bearer ").strip(), _token()):
        raise HTTPException(401, "Neautorizovaný prístup")


class Login(BaseModel):
    password: str


@router.post("/auth/login")
def login(body: Login):
    if not hmac.compare_digest(body.password, get_settings().app_password):
        raise HTTPException(401, "Nesprávne heslo")
    return {"token": _token()}


@router.get("/health")
def health(db: Session = Depends(get_db)):
    db.execute(select(1))
    return {"status": "ok"}


auth = [Depends(require_auth)]


# ---------------------------------------------------------------------- pomocné serializácie
def _iso(d):
    return d.isoformat() if d else None


def _latest_prediction(db: Session, match_id: int) -> Prediction | None:
    return db.scalar(select(Prediction).where(Prediction.match_id == match_id).order_by(Prediction.revision.desc()).limit(1))


def _match_brief(m: Match, pred: Prediction | None = None) -> dict:
    d = {
        "id": m.id, "competition": m.competition.name, "competition_code": m.competition.code,
        "kickoff": _iso(m.kickoff_utc), "home": m.home_team.name, "away": m.away_team.name, "status": m.status,
        "home_goals": m.home_goals, "away_goals": m.away_goals, "round": m.round,
    }
    if pred:
        p = pred.probabilities
        d["prediction"] = {
            "id": pred.id, "revision": pred.revision, "stage": pred.stage, "is_final": pred.is_final,
            "created_at": _iso(pred.created_at), "H": p["1X2"]["H"], "D": p["1X2"]["D"], "A": p["1X2"]["A"],
            "over25": p["OU"]["2.5"]["OVER"], "btts": p["BTTS"]["YES"], "xg_home": pred.lambda_home, "xg_away": pred.lambda_away,
            "confidence": pred.confidence_score, "risk": pred.risk_level, "recommendation": pred.recommendation,
        }
    return d


def _market_row(pm: PredictionMarket) -> dict:
    r = pm.result
    return {
        "id": pm.id, "market": pm.market, "selection": pm.selection, "line": pm.line, "probability": pm.probability,
        "fair_odds": pm.fair_odds, "best_price": pm.best_price, "bookmaker": pm.bookmaker,
        "implied_probability": pm.implied_probability, "market_probability": pm.market_probability, "ev": pm.ev,
        "value_pct": pm.value_pct, "edge": pm.edge, "recommended": pm.recommended, "rejection_reason": pm.rejection_reason,
        "stake_fraction": pm.stake_fraction,
        "result": None if r is None else {"outcome": r.outcome, "closing_price": r.closing_price, "clv": r.clv,
                                          "profit_flat": r.profit_flat},
    }


# ---------------------------------------------------------------------- dashboard a zápasy
@router.get("/dashboard", dependencies=auth)
def dashboard(db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    local_today = now.astimezone(TZ).date()
    start = datetime.combine(local_today, datetime.min.time(), TZ).astimezone(timezone.utc)
    end = start + timedelta(days=1)
    today = db.scalars(select(Match).where(Match.kickoff_utc >= start, Match.kickoff_utc < end).order_by(Match.kickoff_utc)).all()
    items = [_match_brief(m, _latest_prediction(db, m.id)) for m in today]
    value = [i for i in items if i.get("prediction") and i["prediction"]["recommendation"].get("verdict") == "BET"]
    acc = db.scalar(select(BankrollAccount).order_by(BankrollAccount.id))
    perf30 = performance(db, "30")
    recent = db.scalars(select(Match).where(Match.status == "finished", Match.kickoff_utc >= now - timedelta(days=3))
                        .order_by(Match.kickoff_utc.desc()).limit(10)).all()
    last_jobs = db.scalars(select(JobRun).order_by(JobRun.started_at.desc()).limit(8)).all()
    prod = db.scalar(select(ModelVersion).where(ModelVersion.status == "production"))
    return {
        "date": local_today.isoformat(),
        "matches_today": len(items),
        "analysed_today": sum(1 for i in items if i.get("prediction")),
        "value_bets_today": value,
        "no_bet_day": len(items) > 0 and not value,
        "today": items,
        "bankroll": bankroll_curve(db, acc) if acc else None,
        "performance_30d": {k: perf30[k] for k in ("tips", "predictions", "simulated_profit_units")},
        "recent_results": [_match_brief(m, _latest_prediction(db, m.id)) for m in recent],
        "model": {"name": prod.name, "version": prod.version, "algorithm": prod.algorithm} if prod else None,
        "jobs": [{"job": j.job_name, "status": j.status, "started_at": _iso(j.started_at)} for j in last_jobs],
        "config": {"api_football": bool(get_settings().api_football_key), "odds_api": bool(get_settings().odds_api_key),
                   "anthropic": bool(get_settings().anthropic_api_key)},
    }


@router.get("/matches", dependencies=auth)
def matches(day: date | None = None, days: int = 1, competition: str | None = None, db: Session = Depends(get_db)):
    day = day or datetime.now(TZ).date()
    start = datetime.combine(day, datetime.min.time(), TZ).astimezone(timezone.utc)
    q = select(Match).where(Match.kickoff_utc >= start, Match.kickoff_utc < start + timedelta(days=days))
    if competition:
        q = q.join(Competition).where(Competition.code == competition)
    return [_match_brief(m, _latest_prediction(db, m.id)) for m in db.scalars(q.order_by(Match.kickoff_utc))]


@router.get("/predictions", dependencies=auth)
def predictions(scope: str = "upcoming", competition: str | None = None, limit: int = 200, db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    q = select(Match).join(Competition).where(Match.id.in_(select(Prediction.match_id)))
    if scope == "upcoming":
        q = q.where(Match.kickoff_utc >= now - timedelta(hours=2)).order_by(Match.kickoff_utc)
    else:
        q = q.order_by(Match.kickoff_utc.desc())
    if competition:
        q = q.where(Competition.code == competition)
    return [_match_brief(m, _latest_prediction(db, m.id)) for m in db.scalars(q.limit(limit))]


@router.get("/value-bets", dependencies=auth)
def value_bets(db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    out = []
    for m in db.scalars(select(Match).where(Match.status == "scheduled", Match.kickoff_utc > now).order_by(Match.kickoff_utc)):
        pred = _latest_prediction(db, m.id)
        if not pred:
            continue
        for pm in pred.markets:
            if pm.recommended:
                out.append({**_match_brief(m, pred), "pick": _market_row(pm)})
    out.sort(key=lambda x: -(x["pick"]["ev"] or 0))
    return out


@router.get("/matches/{match_id}/analysis", dependencies=auth)
def analysis(match_id: int, db: Session = Depends(get_db)):
    m = db.get(Match, match_id)
    if not m:
        raise HTTPException(404, "Zápas neexistuje")
    pred = _latest_prediction(db, m.id)
    revisions = db.scalars(select(Prediction).where(Prediction.match_id == m.id).order_by(Prediction.revision)).all()

    def form(team_id):
        rows = db.scalars(select(Match).where(Match.status == "finished", Match.kickoff_utc < m.kickoff_utc,
                                              (Match.home_team_id == team_id) | (Match.away_team_id == team_id))
                          .order_by(Match.kickoff_utc.desc()).limit(15)).all()
        out = []
        for r in rows:
            home = r.home_team_id == team_id
            gf, ga = (r.home_goals, r.away_goals) if home else (r.away_goals, r.home_goals)
            out.append({"date": _iso(r.kickoff_utc), "opponent": (r.away_team if home else r.home_team).name, "venue": "D" if home else "V",
                        "score": f"{gf}:{ga}", "result": "V" if gf > ga else "R" if gf == ga else "P"})
        return out

    def split_stats(team_id):
        rows = db.scalars(select(Match).where(Match.status == "finished", Match.kickoff_utc < m.kickoff_utc,
                                              Match.season == m.season,
                                              (Match.home_team_id == team_id) | (Match.away_team_id == team_id))).all()
        res = {}
        for venue, sel in (("doma", [r for r in rows if r.home_team_id == team_id]), ("vonku", [r for r in rows if r.away_team_id == team_id])):
            if not sel:
                res[venue] = None
                continue
            gf = [r.home_goals if venue == "doma" else r.away_goals for r in sel]
            ga = [r.away_goals if venue == "doma" else r.home_goals for r in sel]
            pts = [3 if f > a else 1 if f == a else 0 for f, a in zip(gf, ga)]
            res[venue] = {"zapasy": len(sel), "body_na_zapas": sum(pts) / len(sel), "goly_strelene": sum(gf) / len(sel),
                          "goly_inkasovane": sum(ga) / len(sel)}
        return res

    def table_position(team_id):
        rows = db.scalars(select(Match).where(Match.competition_id == m.competition_id, Match.season == m.season,
                                              Match.status == "finished", Match.kickoff_utc < m.kickoff_utc)).all()
        tbl: dict[int, list] = {}
        for r in rows:
            for tid, gf, ga in ((r.home_team_id, r.home_goals, r.away_goals), (r.away_team_id, r.away_goals, r.home_goals)):
                t = tbl.setdefault(tid, [0, 0, 0])
                t[0] += 3 if gf > ga else 1 if gf == ga else 0
                t[1] += gf - ga
                t[2] += 1
        order = sorted(tbl, key=lambda t: (-tbl[t][0], -tbl[t][1]))
        if team_id not in tbl:
            return None
        return {"position": order.index(team_id) + 1, "points": tbl[team_id][0], "played": tbl[team_id][2],
                "goal_diff": tbl[team_id][1], "teams": len(order)}

    h2h = db.scalars(select(Match).where(Match.status == "finished", Match.kickoff_utc < m.kickoff_utc,
                                         ((Match.home_team_id == m.home_team_id) & (Match.away_team_id == m.away_team_id))
                                         | ((Match.home_team_id == m.away_team_id) & (Match.away_team_id == m.home_team_id)))
                     .order_by(Match.kickoff_utc.desc()).limit(10)).all()
    odds = db.scalars(select(OddsSnapshot).where(OddsSnapshot.match_id == m.id, OddsSnapshot.market == "1X2")
                      .order_by(OddsSnapshot.captured_at)).all()
    injuries = db.scalars(select(Injury).where(Injury.match_id == m.id, Injury.status == "active")).all()
    lineups = db.scalars(select(Lineup).where(Lineup.match_id == m.id)).all()
    news = db.scalars(select(NewsItem).where(NewsItem.team_id.in_([m.home_team_id, m.away_team_id]),
                                             NewsItem.fetched_at >= m.kickoff_utc - timedelta(days=7))
                      .order_by(NewsItem.published_at.desc()).limit(20)).all()
    events = {e.news_item_id: e for e in db.scalars(select(NewsEvent).where(NewsEvent.news_item_id.in_([n.id for n in news])))} if news else {}
    stats = db.scalars(select(MatchStatistics).where(MatchStatistics.match_id == m.id)).all()
    err = db.scalar(select(ErrorAnalysis).where(ErrorAnalysis.prediction_id == pred.id)) if pred else None

    f = (pred.features_snapshot if pred else {}) or {}
    motivation = []
    for side, tid in (("home", m.home_team_id), ("away", m.away_team_id)):
        tp = table_position(tid)
        if tp:
            if tp["position"] <= 2:
                motivation.append(f"{(m.home_team if side == 'home' else m.away_team).name}: boj o titul ({tp['position']}. miesto).")
            elif tp["position"] >= tp["teams"] - 2:
                motivation.append(f"{(m.home_team if side == 'home' else m.away_team).name}: boj o záchranu ({tp['position']}. miesto).")
    fatigue = []
    if f:
        for side, name in (("home", m.home_team.name), ("away", m.away_team.name)):
            if f.get(f"rest_days_{side}") is not None and f[f"rest_days_{side}"] < 4:
                fatigue.append(f"{name}: iba {f[f'rest_days_{side}']:.0f} dni odpočinku.")
            if f.get(f"games14_{side}", 0) >= 4:
                fatigue.append(f"{name}: {f[f'games14_{side}']:.0f} zápasy za 14 dní (náročný program).")

    risks = list(pred.data_gaps) if pred else []
    if pred and pred.confidence_score < 60:
        risks.insert(0, "Nízko dôveryhodná analýza – nedostatočné dáta.")
    risks += fatigue
    if any(not e.confirmed for e in events.values()):
        risks.append("Existujú nepotvrdené správy – nepoužité ako fakt.")

    return {
        "match": _match_brief(m, pred),
        "table": {"home": table_position(m.home_team_id), "away": table_position(m.away_team_id)},
        "form": {"home": form(m.home_team_id), "away": form(m.away_team_id)},
        "venue_stats": {"home": split_stats(m.home_team_id), "away": split_stats(m.away_team_id)},
        "h2h": [{"date": _iso(r.kickoff_utc), "home": r.home_team.name, "away": r.away_team.name,
                 "score": f"{r.home_goals}:{r.away_goals}"} for r in h2h],
        "h2h_note": "Vzájomné zápasy majú v modeli iba nepriamu váhu (cez silu tímov s časovým rozpadom), "
                    "aby staré výsledky a zmenené kádre neskresľovali predikciu.",
        "injuries": [{"team": "home" if i.team_id == m.home_team_id else "away", "player": i.player_name, "type": i.absence_type,
                      "reason": i.reason, "source": i.source, "fetched_at": _iso(i.fetched_at), "reliability": i.reliability} for i in injuries],
        "lineups": [{"team": "home" if l.team_id == m.home_team_id else "away", "player": l.player_name, "starter": l.is_starter,
                     "type": l.lineup_type, "source": l.source} for l in lineups],
        "news": [{"title": n.title, "url": n.url, "source": n.source, "published_at": _iso(n.published_at), "reliability": n.reliability,
                  "event": ({"type": events[n.id].event_type, "description": events[n.id].description, "confirmed": events[n.id].confirmed}
                            if n.id in events else None)} for n in news],
        "motivation": motivation,
        "fatigue": fatigue,
        "odds_history": [{"ts": _iso(o.captured_at), "bookmaker": o.bookmaker, "selection": o.selection, "price": o.price,
                          "closing": o.is_closing} for o in odds],
        "match_stats": [{"team": "home" if s.is_home else "away", "shots": s.shots, "shots_on_target": s.shots_on_target,
                         "xg": s.xg, "possession": s.possession, "corners": s.corners} for s in stats],
        "prediction": None if not pred else {
            "id": pred.id, "revision": pred.revision, "stage": pred.stage, "is_final": pred.is_final, "created_at": _iso(pred.created_at),
            "probabilities": pred.probabilities, "top_scores": pred.top_scores, "lambda_home": pred.lambda_home,
            "lambda_away": pred.lambda_away, "confidence": pred.confidence_score, "confidence_breakdown": pred.confidence_breakdown,
            "risk": pred.risk_level, "features": pred.features_snapshot, "absences": pred.absences, "sources": pred.sources,
            "data_gaps": pred.data_gaps, "reasoning": pred.reasoning, "recommendation": pred.recommendation,
            "markets": [_market_row(pm) for pm in pred.markets],
            "model_version_id": pred.model_version_id,
        },
        "risks": risks,
        "revisions": [{"revision": r.revision, "stage": r.stage, "created_at": _iso(r.created_at), "H": r.probabilities["1X2"]["H"],
                       "D": r.probabilities["1X2"]["D"], "A": r.probabilities["1X2"]["A"], "verdict": r.recommendation.get("verdict")}
                      for r in revisions],
        "error_analysis": None if not err else {"types": err.error_types, "details": err.details,
                                                "goal_error_home": err.goal_error_home, "goal_error_away": err.goal_error_away},
    }


# ---------------------------------------------------------------------- výkonnosť a história
@router.get("/performance", dependencies=auth)
def get_performance(period: str = "all", db: Session = Depends(get_db)):
    return performance(db, period)


@router.get("/history", dependencies=auth)
def history(competition: str | None = None, only_tips: bool = True, limit: int = 300, db: Session = Depends(get_db)):
    q = (select(PredictionMarket, Prediction, Match).join(Prediction, Prediction.id == PredictionMarket.prediction_id)
         .join(Match, Match.id == Prediction.match_id).where(Prediction.is_final.is_(True)))
    if only_tips:
        q = q.where(PredictionMarket.recommended.is_(True))
    if competition:
        q = q.join(Competition, Competition.id == Match.competition_id).where(Competition.code == competition)
    rows = db.execute(q.order_by(Match.kickoff_utc.desc()).limit(limit)).all()
    return [{**_match_brief(m), **_market_row(pm), "match_id": m.id, "prediction_created_at": _iso(p.created_at),
             "confidence": p.confidence_score, "model_version_id": p.model_version_id} for pm, p, m in rows]


# ---------------------------------------------------------------------- learning center
@router.get("/learning", dependencies=auth)
def learning(db: Session = Depends(get_db)):
    versions = db.scalars(select(ModelVersion).order_by(ModelVersion.created_at.desc())).all()
    runs = db.scalars(select(TrainingRun).order_by(TrainingRun.started_at.desc()).limit(30)).all()
    prod = next((v for v in versions if v.status == "production"), None)
    imp = db.scalars(select(FeatureImportance).where(FeatureImportance.model_version_id == prod.id)
                     .order_by(FeatureImportance.importance.desc())).all() if prod else []
    cal_version = prod if prod and db.scalar(select(CalibrationBin.id).where(CalibrationBin.model_version_id == prod.id).limit(1)) \
        else next((v for v in versions if db.scalar(select(CalibrationBin.id).where(CalibrationBin.model_version_id == v.id).limit(1))), None)
    cal = db.scalars(select(CalibrationBin).where(CalibrationBin.model_version_id == cal_version.id)
                     .order_by(CalibrationBin.market, CalibrationBin.bin_index)).all() if cal_version else []
    memory = db.scalars(select(AgentMemory).order_by(AgentMemory.scope, AgentMemory.key)).all()
    errors = db.execute(select(ErrorAnalysis.error_types)).scalars().all()
    err_counts: dict[str, int] = {}
    for types in errors:
        for t in types:
            err_counts[t] = err_counts.get(t, 0) + 1
    return {
        "production": None if not prod else {"id": prod.id, "name": prod.name, "version": prod.version},
        "versions": [{"id": v.id, "name": v.name, "version": v.version, "algorithm": v.algorithm, "status": v.status,
                      "params": v.params, "metrics": v.metrics, "trained_until": _iso(v.trained_until),
                      "created_at": _iso(v.created_at), "promoted_at": _iso(v.promoted_at), "parent_version_id": v.parent_version_id,
                      "notes": v.notes} for v in versions],
        "training_runs": [{"id": r.id, "started_at": _iso(r.started_at), "finished_at": _iso(r.finished_at), "status": r.status,
                           "n_train": r.n_train, "n_test": r.n_test, "test_from": _iso(r.test_from), "test_until": _iso(r.test_until),
                           "metrics": r.metrics, "baseline_metrics": r.baseline_metrics, "promoted": r.promoted,
                           "decision": r.decision, "model_version_id": r.model_version_id} for r in runs],
        "feature_importance": [{"feature": i.feature, "importance": i.importance} for i in imp],
        "calibration": {"model_version_id": cal_version.id if cal_version else None,
                        "bins": [{"market": c.market, "bin": c.bin_index, "predicted": c.predicted_avg, "observed": c.observed_freq,
                                  "count": c.count} for c in cal]},
        "memory": [{"scope": mm.scope, "key": mm.key, "value": mm.value, "updated_at": _iso(mm.updated_at)} for mm in memory],
        "error_types": sorted(({"type": k, "count": v} for k, v in err_counts.items()), key=lambda x: -x["count"]),
    }


@router.post("/learning/models/{version_id}/activate", dependencies=auth)
def activate(version_id: int, db: Session = Depends(get_db)):
    from app.ml.train import activate_version

    v = activate_version(db, version_id)
    return {"activated": v.id, "name": v.name, "version": v.version}


# ---------------------------------------------------------------------- bankroll
class AccountIn(BaseModel):
    name: str
    mode: str = "paper"
    starting_balance: float
    currency: str = "EUR"
    kelly_fraction: float = 0.25
    max_stake_pct: float = 0.02
    auto_paper_bets: bool = True


class BetIn(BaseModel):
    account_id: int
    description: str | None = None
    prediction_market_id: int | None = None
    price: float
    stake: float | None = None
    bookmaker: str | None = None


class SettleIn(BaseModel):
    outcome: str  # win/loss/push/void


@router.get("/bankroll", dependencies=auth)
def bankroll(db: Session = Depends(get_db)):
    accounts = db.scalars(select(BankrollAccount).order_by(BankrollAccount.id)).all()
    return [{**bankroll_curve(db, a),
             "bets": [{"id": b.id, "description": b.description, "price": b.price, "stake": b.stake, "status": b.status,
                       "profit": b.profit, "placed_at": _iso(b.placed_at), "settled_at": _iso(b.settled_at), "bookmaker": b.bookmaker,
                       "potential_profit": round(b.stake * (b.price - 1), 2)}
                      for b in db.scalars(select(Bet).where(Bet.account_id == a.id).order_by(Bet.placed_at.desc()).limit(200))]}
            for a in accounts]


@router.post("/bankroll/accounts", dependencies=auth)
def create_account(body: AccountIn, db: Session = Depends(get_db)):
    if body.mode not in ("paper", "real"):
        raise HTTPException(400, "mode musí byť paper alebo real")
    acc = BankrollAccount(name=body.name, mode=body.mode, starting_balance=body.starting_balance, currency=body.currency,
                          kelly_fraction=min(body.kelly_fraction, 0.25), max_stake_pct=min(body.max_stake_pct, 0.05),
                          auto_paper_bets=body.auto_paper_bets and body.mode == "paper")
    db.add(acc)
    db.commit()
    return {"id": acc.id}


@router.post("/bankroll/stake-calculator", dependencies=auth)
def stake_calculator(account_id: int, probability: float, price: float, db: Session = Depends(get_db)):
    acc = db.get(BankrollAccount, account_id)
    if not acc:
        raise HTTPException(404, "Účet neexistuje")
    s = get_effective_settings(db)
    return recommended_stake(probability, price, account_balance(db, acc), acc.kelly_fraction, acc.max_stake_pct,
                             remaining_daily_exposure(db, acc, s["max_daily_exposure_pct"]))


@router.post("/bankroll/bets", dependencies=auth)
def place_bet(body: BetIn, db: Session = Depends(get_db)):
    acc = db.get(BankrollAccount, body.account_id)
    if not acc:
        raise HTTPException(404, "Účet neexistuje")
    s = get_effective_settings(db)
    pm = db.get(PredictionMarket, body.prediction_market_id) if body.prediction_market_id else None
    bal = account_balance(db, acc)
    stake = body.stake
    if stake is None:
        if not pm:
            raise HTTPException(400, "Zadaj vklad alebo vyber tip z predikcie")
        stake = recommended_stake(pm.probability, body.price, bal, acc.kelly_fraction, acc.max_stake_pct,
                                  remaining_daily_exposure(db, acc, s["max_daily_exposure_pct"]))["stake"]
    cap = bal * acc.max_stake_pct
    if stake > cap + 1e-9:
        raise HTTPException(400, f"Vklad {stake:.2f} prekračuje nastavené maximum {cap:.2f} ({acc.max_stake_pct:.0%} bankrollu)")
    if stake <= 0:
        raise HTTPException(400, "Vklad musí byť kladný (alebo dnes už bol vyčerpaný denný limit)")
    match_id, desc, market, sel, line = None, body.description or "Stávka", None, None, None
    if pm:
        pred = db.get(Prediction, pm.prediction_id)
        m = db.get(Match, pred.match_id)
        match_id, market, sel, line = m.id, pm.market, pm.selection, pm.line
        desc = f"{m.home_team.name} – {m.away_team.name}: {pm.market} {pm.selection}" + (f" {pm.line}" if pm.line else "")
    bet = Bet(account_id=acc.id, prediction_market_id=pm.id if pm else None, match_id=match_id, description=desc, market=market,
              selection=sel, line=line, bookmaker=body.bookmaker, price=body.price, stake=round(stake, 2))
    db.add(bet)
    db.flush()
    db.add(BankrollLedger(account_id=acc.id, change=-bet.stake, balance_after=bal - bet.stake, reason=f"Vklad: {desc}", bet_id=bet.id))
    db.commit()
    return {"id": bet.id, "stake": bet.stake}


@router.post("/bankroll/bets/{bet_id}/settle", dependencies=auth)
def settle_bet(bet_id: int, body: SettleIn, db: Session = Depends(get_db)):
    from app.services.settle import apply_bet_result

    bet = db.get(Bet, bet_id)
    if not bet or bet.status != "open":
        raise HTTPException(400, "Stávka neexistuje alebo už je vyrovnaná")
    if body.outcome not in ("win", "loss", "push", "void"):
        raise HTTPException(400, "Neplatný výsledok")
    apply_bet_result(db, bet, body.outcome)
    db.commit()
    return {"id": bet.id, "status": bet.status, "profit": bet.profit}


# ---------------------------------------------------------------------- nastavenia, súťaže, úlohy
@router.get("/settings", dependencies=auth)
def get_app_settings(db: Session = Depends(get_db)):
    s = get_settings()
    return {"values": get_effective_settings(db),
            "integrations": {
                "API_FOOTBALL_KEY": {"configured": bool(s.api_football_key), "purpose": "Zápasy, zostavy, zranenia, kurzy – nutné pre Niké ligu a 2. ligu"},
                "ODDS_API_KEY": {"configured": bool(s.odds_api_key), "purpose": "Kurzy Pinnacle/Betfair pre EV a CLV v top ligách"},
                "ANTHROPIC_API_KEY": {"configured": bool(s.anthropic_api_key), "purpose": "Vyťaženie udalostí zo správ (AI News Intelligence)"},
                "football-data.co.uk": {"configured": True, "purpose": "História, štatistiky a záverečné kurzy top líg (bez kľúča)"},
            },
            "competitions": [{"id": c.id, "code": c.code, "name": c.name, "country": c.country, "tier": c.tier,
                              "is_active": c.is_active, "is_top_league": c.is_top_league, "provider_ids": c.provider_ids}
                             for c in db.scalars(select(Competition).order_by(Competition.id))]}


@router.put("/settings", dependencies=auth)
def put_app_settings(values: dict, db: Session = Depends(get_db)):
    return update_settings(db, values)


class CompetitionIn(BaseModel):
    code: str
    name: str
    country: str
    tier: int = 1
    is_top_league: bool = False
    provider_ids: dict = {}


@router.post("/competitions", dependencies=auth)
def add_competition(body: CompetitionIn, db: Session = Depends(get_db)):
    if db.scalar(select(Competition).where(Competition.code == body.code)):
        raise HTTPException(400, "Súťaž s týmto kódom už existuje")
    c = Competition(**body.model_dump())
    db.add(c)
    db.commit()
    return {"id": c.id}


@router.patch("/competitions/{comp_id}", dependencies=auth)
def toggle_competition(comp_id: int, is_active: bool, db: Session = Depends(get_db)):
    c = db.get(Competition, comp_id)
    if not c:
        raise HTTPException(404, "Súťaž neexistuje")
    c.is_active = is_active
    db.commit()
    return {"id": c.id, "is_active": c.is_active}


@router.get("/jobs", dependencies=auth)
def jobs(db: Session = Depends(get_db)):
    from app.services.jobs import JOBS

    runs = db.scalars(select(JobRun).order_by(JobRun.started_at.desc()).limit(50)).all()
    return {"available": sorted(JOBS), "runs": [{"id": r.id, "job": r.job_name, "status": r.status, "started_at": _iso(r.started_at),
                                                  "finished_at": _iso(r.finished_at), "details": r.details} for r in runs]}


@router.post("/jobs/{name}", dependencies=auth)
def run_job(name: str):
    from app.services.jobs import JOBS

    if name not in JOBS:
        raise HTTPException(404, "Neznáma úloha")
    try:
        from app.worker import run_job as celery_job

        celery_job.delay(name)
        return {"queued": name, "via": "celery"}
    except Exception:  # noqa: BLE001  – bez Redis/Celery spustíme vo vlákne
        threading.Thread(target=JOBS[name], daemon=True).start()
        return {"queued": name, "via": "thread"}
