"""Value betting: odstránenie marže, fair odds, EV, value %, edge a CLV."""
from __future__ import annotations

from scipy.optimize import brentq


def implied_probability(price: float) -> float:
    return 1.0 / price


def remove_margin(prices: list[float], method: str = "power") -> list[float]:
    """Trhové pravdepodobnosti bez marže.

    power: p_i = (1/o_i)^k, k také, aby súčet bol 1 (lepšie rieši favorite-longshot bias než proporcionálna).
    """
    raw = [1.0 / p for p in prices]
    if method == "proportional" or len(prices) < 2:
        s = sum(raw)
        return [r / s for r in raw]
    if sum(raw) <= 1.0:
        s = sum(raw)
        return [r / s for r in raw]
    k = brentq(lambda k: sum(r**k for r in raw) - 1.0, 1.0, 10.0)
    return [r**k for r in raw]


def fair_odds(probability: float) -> float:
    return 1.0 / max(probability, 1e-9)


def expected_value(probability: float, price: float) -> float:
    """EV = p × kurz − 1  (napr. 0,60 × 1,90 − 1 = +0,14)."""
    return probability * price - 1.0


def value_percentage(probability: float, price: float) -> float:
    return probability / implied_probability(price) - 1.0


def closing_line_value(taken_price: float, closing_price: float) -> float:
    """CLV = kurz pri tipe / záverečný kurz − 1. Kladné CLV = získali sme lepší kurz ako trh na konci."""
    return taken_price / closing_price - 1.0


def evaluate_selection(probability: float, price: float | None, market_probability: float | None) -> dict:
    out = {
        "probability": probability,
        "fair_odds": fair_odds(probability),
        "best_price": price,
        "implied_probability": None,
        "market_probability": market_probability,
        "ev": None,
        "value_pct": None,
        "edge": None,
    }
    if price:
        out["implied_probability"] = implied_probability(price)
        out["ev"] = expected_value(probability, price)
        out["value_pct"] = value_percentage(probability, price)
    if market_probability is not None:
        out["edge"] = probability - market_probability
    return out
