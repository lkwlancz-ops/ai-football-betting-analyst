"""Tréning, walk-forward validácia a champion–challenger nasadzovanie modelov.

Postup jedného tréningového behu:
1. Point-in-time features + out-of-sample Dixon-Coles lambdy (mesačný walk-forward).
2. Časové rozdelenie: train < validácia < test (test = posledných ~20 % obdobia, pri ladení sa nepoužije).
3. Kandidáti: Dixon-Coles s rôznym časovým rozpadom (xi) a DC+LightGBM ensemble s malou mriežkou
   hyperparametrov. Víťaz sa vyberá IBA na validácii.
4. Víťaz aj konfigurácia aktuálneho produkčného modelu sa natrénujú na rovnakom okne (train+val)
   a porovnajú na teste: log-loss, Brier, ECE (kalibrácia), backtest ROI a CLV.
5. Nový model ide do produkcie iba ak má nižší log-loss, rozdiel je štatisticky významný
   (párový bootstrap, p < 0,10) a nezhorší kalibráciu. Inak ostáva ako kandidát.
6. Všetko sa eviduje (model_versions, training_runs, feature_importance, calibration_bins);
   návrat k predchádzajúcej verzii je jedno volanie (activate_version).
"""
from __future__ import annotations

import os
from datetime import datetime, timezone

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.ml.features import FEATURES, build_features, load_matches
from app.ml.model import (
    DC_COLUMNS,
    ModelConfig,
    evaluate,
    fit_lgbm,
    market_probs,
    paired_bootstrap_pvalue,
    predict_lambdas,
    refit_lgbm,
    walk_forward_dc,
)
from app.models import CalibrationBin, FeatureImportance, ModelVersion, OddsSnapshot, TrainingRun

XI_GRID = (0.0012, 0.0019, 0.003)
LGBM_GRID = (
    {"num_leaves": 7, "min_child_samples": 80, "learning_rate": 0.03, "reg_lambda": 5.0},
    {"num_leaves": 15, "min_child_samples": 60, "learning_rate": 0.03, "reg_lambda": 5.0},
)


# ---------------------------------------------------------------------- registry
def production_version(db: Session) -> ModelVersion | None:
    return db.scalar(select(ModelVersion).where(ModelVersion.status == "production").order_by(ModelVersion.promoted_at.desc()))


def load_config(version: ModelVersion | None) -> ModelConfig:
    if version is None:
        return ModelConfig()
    if version.artifact_path and os.path.exists(version.artifact_path):
        return ModelConfig.load(version.artifact_path)
    p = version.params or {}
    return ModelConfig(algorithm=version.algorithm, xi=p.get("xi", 0.0019), l2=p.get("l2", 0.5), years=p.get("years", 3.0))


def ensure_baseline(db: Session) -> ModelVersion:
    v = production_version(db)
    if v:
        return v
    cfg = ModelConfig()
    v = ModelVersion(name="dixon-coles", version="1.0.0", algorithm="dixon_coles", params=cfg.public_params(),
                     feature_set=[], status="production", promoted_at=datetime.now(timezone.utc),
                     notes="Východiskový model pred prvým tréningom.")
    db.add(v)
    db.commit()
    return v


def activate_version(db: Session, version_id: int) -> ModelVersion:
    """Rollback/aktivácia: zvolená verzia sa stane produkčnou, aktuálna sa vyradí."""
    target = db.get(ModelVersion, version_id)
    if target is None:
        raise ValueError("Verzia neexistuje")
    for v in db.scalars(select(ModelVersion).where(ModelVersion.status == "production")):
        v.status = "retired"
    target.status = "production"
    target.promoted_at = datetime.now(timezone.utc)
    db.commit()
    return target


def _next_version(db: Session, name: str) -> str:
    versions = db.scalars(select(ModelVersion.version).where(ModelVersion.name == name)).all()
    if not versions:
        return "1.0.0"
    major, minor, _ = max(tuple(int(x) for x in v.split(".")) for v in versions)
    return f"{major}.{minor + 1}.0"


