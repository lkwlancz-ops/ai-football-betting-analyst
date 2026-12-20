"""Štatistiky výkonnosti: úspešnosť predikcií, ROI, yield, CLV, kalibrácia, rozpady podľa líg/trhov/kurzov/confidence.

Rozlišuje sa:
- úspešnosť predikcií (najpravdepodobnejší výsledok 1X2 finálnych predikcií, log-loss, Brier),
- simulovaný profit odporúčaných tipov (flat 1 jednotka),
- reálne stávky (účty mode=real) vs paper stávky (mode=paper).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BankrollAccount, Bet, Competition, Match, Prediction, PredictionMarket, PredictionResult


def _since(period: str) -> datetime | None:
    days = {"7": 7, "30": 30, "90": 90}.get(str(period))
    return datetime.now(timezone.utc) - timedelta(days=days) if days else None


def _odds_bucket(price: float | None) -> str:
    if price is None:
        return "bez kurzu"
    for lo, hi in ((1.0, 1.6), (1.6, 2.0), (2.0, 2.5), (2.5, 3.5), (3.5, 100)):
        if lo <= price < hi:
            return f"{lo:.2f}–{hi:.2f}" if hi < 100 else f"{lo:.2f}+"
    return "iné"


def _conf_bucket(c: int) -> str:
    return "90–100" if c >= 90 else "80–89" if c >= 80 else "70–79" if c >= 70 else "60–69" if c >= 60 else "<60"


def _summ(items: list[dict]) -> dict:
    n = len(items)
    settled = [i for i in items if i["outcome"] in ("win", "loss", "push")]
    profit = sum(i["profit"] for i in settled)
    staked = sum(1 for i in settled if i["outcome"] != "push") or 0
    clvs = [i["clv"] for i in settled if i["clv"] is not None]
    wins = sum(1 for i in settled if i["outcome"] == "win")
    losses = sum(1 for i in settled if i["outcome"] == "loss")
    return {
        "tips": n, "wins": wins, "losses": losses, "pushes": len(settled) - wins - losses,
        "hit_rate": wins / (wins + losses) if wins + losses else None,
        "profit": round(profit, 3), "roi": profit / len(settled) if settled else None,
        "yield": profit / staked if staked else None,
        "avg_odds": float(np.mean([i["price"] for i in settled])) if settled else None,
        "avg_ev": float(np.mean([i["ev"] for i in items if i["ev"] is not None])) if items else None,
        "avg_clv": float(np.mean(clvs)) if clvs else None,
        "clv_positive_share": float(np.mean(np.array(clvs) > 0)) if clvs else None,
    }


def performance(db: Session, period: str = "all") -> dict:
    since = _since(period)
    # ---------------- odporúčané tipy (finálne predikcie)
    q = (
        select(PredictionMarket, PredictionResult, Prediction, Match, Competition)
        .join(Prediction, Prediction.id == PredictionMarket.prediction_id)
        .join(Match, Match.id == Prediction.match_id)
        .join(Competition, Competition.id == Match.competition_id)
        .outerjoin(PredictionResult, PredictionResult.prediction_market_id == PredictionMarket.id)
        .where(Prediction.is_final.is_(True), PredictionMarket.recommended.is_(True))
    )
    if since:
        q = q.where(Match.kickoff_utc >= since)
    tips = []
    for pm, res, pred, match, comp in db.execute(q).all():
        tips.append({
            "date": match.kickoff_utc, "league": comp.name, "market": pm.market + (f" {pm.line}" if pm.line else ""),
            "price": pm.best_price, "ev": pm.ev, "confidence": pred.confidence_score,
            "outcome": res.outcome if res else "open", "profit": (res.profit_flat or 0.0) if res else 0.0,
            "clv": res.clv if res else None,
        })
    total = _summ(tips)

    def group(key):
        g = defaultdict(list)
        for t in tips:
            g[key(t)].append(t)
        return [{"key": k, **_summ(v)} for k, v in sorted(g.items(), key=lambda kv: str(kv[0]))]

    by_league = group(lambda t: t["league"])
    for row in by_league:
        row["status"] = ("predbežný" if row["tips"] < 30 else "pozitívny" if (row["roi"] or 0) > 0 else "negatívny")

    # vývoj v čase
    timeline, cum, n = [], 0.0, 0
    for t in sorted([t for t in tips if t["outcome"] != "open"], key=lambda t: t["date"]):
        cum += t["profit"]
        n += 1
        timeline.append({"date": t["date"].date().isoformat(), "cumulative_profit": round(cum, 3), "roi": cum / n})

    # ---------------- úspešnosť predikcií (všetky finálne predikcie 1X2)
    pq = select(Prediction, Match).join(Match).where(Prediction.is_final.is_(True), Match.status == "finished",
                                                     Match.home_goals.isnot(None))
    if since:
        pq = pq.where(Match.kickoff_utc >= since)
    preds = db.execute(pq).all()
    correct, ll, brier = 0, [], []
    for pred, m in preds:
        p = pred.probabilities["1X2"]
        res = "H" if m.home_goals > m.away_goals else "D" if m.home_goals == m.away_goals else "A"
        correct += max(p, key=p.get) == res
        ll.append(-np.log(max(p[res], 1e-12)))
        brier.append(sum((p[k] - (1.0 if k == res else 0.0)) ** 2 for k in ("H", "D", "A")))
    analysed_q = select(Prediction.match_id).distinct()
    if since:
        analysed_q = analysed_q.where(Prediction.created_at >= since)
    analysed = len(db.scalars(analysed_q).all())

    # ---------------- stávky: paper vs reálne
    bets = {}
    for mode in ("paper", "real"):
        bq = select(Bet).join(BankrollAccount).where(BankrollAccount.mode == mode, Bet.status != "open")
        if since:
            bq = bq.where(Bet.placed_at >= since)
        bl = db.scalars(bq).all()
        staked = sum(b.stake for b in bl)
        profit = sum(b.profit or 0 for b in bl)
        bets[mode] = {"bets": len(bl), "staked": round(staked, 2), "profit": round(profit, 2),
                      "yield": profit / staked if staked else None,
                      "hit_rate": (sum(b.status == "win" for b in bl) / sum(b.status in ("win", "loss") for b in bl))
                      if any(b.status in ("win", "loss") for b in bl) else None}

    return {
        "period": period,
        "analysed_matches": analysed,
        "predictions": {"final_predictions": len(preds), "accuracy_1x2": correct / len(preds) if preds else None,
                        "logloss_1x2": float(np.mean(ll)) if ll else None, "brier_1x2": float(np.mean(brier)) if brier else None},
        "tips": total,
        "by_league": by_league,
        "by_market": group(lambda t: t["market"]),
        "by_odds": group(lambda t: _odds_bucket(t["price"])),
        "by_confidence": group(lambda t: _conf_bucket(t["confidence"])),
        "timeline": timeline,
        "bets": bets,
        "simulated_profit_units": total["profit"],
        "real_profit": bets["real"]["profit"],
    }
