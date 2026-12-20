"""Odvodenie všetkých stávkových trhov z jednej matice skóre.

Všetky trhy pochádzajú z tej istej matice, preto sú matematicky konzistentné:
H + D + A = 1, Over + Under = 1, dvojitá šanca = súčet príslušných výsledkov atď.
"""
from __future__ import annotations

import numpy as np

OU_LINES = (0.5, 1.5, 2.5, 3.5, 4.5)


def markets_from_matrix(m: np.ndarray) -> dict:
    n = m.shape[0]
    i, j = np.indices(m.shape)
    total = i + j
    home = float(m[i > j].sum())
    draw = float(np.trace(m))
    away = float(m[i < j].sum())
    out: dict = {
        "1X2": {"H": home, "D": draw, "A": away},
        "DC": {"1X": home + draw, "12": home + away, "X2": draw + away},
        "DNB": {"H": home / (home + away), "A": away / (home + away)},
        "BTTS": {"YES": float(m[1:, 1:].sum()), "NO": float(1 - m[1:, 1:].sum())},
        "OU": {},
        "AH": {},
        "TEAM_TOTAL": {},
    }
    for line in OU_LINES:
        over = float(m[total > line].sum())
        out["OU"][str(line)] = {"OVER": over, "UNDER": 1 - over}
    # Ázijský handicap domácich -0.5 / +0.5 / -1.5 a +1.5
    diff = i - j
    out["AH"]["-0.5"] = {"H": float(m[diff > 0].sum()), "A": float(m[diff <= 0].sum())}
    out["AH"]["+0.5"] = {"H": float(m[diff >= 0].sum()), "A": float(m[diff < 0].sum())}
    out["AH"]["-1.5"] = {"H": float(m[diff > 1].sum()), "A": float(m[diff <= 1].sum())}
    out["AH"]["+1.5"] = {"H": float(m[diff >= -1].sum()), "A": float(m[diff < -1].sum())}
    hm, am = m.sum(axis=1), m.sum(axis=0)
    out["TEAM_TOTAL"]["home_over_0.5"] = float(1 - hm[0])
    out["TEAM_TOTAL"]["home_over_1.5"] = float(1 - hm[0] - hm[1])
    out["TEAM_TOTAL"]["away_over_0.5"] = float(1 - am[0])
    out["TEAM_TOTAL"]["away_over_1.5"] = float(1 - am[0] - am[1])
    return out


def top_scores(m: np.ndarray, k: int = 10) -> list[dict]:
    flat = [(float(m[a, b]), a, b) for a in range(m.shape[0]) for b in range(m.shape[1])]
    flat.sort(reverse=True)
    return [{"score": f"{a}:{b}", "probability": p} for p, a, b in flat[:k]]


def selection_won(market: str, selection: str, line: float | None, hg: int, ag: int) -> str:
    """Vyhodnotenie výberu: win/loss/push."""
    if market == "1X2":
        res = "H" if hg > ag else "D" if hg == ag else "A"
        return "win" if selection == res else "loss"
    if market == "DC":
        res = "H" if hg > ag else "D" if hg == ag else "A"
        ok = {"1X": res in "HD", "12": res in "HA", "X2": res in "DA"}[selection]
        return "win" if ok else "loss"
    if market == "DNB":
        if hg == ag:
            return "push"
        return "win" if (selection == "H") == (hg > ag) else "loss"
    if market == "BTTS":
        yes = hg > 0 and ag > 0
        return "win" if (selection == "YES") == yes else "loss"
    if market == "OU":
        t = hg + ag
        if t == line:
            return "push"
        return "win" if (selection == "OVER") == (t > line) else "loss"
    if market == "AH":
        d = hg - ag + (line or 0)
        if d == 0:
            return "push"
        return "win" if (selection == "H") == (d > 0) else "loss"
    raise ValueError(f"Neznámy trh {market}")