# ---------------------------------------------------------------------- dáta
def load_odds_frame(db: Session, match_ids: list[int]) -> pd.DataFrame:
    """Predzápasové a záverečné kurzy (Pinnacle, inak priemer trhu) pre backtest."""
    rows = db.execute(
        select(OddsSnapshot.match_id, OddsSnapshot.bookmaker, OddsSnapshot.market, OddsSnapshot.selection,
               OddsSnapshot.line, OddsSnapshot.price, OddsSnapshot.is_closing)
        .where(OddsSnapshot.match_id.in_(match_ids), OddsSnapshot.bookmaker.in_(["Pinnacle", "Average"]))
    ).all()
    data: dict[int, dict] = {}
    for mid, book, market, sel, line, price, closing in rows:
        if market == "OU" and line != 2.5:
            continue
        key = f"{'close' if closing else 'pre'}_{sel}"
        d = data.setdefault(mid, {})
        if book == "Pinnacle" or key not in d:
            d[key] = price
    return pd.DataFrame.from_dict(data, orient="index")


def _probs(cfg: ModelConfig, X: pd.DataFrame) -> pd.DataFrame:
    lh, la = predict_lambdas(cfg, X)
    return market_probs(lh, la, X["dc_rho"].values)


def _fit_ensemble(cfg: ModelConfig, tr: pd.DataFrame, va: pd.DataFrame, params: dict) -> tuple[ModelConfig, dict]:
    cols = FEATURES + DC_COLUMNS
    mh = fit_lgbm(tr[cols], tr.hg.values, va[cols], va.hg.values, params)
    ma = fit_lgbm(tr[cols], tr.ag.values, va[cols], va.ag.values, params)
    best_w, best_ll = 1.0, np.inf
    for w in np.linspace(0, 1, 11):
        c = ModelConfig(algorithm="dc_lgbm_ensemble", xi=cfg.xi, l2=cfg.l2, years=cfg.years, blend_w=float(w),
                        lgbm_params=params, lgbm_home=mh, lgbm_away=ma)
        ll = evaluate(_probs(c, va), va.hg.values, va.ag.values)["logloss_1x2"]
        if ll < best_ll:
            best_w, best_ll = float(w), ll
    out = ModelConfig(algorithm="dc_lgbm_ensemble", xi=cfg.xi, l2=cfg.l2, years=cfg.years, blend_w=best_w,
                      lgbm_params={**params, "n_home": int(mh.best_iteration_ or 200), "n_away": int(ma.best_iteration_ or 200)},
                      lgbm_home=mh, lgbm_away=ma)
    return out, {"val_logloss": best_ll}


def _refit_on(cfg: ModelConfig, data: pd.DataFrame) -> ModelConfig:
    if cfg.algorithm != "dc_lgbm_ensemble":
        return cfg
    cols = FEATURES + DC_COLUMNS
    p = cfg.lgbm_params
    return ModelConfig(algorithm=cfg.algorithm, xi=cfg.xi, l2=cfg.l2, years=cfg.years, blend_w=cfg.blend_w, lgbm_params=p,
                       lgbm_home=refit_lgbm(data[cols], data.hg.values, p, p.get("n_home", 200)),
                       lgbm_away=refit_lgbm(data[cols], data.ag.values, p, p.get("n_away", 200)))


def _clean(metrics: dict) -> dict:
    return {k: v for k, v in metrics.items() if not k.startswith("_")}


