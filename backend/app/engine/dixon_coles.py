"""Dixon-Coles model (1997) s časovým rozpadom váh a L2 regularizáciou.

Účel: odhadnúť útočnú a obrannú silu každého tímu a výhodu domáceho prostredia,
z nich očakávané góly (lambda) a maticu pravdepodobností presných výsledkov.

Postup fitu:
1. Váhy zápasov w = exp(-xi * dni_od_zápasu)  (polčas ~ ln2/xi dní).
2. Vážená Poissonova regresia log(lambda_home) = home + att_h - def_a,
   log(lambda_away) = att_a - def_h, s L2 penalizáciou (zmenšuje odhady tímov s malou vzorkou
   k priemeru – dôležité pre nováčikov a slovenské ligy).
3. Parameter rho (korekcia nízkych skóre 0:0, 1:0, 0:1, 1:1) jednorozmernou optimalizáciou.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import numpy as np
from scipy.optimize import minimize, minimize_scalar
from scipy.stats import poisson

MAX_GOALS = 10


@dataclass
class DixonColesModel:
    teams: list[str] = field(default_factory=list)
    attack: np.ndarray = field(default_factory=lambda: np.zeros(0))
    defence: np.ndarray = field(default_factory=lambda: np.zeros(0))
    home_adv: float = 0.25
    intercept: float = 0.1
    rho: float = -0.05
    xi: float = 0.0019  # ~ polčas 365 dní
    fitted_until: datetime | None = None
    n_matches: int = 0
    team_match_counts: dict[str, int] = field(default_factory=dict)

    # ------------------------------------------------------------------ fit
    def fit(
        self,
        home: list[str],
        away: list[str],
        home_goals: np.ndarray,
        away_goals: np.ndarray,
        dates: list[datetime],
        ref_date: datetime,
        l2: float = 0.5,
    ) -> "DixonColesModel":
        teams = sorted(set(home) | set(away))
        idx = {t: i for i, t in enumerate(teams)}
        n = len(teams)
        hi = np.array([idx[t] for t in home])
        ai = np.array([idx[t] for t in away])
        hg = np.asarray(home_goals, dtype=float)
        ag = np.asarray(away_goals, dtype=float)
        age_days = np.array([(ref_date - d).total_seconds() / 86400.0 for d in dates])
        w = np.exp(-self.xi * np.clip(age_days, 0, None))
        w = w / w.mean()

        def unpack(p):
            return p[0], p[1], p[2 : 2 + n], p[2 + n : 2 + 2 * n]

        def nll_and_grad(p):
            c, h, att, de = unpack(p)
            lh = np.exp(c + h + att[hi] - de[ai])
            la = np.exp(c + att[ai] - de[hi])
            nll = np.sum(w * (lh - hg * np.log(lh) + la - ag * np.log(la)))
            nll += l2 * (np.sum(att**2) + np.sum(de**2))
            rh = w * (lh - hg)  # d/dlog(lh)
            ra = w * (la - ag)
            g = np.zeros_like(p)
            g[0] = rh.sum() + ra.sum()
            g[1] = rh.sum()
            g_att = np.bincount(hi, rh, n) + np.bincount(ai, ra, n)
            g_def = -np.bincount(ai, rh, n) - np.bincount(hi, ra, n)
            g[2 : 2 + n] = g_att + 2 * l2 * att
            g[2 + n :] = g_def + 2 * l2 * de
            return nll, g

        x0 = np.zeros(2 + 2 * n)
        x0[0], x0[1] = np.log(max(ag.mean(), 0.3)), 0.2
        res = minimize(nll_and_grad, x0, jac=True, method="L-BFGS-B")
        c, h, att, de = unpack(res.x)

        lh = np.exp(c + h + att[hi] - de[ai])
        la = np.exp(c + att[ai] - de[hi])

        def rho_nll(r):
            t = _tau_vec(hg, ag, lh, la, r)
            if np.any(t <= 0):
                return 1e12
            return -np.sum(w * np.log(t))

        lo = max(-0.25, -1 / max(np.max(lh * la), 1e-9) + 1e-6)
        r = minimize_scalar(rho_nll, bounds=(lo, 0.2), method="bounded").x

        self.teams, self.attack, self.defence = teams, att, de
        self.intercept, self.home_adv, self.rho = float(c), float(h), float(r)
        self.fitted_until = ref_date
        self.n_matches = len(hg)
        counts: dict[str, int] = {}
        for t in list(home) + list(away):
            counts[t] = counts.get(t, 0) + 1
        self.team_match_counts = counts
        return self

    # ------------------------------------------------------------------ predikcia
    def expected_goals(self, home: str, away: str) -> tuple[float, float]:
        idx = {t: i for i, t in enumerate(self.teams)}
        # Neznámy tím (nováčik bez histórie) = priemerný tím. Confidence Score to penalizuje.
        ah = self.attack[idx[home]] if home in idx else 0.0
        dh = self.defence[idx[home]] if home in idx else 0.0
        aa = self.attack[idx[away]] if away in idx else 0.0
        da = self.defence[idx[away]] if away in idx else 0.0
        lh = float(np.exp(self.intercept + self.home_adv + ah - da))
        la = float(np.exp(self.intercept + aa - dh))
        return lh, la

    def knows(self, team: str) -> bool:
        return team in self.teams

    def to_dict(self) -> dict:
        return {
            "teams": self.teams,
            "attack": self.attack.tolist(),
            "defence": self.defence.tolist(),
            "home_adv": self.home_adv,
            "intercept": self.intercept,
            "rho": self.rho,
            "xi": self.xi,
            "fitted_until": self.fitted_until.isoformat() if self.fitted_until else None,
            "n_matches": self.n_matches,
            "team_match_counts": self.team_match_counts,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "DixonColesModel":
        m = cls()
        m.teams = d["teams"]
        m.attack = np.array(d["attack"])
        m.defence = np.array(d["defence"])
        m.home_adv, m.intercept, m.rho, m.xi = d["home_adv"], d["intercept"], d["rho"], d["xi"]
        m.fitted_until = datetime.fromisoformat(d["fitted_until"]) if d.get("fitted_until") else None
        m.n_matches = d.get("n_matches", 0)
        m.team_match_counts = d.get("team_match_counts", {})
        return m


def _tau_vec(x, y, lh, la, rho):
    t = np.ones_like(lh)
    t = np.where((x == 0) & (y == 0), 1 - lh * la * rho, t)
    t = np.where((x == 0) & (y == 1), 1 + lh * rho, t)
    t = np.where((x == 1) & (y == 0), 1 + la * rho, t)
    t = np.where((x == 1) & (y == 1), 1 - rho, t)
    return t


def score_matrix(lambda_home: float, lambda_away: float, rho: float = 0.0, max_goals: int = MAX_GOALS) -> np.ndarray:
    """Matica P(domáci=i, hostia=j) s Dixon-Coles korekciou, normalizovaná na súčet 1."""
    g = np.arange(max_goals + 1)
    m = np.outer(poisson.pmf(g, lambda_home), poisson.pmf(g, lambda_away))
    m[0, 0] *= max(1 - lambda_home * lambda_away * rho, 1e-6)
    m[0, 1] *= max(1 + lambda_home * rho, 1e-6)
    m[1, 0] *= max(1 + lambda_away * rho, 1e-6)
    m[1, 1] *= max(1 - rho, 1e-6)
    return m / m.sum()
