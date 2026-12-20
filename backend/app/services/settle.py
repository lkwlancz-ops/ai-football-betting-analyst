"""Vyhodnotenie po zápase a spätná väzba do modelu.

Po skončení zápasu:
1. každý trh každej predikcie dostane výsledok (win/loss/push), log-loss a Brier,
2. CLV voči záverečnému kurzu, flat profit (1 j.) pri dostupnom kurze,
3. analýza chyby finálnej predikcie (chyba gólov, typ chyby, vplyv absencií),
4. vyrovnanie stávok v bankrolle,
5. aktualizácia pamäte agenta – merateľné zmeny, ktoré predikcie reálne používajú:
   - liga × trh: ROI, CLV, počet; pri ≥100 tipoch a zápornom CLV → „iba sledovať“ (žiadne odporúčania),
   - liga: systematická chyba gólov → korekčný faktor lambd (0,90–1,10), ak je štatisticky významná.
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timezone

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engine.markets import selection_won
from app.engine.value import closing_line_value
from app.models import (
    AgentMemory,
    BankrollLedger,
    Bet,
    Competition,
    ErrorAnalysis,
    Match,
    OddsSnapshot,
    Prediction,
    PredictionMarket,
    PredictionResult,
)

MIN_TIPS_FOR_BLOCK = 100
MIN_MATCHES_FOR_BIAS = 80


def closing_price(db: Session, match: Match, market: str, selection: str, line: float | None, bookmaker: str | None) -> float | None:
    q = select(OddsSnapshot).where(OddsSnapshot.match_id == match.id, OddsSnapshot.market == market,
                                   OddsSnapshot.selection == selection,
                                   OddsSnapshot.line.is_(None) if line is None else OddsSnapshot.line == line)
    rows = db.scalars(q).all()
    if not rows:
        return None
    flagged = [o for o in rows if o.is_closing]
    for pool in (flagged, [o for o in rows if o.captured_at <= match.kickoff_utc]):
        if not pool:
            continue
        for bm in ("Pinnacle", bookmaker, "Average"):
            c = [o for o in pool if o.bookmaker == bm]
            if c:
                return max(c, key=lambda o: o.captured_at).price
        real = [o for o in pool if o.bookmaker not in ("Max",)]
        if real:
            return max(real, key=lambda o: o.captured_at).price
    return None


def settle_finished(db: Session) -> dict:
    pending = db.execute(
        select(PredictionMarket, Prediction, Match)
        .join(Prediction, Prediction.id == PredictionMarket.prediction_id)
        .join(Match, Match.id == Prediction.match_id)
        .outerjoin(PredictionResult, PredictionResult.prediction_market_id == PredictionMarket.id)
        .where(Match.status == "finished", Match.home_goals.isnot(None), PredictionResult.id.is_(None))
    ).all()
    n = 0
    finals: dict[int, tuple[Prediction, Match]] = {}
    for pm, pred, match in pending:
        outcome = selection_won(pm.market, pm.selection, pm.line, match.home_goals, match.away_goals)
        y = 1.0 if outcome == "win" else 0.0
        p = min(max(pm.probability, 1e-9), 1 - 1e-9)
        close = closing_price(db, match, pm.market, pm.selection, pm.line, pm.bookmaker)
        profit = None
        if pm.best_price:
            profit = (pm.best_price - 1) if outcome == "win" else 0.0 if outcome == "push" else -1.0
        db.add(PredictionResult(
            prediction_market_id=pm.id, outcome=outcome, closing_price=close,
            clv=closing_line_value(pm.best_price, close) if pm.best_price and close else None,
            profit_flat=profit,
            log_loss=0.0 if outcome == "push" else -(y * math.log(p) + (1 - y) * math.log(1 - p)),
            brier=0.0 if outcome == "push" else (p - y) ** 2,
        ))
        n += 1
        if pred.is_final:
            finals[pred.id] = (pred, match)
    db.commit()
    for pred, match in finals.values():
        _error_analysis(db, pred, match)
    bets = settle_bets(db)
    update_agent_memory(db)
    return {"settled_markets": n, "error_analyses": len(finals), "settled_bets": bets}


def _error_analysis(db: Session, pred: Prediction, match: Match) -> None:
    if db.scalar(select(ErrorAnalysis.id).where(ErrorAnalysis.prediction_id == pred.id)):
        return
    hg, ag = match.home_goals, match.away_goals
    res = "H" if hg > ag else "D" if hg == ag else "A"
    p_out = pred.probabilities["1X2"][res]
    eh, ea = hg - pred.lambda_home, ag - pred.lambda_away
    types = []
    fav = max(pred.probabilities["1X2"], key=pred.probabilities["1X2"].get)
    if fav != res and pred.probabilities["1X2"][fav] >= 0.55:
        types.append("prekvapenie_favorit_zlyhal")
    if abs(eh) + abs(ea) >= 3:
        types.append("velka_chyba_golov")
    if eh > 1.5:
        types.append("podcenena_ofenziva_domacich")
    if ea > 1.5:
        types.append("podcenena_ofenziva_hosti")
    if eh < -1.5:
        types.append("precenena_ofenziva_domacich")
    if ea < -1.5:
        types.append("precenena_ofenziva_hosti")
    if pred.absences and fav != res:
        types.append("mozny_podceneny_vplyv_absencii")
    if p_out < 0.2:
        types.append("nizka_pravdepodobnost_skutocneho_vysledku")
    rec = pred.recommendation or {}
    main = rec.get("main")
    tip_result = None
    if main:
        tip_result = selection_won(main["market"], main["selection"], main.get("line"), hg, ag)
    db.add(ErrorAnalysis(
        prediction_id=pred.id, goal_error_home=eh, goal_error_away=ea, outcome_probability=p_out, error_types=types,
        details={
            "result": f"{hg}:{ag}", "predicted_lambdas": [pred.lambda_home, pred.lambda_away], "favourite": fav,
            "tip_result": tip_result, "confidence": pred.confidence_score,
            "summary": _summary(res, fav, p_out, eh, ea, tip_result, types),
        },
    ))
    db.commit()


def _summary(res, fav, p_out, eh, ea, tip_result, types) -> str:
    names = {"H": "výhra domácich", "D": "remíza", "A": "výhra hostí"}
    s = f"Skutočný výsledok: {names[res]} (model {p_out:.0%}). "
    s += "Model mal favorita správne. " if fav == res else f"Model favorizoval {names[fav]}. "
    s += f"Chyba gólov: domáci {eh:+.1f}, hostia {ea:+.1f}. "
    if tip_result:
        s += f"Tip: {'vyšiel' if tip_result == 'win' else 'nevyšiel' if tip_result == 'loss' else 'vrátený vklad'}. "
    if types:
        s += "Typy chýb: " + ", ".join(t.replace("_", " ") for t in types) + "."
    return s


def settle_bets(db: Session) -> int:
    n = 0
    for bet in db.scalars(select(Bet).where(Bet.status == "open", Bet.match_id.isnot(None))):
        match = db.get(Match, bet.match_id)
        if match.status == "postponed":
            continue
        if match.status != "finished" or match.home_goals is None or not bet.market:
            continue
        outcome = selection_won(bet.market, bet.selection, bet.line, match.home_goals, match.away_goals)
        apply_bet_result(db, bet, outcome)
        n += 1
    db.commit()
    return n


def apply_bet_result(db: Session, bet: Bet, outcome: str) -> None:
    from app.services.bankroll import account_balance

    payout = bet.stake * bet.price if outcome == "win" else bet.stake if outcome in ("push", "void") else 0.0
    bet.status, bet.payout = outcome, round(payout, 2)
    bet.profit = round(payout - bet.stake, 2)
    bet.settled_at = datetime.now(timezone.utc)
    if payout:
        from app.models import BankrollAccount

        acc = db.get(BankrollAccount, bet.account_id)
        bal = account_balance(db, acc)
        db.add(BankrollLedger(account_id=bet.account_id, change=round(payout, 2), balance_after=round(bal + payout, 2),
                              reason=f"Výplata ({outcome}): {bet.description}", bet_id=bet.id))


def update_agent_memory(db: Session) -> None:
    """Agregácia výsledkov finálnych tipov do pamäte agenta (riadi budúce rozhodnutia)."""
    rows = db.execute(
        select(Competition.code, PredictionMarket.market, PredictionResult.profit_flat, PredictionResult.clv,
               PredictionMarket.best_price)
        .join(Prediction, Prediction.id == PredictionMarket.prediction_id)
        .join(Match, Match.id == Prediction.match_id)
        .join(Competition, Competition.id == Match.competition_id)
        .join(PredictionResult, PredictionResult.prediction_market_id == PredictionMarket.id)
        .where(Prediction.is_final.is_(True), PredictionMarket.recommended.is_(True))
    ).all()
    agg: dict[str, list] = defaultdict(list)
    for code, market, profit, clv, price in rows:
        agg[f"{code}:{market}"].append((profit or 0.0, clv))
    now = datetime.now(timezone.utc)
    for key, items in agg.items():
        clvs = [c for _, c in items if c is not None]
        n = len(items)
        avg_clv = float(np.mean(clvs)) if clvs else None
        roi = float(np.mean([p for p, _ in items]))
        status = "active"
        if n >= MIN_TIPS_FOR_BLOCK and avg_clv is not None and avg_clv < 0:
            status = "watch_only"
        elif n < 30:
            status = "preliminary"
        _upsert_memory(db, "league_market", key, {"tips": n, "roi": roi, "avg_clv": avg_clv, "status": status}, now)

    # Systematická chyba gólov podľa ligy → korekčný faktor lambd
    errs = db.execute(
        select(Competition.code, ErrorAnalysis.goal_error_home, ErrorAnalysis.goal_error_away, Prediction.lambda_home,
               Prediction.lambda_away)
        .join(Prediction, Prediction.id == ErrorAnalysis.prediction_id)
        .join(Match, Match.id == Prediction.match_id)
        .join(Competition, Competition.id == Match.competition_id)
        .order_by(ErrorAnalysis.created_at.desc())
    ).all()
    by_league: dict[str, list] = defaultdict(list)
    for code, eh, ea, lh, la in errs:
        if len(by_league[code]) < 300:
            by_league[code].append((eh + ea, lh + la))
    for code, items in by_league.items():
        resid = np.array([r for r, _ in items])
        pred_total = np.array([t for _, t in items])
        n = len(items)
        factor, significant = 1.0, False
        if n >= MIN_MATCHES_FOR_BIAS:
            se = resid.std(ddof=1) / math.sqrt(n)
            significant = abs(resid.mean()) > 2 * se
            if significant:
                factor = float(np.clip((pred_total.sum() + resid.sum()) / pred_total.sum(), 0.9, 1.1))
        _upsert_memory(db, "league_goal_bias", code, {"matches": n, "mean_residual": float(resid.mean()) if n else 0.0,
                                                      "factor": factor, "significant": bool(significant)}, now)
    db.commit()


def _upsert_memory(db: Session, scope: str, key: str, value: dict, now) -> None:
    row = db.scalar(select(AgentMemory).where(AgentMemory.scope == scope, AgentMemory.key == key))
    if row is None:
        db.add(AgentMemory(scope=scope, key=key, value=value, updated_at=now))
    else:
        row.value, row.updated_at = value, now
