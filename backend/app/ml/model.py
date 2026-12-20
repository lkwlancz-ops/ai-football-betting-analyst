"""Predikčné modely a ich vyhodnotenie.

Algoritmy:
- dixon_coles: čistý Dixon-Coles (sila útoku/obrany + domáca výhoda, časový rozpad).
- dc_lgbm_ensemble: Dixon-Coles + LightGBM Poisson regresia gólov na point-in-time features
  (forma 5/10/15, Elo, strely na bránu, xG, doma/vonku, únava, výkon proti podobne silným).
  Výsledné lambdy = w·DC + (1−w)·GBM, váha w sa učí na validačných dátach.

Všetky trhy sa potom odvádzajú z jednej matice skóre (konzistencia pravdepodobností).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import joblib
import numpy as np
import pandas as pd

from app.engine.dixon_coles import score_matrix
from app.engine.markets import markets_from_matrix
from app.ml.features import FEATURES, fit_dc_for

DC_COLUMNS = ["dc_lh", "dc_la"]


@dataclass
class ModelConfig:
    algorithm: str = "dixon_coles"
    xi: float = 0.0019
    l2: float = 0.5
    years: float = 3.0
    blend_w: float = 1.0
    lgbm_params: dict = field(default_factory=dict)
    lgbm_home: object | None = None
    lgbm_away: object | None = None
    features: list[str] = field(default_factory=lambda: list(FEATURES))

    def public_params(self) -> dict:
        return {"xi": self.xi, "l2": self.l2, "years": self.years, "blend_w": self.blend_w,
                "lgbm_params": self.lgbm_params}

    def save(self, path: str) -> None:
        joblib.dump(self, path)

    @staticmethod
    def load(path: str) -> "ModelConfig":
        return joblib.load(path)


# ---------------------------------------------------------------------- Dixon-Coles walk-forward
def walk_forward_dc(df: pd.DataFrame, cfg: ModelConfig, start: pd.Timestamp | None = None,
                    freq: str = "MS") -> pd.DataFrame:
    """Out-of-sample DC lambdy: pre každý mesiac sa model fituje iba na dátach pred jeho začiatkom."""
    rows = []
    for comp_id, g in df.groupby("competition_id"):
        first = g.kickoff.min() + pd.Timedelta(days=300)
        s = max(first, start) if start is not None else first
        bounds = list(pd.date_range(s.normalize().replace(day=1), g.kickoff.max() + pd.Timedelta(days=32), freq=freq, tz="UTC"))
        for b0, b1 in zip(bounds[:-1], bounds[1:]):
            block = g[(g.kickoff >= b0) & (g.kickoff < b1)]
            if block.empty:
                continue
            model = fit_dc_for(df, comp_id, b0.to_pydatetime(), cfg.years, cfg.xi, cfg.l2)
            if model is None:
                continue
            for r in block.itertuples(index=False):
                lh, la = model.expected_goals(r.home, r.away)
                rows.append({"match_id": r.match_id, "dc_lh": lh, "dc_la": la, "dc_rho": model.rho,
                             "dc_known": int(model.knows(r.home) and model.knows(r.away))})
    return pd.DataFrame(rows).set_index("match_id") if rows else pd.DataFrame(columns=["dc_lh", "dc_la", "dc_rho", "dc_known"])


def current_dc_lambdas(df: pd.DataFrame, cfg: ModelConfig, match_ids: list[int], now: datetime) -> pd.DataFrame:
    rows = []
    sub = df[df.match_id.isin(match_ids)]
    for comp_id, g in sub.groupby("competition_id"):
        model = fit_dc_for(df, comp_id, now, cfg.years, cfg.xi, cfg.l2)
        for r in g.itertuples(index=False):
            if model is None:
                continue
            lh, la = model.expected_goals(r.home, r.away)
            rows.append({"match_id": r.match_id, "dc_lh": lh, "dc_la": la, "dc_rho": model.rho,
                         "dc_known": int(model.knows(r.home) and model.knows(r.away)),
                         "dc_n_home": model.team_match_counts.get(r.home, 0),
                         "dc_n_away": model.team_match_counts.get(r.away, 0)})
    return pd.DataFrame(rows).set_index("match_id") if rows else pd.DataFrame()


# ---------------------------------------------------------------------- lambdy z konfigurácie
def predict_lambdas(cfg: ModelConfig, X: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """X musí obsahovať features + dc_lh, dc_la."""
    lh, la = X["dc_lh"].values.astype(float), X["dc_la"].values.astype(float)
    if cfg.algorithm == "dc_lgbm_ensemble" and cfg.lgbm_home is not None:
        Z = X[cfg.features + DC_COLUMNS]
        gh = cfg.lgbm_home.predict(Z)
        ga = cfg.lgbm_away.predict(Z)
        lh = cfg.blend_w * lh + (1 - cfg.blend_w) * gh
        la = cfg.blend_w * la + (1 - cfg.blend_w) * ga
    return np.clip(lh, 0.15, 5.0), np.clip(la, 0.1, 5.0)


def market_probs(lh: np.ndarray, la: np.ndarray, rho: np.ndarray) -> pd.DataFrame:
    out = []
    for a, b, r in zip(lh, la, rho):
        mk = markets_from_matrix(score_matrix(a, b, r))
        out.append({"H": mk["1X2"]["H"], "D": mk["1X2"]["D"], "A": mk["1X2"]["A"],
                    "O25": mk["OU"]["2.5"]["OVER"], "BTTS": mk["BTTS"]["YES"]})
    return pd.DataFrame(out)


# ---------------------------------------------------------------------- metriky
def outcome_index(hg: np.ndarray, ag: np.ndarray) -> np.ndarray:
    return np.where(hg > ag, 0, np.where(hg == ag, 1, 2))


def per_match_logloss(P: np.ndarray, y: np.ndarray) -> np.ndarray:
    return -np.log(np.clip(P[np.arange(len(y)), y], 1e-12, 1))


def expected_calibration_error(p: np.ndarray, y: np.ndarray, bins: int = 10) -> tuple[float, list[dict]]:
    edges = np.linspace(0, 1, bins + 1)
    ece, table = 0.0, []
    for i in range(bins):
        mask = (p >= edges[i]) & (p < edges[i + 1] if i < bins - 1 else p <= edges[i + 1])
        if mask.sum() == 0:
            continue
        pa, oa = float(p[mask].mean()), float(y[mask].mean())
        ece += mask.mean() * abs(pa - oa)
        table.append({"bin": i, "predicted_avg": pa, "observed_freq": oa, "count": int(mask.sum())})
    return float(ece), table


def evaluate(probs: pd.DataFrame, hg: np.ndarray, ag: np.ndarray, odds: pd.DataFrame | None = None,
             min_ev: float = 0.04, min_odds: float = 1.4, max_odds: float = 5.0) -> dict:
    P = probs[["H", "D", "A"]].values
    y = outcome_index(hg, ag)
    Y = np.eye(3)[y]
    ll = per_match_logloss(P, y)
    o25 = ((hg + ag) > 2.5).astype(float)
    p25 = probs["O25"].values
    ece_1x2, cal_1x2 = expected_calibration_error(P.ravel(), Y.ravel())
    ece_o25, cal_o25 = expected_calibration_error(p25, o25)
    cum_p, cum_y = np.cumsum(P, axis=1), np.cumsum(Y, axis=1)
    res = {
        "n": int(len(y)),
        "logloss_1x2": float(ll.mean()),
        "brier_1x2": float(((P - Y) ** 2).sum(axis=1).mean()),
        "rps_1x2": float((((cum_p - cum_y) ** 2)[:, :2].sum(axis=1) / 2).mean()),
        "ece_1x2": ece_1x2,
        "logloss_ou25": float(-(o25 * np.log(np.clip(p25, 1e-12, 1)) + (1 - o25) * np.log(np.clip(1 - p25, 1e-12, 1))).mean()),
        "brier_ou25": float(((p25 - o25) ** 2).mean()),
        "ece_ou25": ece_o25,
        "accuracy_1x2": float((P.argmax(axis=1) == y).mean()),
        "_calibration": {"1X2": cal_1x2, "OU2.5": cal_o25},
        "_per_match_logloss": ll,
    }
    if odds is not None and len(odds) == len(probs):
        res["betting"] = simulate_betting(probs, y, o25, odds, min_ev, min_odds, max_odds)
    return res


def simulate_betting(probs: pd.DataFrame, y: np.ndarray, o25: np.ndarray, odds: pd.DataFrame,
                     min_ev: float, min_odds: float, max_odds: float) -> dict:
    """Backtest flat stávok (1 j.) na predzápasových kurzoch; CLV voči záverečnému kurzu."""
    profits, clvs, prices, by_market = [], [], [], {}
    for i in range(len(probs)):
        cands = []
        for k, sel in enumerate(("H", "D", "A")):
            price = odds.iloc[i].get(f"pre_{sel}")
            if price and not np.isnan(price):
                cands.append(("1X2", sel, probs.iloc[i][sel], price, odds.iloc[i].get(f"close_{sel}"), y[i] == k))
        for sel, p, won in (("OVER", probs.iloc[i]["O25"], o25[i] == 1), ("UNDER", 1 - probs.iloc[i]["O25"], o25[i] == 0)):
            price = odds.iloc[i].get(f"pre_{sel}")
            if price and not np.isnan(price):
                cands.append(("OU2.5", sel, p, price, odds.iloc[i].get(f"close_{sel}"), won))
        best = None
        for c in cands:
            ev = c[2] * c[3] - 1
            if ev >= min_ev and min_odds <= c[3] <= max_odds and (best is None or ev > best[0]):
                best = (ev, c)
        if best is None:
            continue
        _, (mk, sel, p, price, close, won) = best
        pr = price - 1 if won else -1.0
        profits.append(pr)
        prices.append(price)
        by_market.setdefault(mk, []).append(pr)
        if close and not np.isnan(close):
            clvs.append(price / close - 1)
    n = len(profits)
    return {
        "bets": n,
        "profit": float(np.sum(profits)) if n else 0.0,
        "roi": float(np.mean(profits)) if n else 0.0,
        "avg_odds": float(np.mean(prices)) if n else None,
        "avg_clv": float(np.mean(clvs)) if clvs else None,
        "clv_positive_share": float(np.mean(np.array(clvs) > 0)) if clvs else None,
        "by_market": {k: {"bets": len(v), "roi": float(np.mean(v))} for k, v in by_market.items()},
    }


def paired_bootstrap_pvalue(ll_new: np.ndarray, ll_old: np.ndarray, n_boot: int = 2000, seed: int = 7) -> float:
    """P-hodnota, že nový model NIE JE lepší (podiel bootstrap priemerov rozdielu >= 0)."""
    d = ll_new - ll_old
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(d), size=(n_boot, len(d)))
    means = d[idx].mean(axis=1)
    return float((means >= 0).mean())


def fit_lgbm(X: pd.DataFrame, y: np.ndarray, Xv: pd.DataFrame, yv: np.ndarray, params: dict):
    import lightgbm as lgb

    m = lgb.LGBMRegressor(objective="poisson", n_estimators=2000, learning_rate=params.get("learning_rate", 0.03),
                          num_leaves=params.get("num_leaves", 15), min_child_samples=params.get("min_child_samples", 60),
                          subsample=0.8, subsample_freq=1, colsample_bytree=0.8, reg_lambda=params.get("reg_lambda", 5.0),
                          verbose=-1, random_state=42)
    m.fit(X, y, eval_set=[(Xv, yv)], callbacks=[lgb.early_stopping(100, verbose=False)])
    return m


def refit_lgbm(X: pd.DataFrame, y: np.ndarray, params: dict, n_estimators: int):
    import lightgbm as lgb

    m = lgb.LGBMRegressor(objective="poisson", n_estimators=max(n_estimators, 50), learning_rate=params.get("learning_rate", 0.03),
                          num_leaves=params.get("num_leaves", 15), min_child_samples=params.get("min_child_samples", 60),
                          subsample=0.8, subsample_freq=1, colsample_bytree=0.8, reg_lambda=params.get("reg_lambda", 5.0),
                          verbose=-1, random_state=42)
    m.fit(X, y)
    return m