# ---------------------------------------------------------------------- hlavný beh
def run_training(db: Session, test_fraction: float = 0.2, min_matches: int = 600) -> TrainingRun:
    settings = get_settings()
    run = TrainingRun(status="running")
    db.add(run)
    db.commit()
    try:
        df = load_matches(db)
        finished = df[(df.status == "finished") & df.hg.notna()] if not df.empty else df
        if len(finished) < min_matches:
            run.status, run.decision = "skipped", f"Málo dát na tréning ({len(finished)} zápasov, treba aspoň {min_matches})."
            run.finished_at = datetime.now(timezone.utc)
            db.commit()
            return run
        feats = build_features(df)
        champion = production_version(db) or ensure_baseline(db)
        champ_cfg = load_config(champion)

        dc_cache: dict[float, pd.DataFrame] = {}

        def dataset(xi: float) -> pd.DataFrame:
            if xi not in dc_cache:
                dc_cache[xi] = walk_forward_dc(df, ModelConfig(xi=xi, l2=champ_cfg.l2, years=champ_cfg.years))
            d = finished.drop(columns=["is_top_league"]).set_index("match_id").join(feats, how="inner").join(dc_cache[xi], how="inner")
            d = d[d.dc_known == 1].sort_values("kickoff")
            d[FEATURES] = d[FEATURES].astype(float)
            return d

        base = dataset(champ_cfg.xi)
        # časové rozdelenie podľa počtu zápasov (posledných 20 % = test, predchádzajúcich 20 % = validácia)
        t1 = base.kickoff.max()
        ko = base.kickoff.sort_values().reset_index(drop=True)
        test_from = ko.iloc[int(len(ko) * (1 - test_fraction))]
        val_from = ko.iloc[int(len(ko) * (1 - 2 * test_fraction))]

        def split(d):
            return d[d.kickoff < val_from], d[(d.kickoff >= val_from) & (d.kickoff < test_from)], d[d.kickoff >= test_from]

        # ---- výber kandidáta iba na validácii
        candidates: list[tuple[float, ModelConfig, str]] = []
        for xi in XI_GRID:
            d = dataset(xi)
            tr, va, _ = split(d)
            c = ModelConfig(algorithm="dixon_coles", xi=xi, l2=champ_cfg.l2, years=champ_cfg.years)
            candidates.append((evaluate(_probs(c, va), va.hg.values, va.ag.values)["logloss_1x2"], c, "dixon-coles"))
            if xi == champ_cfg.xi or xi == XI_GRID[1]:
                for params in LGBM_GRID:
                    ens, info = _fit_ensemble(c, tr, va, params)
                    candidates.append((info["val_logloss"], ens, "dc-lgbm-ensemble"))
        candidates.sort(key=lambda x: x[0])
        val_ll, challenger, chall_name = candidates[0]

        # ---- férové porovnanie na teste: obe konfigurácie natrénované na rovnakom okne (train+val)
        d_ch = dataset(challenger.xi)
        trva_ch, test_ch = d_ch[d_ch.kickoff < test_from], d_ch[d_ch.kickoff >= test_from]
        challenger_final = _refit_on(challenger, trva_ch)

        d_cp = dataset(champ_cfg.xi)
        trva_cp, test_cp = d_cp[d_cp.kickoff < test_from], d_cp[d_cp.kickoff >= test_from]
        champ_eval_cfg = champ_cfg
        if champ_cfg.algorithm == "dc_lgbm_ensemble":
            champ_eval_cfg = _refit_on(champ_cfg, trva_cp)

        common = test_ch.index.intersection(test_cp.index)
        test_ch, test_cp = test_ch.loc[common], test_cp.loc[common]
        odds = load_odds_frame(db, list(common)).reindex(common)
        kw = dict(odds=odds, min_ev=settings.min_ev_top, min_odds=settings.min_odds, max_odds=settings.max_odds)
        m_new = evaluate(_probs(challenger_final, test_ch), test_ch.hg.values, test_ch.ag.values, **kw)
        m_old = evaluate(_probs(champ_eval_cfg, test_cp), test_cp.hg.values, test_cp.ag.values, **kw)
        # Benchmark: trh (Pinnacle bez marže) – ukazuje, ako ďaleko je model od efektívneho trhu
        market_ll = _market_logloss(odds, test_ch.hg.values, test_ch.ag.values)

        pval = paired_bootstrap_pvalue(m_new["_per_match_logloss"], m_old["_per_match_logloss"])
        better = m_new["logloss_1x2"] < m_old["logloss_1x2"]
        calib_ok = m_new["ece_1x2"] <= m_old["ece_1x2"] + 0.01
        promote = bool(better and pval < 0.10 and calib_ok)

        # ---- finálny model na všetkých dátach (ak sa nasadzuje)
        final_cfg = _refit_on(challenger, d_ch) if promote else challenger_final
        name = chall_name
        version = ModelVersion(
            name=name, version=_next_version(db, name), algorithm=final_cfg.algorithm, params=final_cfg.public_params(),
            feature_set=(FEATURES + DC_COLUMNS) if final_cfg.algorithm == "dc_lgbm_ensemble" else [],
            trained_until=t1.to_pydatetime(), metrics={"test": _clean(m_new), "validation_logloss": val_ll},
            status="candidate", parent_version_id=champion.id,
        )
        db.add(version)
        db.flush()
        os.makedirs(settings.model_dir, exist_ok=True)
        path = os.path.join(settings.model_dir, f"{name}-{version.version}.joblib")
        final_cfg.save(path)
        version.artifact_path = path

        if final_cfg.algorithm == "dc_lgbm_ensemble":
            imp = pd.Series(final_cfg.lgbm_home.feature_importances_, index=FEATURES + DC_COLUMNS) + \
                pd.Series(final_cfg.lgbm_away.feature_importances_, index=FEATURES + DC_COLUMNS)
            imp = imp / imp.sum()
            for f, v in imp.sort_values(ascending=False).items():
                db.add(FeatureImportance(model_version_id=version.id, feature=f, importance=float(v)))
        for market, table in m_new["_calibration"].items():
            for b in table:
                db.add(CalibrationBin(model_version_id=version.id, market=market, bin_index=b["bin"],
                                      predicted_avg=b["predicted_avg"], observed_freq=b["observed_freq"], count=b["count"]))

        reasons = []
        reasons.append(f"Log-loss test: nový {m_new['logloss_1x2']:.4f} vs produkčný {m_old['logloss_1x2']:.4f}"
                       + (f", trh (Pinnacle) {market_ll:.4f}" if market_ll else ""))
        reasons.append(f"Párový bootstrap p = {pval:.3f} (prah 0,10)")
        reasons.append(f"ECE (kalibrácia) nový {m_new['ece_1x2']:.4f} vs produkčný {m_old['ece_1x2']:.4f}")
        if promote:
            activate_version(db, version.id)
            reasons.insert(0, "NASADENÝ: model preukázateľne zlepšil predikcie na nevidených dátach.")
        else:
            reasons.insert(0, "NENASADENÝ: zlepšenie nie je preukázateľné, produkčný model ostáva.")

        run.model_version_id = version.id
        run.compared_to_version_id = champion.id
        run.train_until = test_from.to_pydatetime()
        run.test_from, run.test_until = test_from.to_pydatetime(), t1.to_pydatetime()
        run.n_train, run.n_test = int(len(trva_ch)), int(len(common))
        run.metrics = _clean(m_new) | {"market_logloss_1x2": market_ll, "p_value": pval}
        run.baseline_metrics = _clean(m_old)
        run.promoted = promote
        run.decision = "\n".join(reasons)
        run.status = "finished"
        run.finished_at = datetime.now(timezone.utc)
        db.commit()
        return run
    except Exception as e:  # noqa: BLE001
        db.rollback()
        run.status, run.decision = "failed", f"Chyba tréningu: {e}"
        run.finished_at = datetime.now(timezone.utc)
        db.add(run)
        db.commit()
        raise


def _market_logloss(odds: pd.DataFrame, hg: np.ndarray, ag: np.ndarray) -> float | None:
    from app.engine.value import remove_margin

    cols = ["pre_H", "pre_D", "pre_A"]
    if odds is None or not set(cols).issubset(odds.columns):
        return None
    y = np.where(hg > ag, 0, np.where(hg == ag, 1, 2))
    lls = []
    for i, row in enumerate(odds[cols].itertuples(index=False)):
        if any(pd.isna(v) for v in row):
            continue
        p = remove_margin(list(row))
        lls.append(-np.log(max(p[y[i]], 1e-12)))
    return float(np.mean(lls)) if len(lls) > 50 else None
