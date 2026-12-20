"""Bankroll: zostatok, denná expozícia, krivka a drawdown."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.engine.staking import max_drawdown
from app.models import BankrollAccount, BankrollLedger, Bet


def account_balance(db: Session, acc: BankrollAccount) -> float:
    changes = db.scalar(select(func.coalesce(func.sum(BankrollLedger.change), 0.0)).where(BankrollLedger.account_id == acc.id))
    return round(acc.starting_balance + float(changes), 2)


def remaining_daily_exposure(db: Session, acc: BankrollAccount, max_daily_pct: float) -> float:
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    staked = db.scalar(select(func.coalesce(func.sum(Bet.stake), 0.0)).where(Bet.account_id == acc.id, Bet.placed_at >= start))
    return max(account_balance(db, acc) * max_daily_pct - float(staked), 0.0)


def bankroll_curve(db: Session, acc: BankrollAccount) -> dict:
    """Krivka po vyrovnaní stávok (otvorené vklady sa rátajú ako neuzavretá expozícia, nie strata)."""
    bets = db.scalars(select(Bet).where(Bet.account_id == acc.id, Bet.status != "open").order_by(Bet.settled_at)).all()
    bal = acc.starting_balance
    points = [{"ts": acc.created_at.isoformat(), "balance": round(bal, 2)}]
    for b in bets:
        bal += b.profit or 0.0
        points.append({"ts": (b.settled_at or b.placed_at).isoformat(), "balance": round(bal, 2), "bet_id": b.id})
    dd = max_drawdown([p["balance"] for p in points])
    open_bets = db.scalars(select(Bet).where(Bet.account_id == acc.id, Bet.status == "open")).all()
    staked = sum(b.stake for b in bets)
    profit = sum(b.profit or 0 for b in bets)
    wins = sum(1 for b in bets if b.status == "win")
    return {
        "account": {"id": acc.id, "name": acc.name, "mode": acc.mode, "currency": acc.currency,
                    "starting_balance": acc.starting_balance, "kelly_fraction": acc.kelly_fraction,
                    "max_stake_pct": acc.max_stake_pct, "auto_paper_bets": acc.auto_paper_bets},
        "balance": account_balance(db, acc),
        "settled_balance": round(bal, 2),
        "open_exposure": round(sum(b.stake for b in open_bets), 2),
        "curve": points,
        "profit": round(profit, 2),
        "staked": round(staked, 2),
        "yield": profit / staked if staked else None,
        "roi": profit / acc.starting_balance if acc.starting_balance else None,
        "bets_settled": len(bets),
        "bets_open": len(open_bets),
        "win_rate": wins / len(bets) if bets else None,
        **dd,
    }
