"""Money management: konzervatívny Fractional Kelly so stropmi.

Žiadny martingale, žiadne navyšovanie po prehrách – vklad závisí iba od aktuálneho bankrollu a EV.
"""
from __future__ import annotations


def kelly_fraction(probability: float, price: float) -> float:
    """Plný Kelly: f* = (p·o − 1) / (o − 1). Záporné = nestaviť."""
    if price <= 1.0:
        return 0.0
    return max((probability * price - 1.0) / (price - 1.0), 0.0)


def recommended_stake(
    probability: float,
    price: float,
    bankroll: float,
    fraction: float = 0.25,
    max_stake_pct: float = 0.02,
    remaining_daily_exposure: float | None = None,
) -> dict:
    fraction = min(fraction, 0.25)  # tvrdý strop 0,25 Kelly
    full = kelly_fraction(probability, price)
    f = min(full * fraction, max_stake_pct)
    stake = round(bankroll * f, 2)
    if remaining_daily_exposure is not None:
        stake = max(min(stake, round(remaining_daily_exposure, 2)), 0.0)
    return {
        "full_kelly": full,
        "applied_fraction": f,
        "stake": stake,
        "potential_profit": round(stake * (price - 1.0), 2),
    }


def max_drawdown(balances: list[float]) -> dict:
    peak, mdd, mdd_pct = float("-inf"), 0.0, 0.0
    for b in balances:
        peak = max(peak, b)
        dd = peak - b
        if dd > mdd:
            mdd = dd
            mdd_pct = dd / peak if peak > 0 else 0.0
    return {"max_drawdown": round(mdd, 2), "max_drawdown_pct": mdd_pct}
