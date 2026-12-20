"""Tvorba predikcií pre nadchádzajúce zápasy.

Pre každý zápas:
1. point-in-time features + Dixon-Coles fit súťaže k aktuálnemu času,
2. lambdy z produkčného modelu (DC alebo DC+LightGBM),
3. úprava podľa absencií (Player Availability Model),
4. matica skóre → všetky trhy,
5. porovnanie s kurzami → EV, value, edge; výber hodnotného tipu alebo NO BET,
6. Confidence Score, rizikovosť, dôvody,
7. uloženie novej revízie (append-only); finálna predikcia sa zamkne pred výkopom.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.engine.confidence import compute_confidence, risk_level
from app.engine.dixon_coles import score_matrix
from app.engine.markets import markets_from_matrix, top_scores
from app.engine.staking import recommended_stake
from app.engine.value import evaluate_selection, remove_margin
from app.ml.features import FEATURES, build_features, load_matches
from app.ml.model import current_dc_lambdas, predict_lambdas
from app.ml.train import ensure_baseline, load_config
from app.models import (
    AgentMemory,
    BankrollAccount,
    Bet,
    BankrollLedger,
    CalibrationBin,
    Competition,
    Injury,
    Lineup,
    Match,
    MatchStatistics,
    NewsEvent,
    OddsSnapshot,
    Prediction,
    PredictionMarket,
)
from app.services.availability import availability_adjustment
from app.services.settings_store import get_effective_settings

PSEUDO_BOOKS = {"Average", "Max"}
FINAL_WINDOW_MIN = 75


def _latest_odds(db: Session, match: Match, now: datetime) -> tuple[dict, datetime | None]:
    """Najnovší kurz každého bookmakera pre každý výber (bez záverečných flagov z budúcnosti)."""
    rows = db.scalars(
        select(OddsSnapshot).where(OddsSnapshot.match_id == match.id, OddsSnapshot.captured_at <= now,
                                   OddsSnapshot.is_closing.is_(False))
        .order_by(OddsSnapshot.captured_at)
    ).all()
    latest: dict[tuple, OddsSnapshot] = {}
    newest = None
    for o in rows:
        latest[(o.bookmaker, o.market, o.selection, o.line)] = o
        newest = o.captured_at if newest is None or o.captured_at > newest else newest
    book: dict = defaultdict(dict)
    for (bm, mk, sel, line), o in latest.items():
        book[(mk, line)].setdefault(sel, {})[bm] = o.price
    return book, newest


def _market_probabilities(prices_by_sel: dict[str, dict[str, float]], selections: list[str]) -> dict[str, float] | None:
    """Trhová pravdepodobnosť bez marže: Pinnacle, inak priemer trhu, inak prvý úplný bookmaker."""
    for bm in ("Pinnacle", "Average"):
        if all(bm in prices_by_sel.get(s, {}) for s in selections):
            return dict(zip(selections, remove_margin([prices_by_sel[s][bm] for s in selections])))
    books = set.intersection(*[set(prices_by_sel.get(s, {})) for s in selections]) if selections else set()
    books -= PSEUDO_BOOKS
    if books:
        avg = [np.mean([prices_by_sel[s][b] for b in books]) for s in selections]
        return dict(zip(selections, remove_margin(avg)))
    return None


def _best_price(prices: dict[str, float]) -> tuple[float | None, str | None]:
    real = {b: p for b, p in prices.items() if b not in PSEUDO_BOOKS}
    if not real:
        return None, None
    b = max(real, key=real.get)
    return real[b], b


def _league_ece(db: Session, version_id: int | None) -> float | None:
    if version_id is None:
        return None
    bins = db.scalars(select(CalibrationBin).where(CalibrationBin.model_version_id == version_id,
                                                   CalibrationBin.market == "1X2")).all()
    total = sum(b.count for b in bins)
    if not total:
        return None
    return sum(b.count * abs(b.predicted_avg - b.observed_freq) for b in bins) / total


def _memory_blocked(db: Session, comp_code: str, market: str) -> str | None:
    mem = db.scalar(select(AgentMemory).where(AgentMemory.scope == "league_market", AgentMemory.key == f"{comp_code}:{market}"))
    if mem and mem.value.get("status") == "watch_only":
        return f"pamäť agenta: {comp_code}/{market} má dlhodobo negatívne CLV ({mem.value.get('avg_clv', 0):+.1%})"
    return None


def predict_upcoming(db: Session, hours_ahead: int = 168, only_final: bool = False, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    s = get_effective_settings(db)
    version = ensure_baseline(db)
    cfg = load_config(version)

    upcoming = db.scalars(
        select(Match).where(Match.status == "scheduled", Match.kickoff_utc > now,
                            Match.kickoff_utc <= now + timedelta(hours=hours_ahead))
    ).all()
    if only_final:
        upcoming = [m for m in upcoming if m.kickoff_utc - now <= timedelta(minutes=FINAL_WINDOW_MIN)]
    if not upcoming:
        return {"predicted": 0, "skipped": 0, "recommended": 0}

    comp_ids = sorted({m.competition_id for m in upcoming})
    df = load_matches(db, comp_ids)
    feats = build_features(df)
    dc = current_dc_lambdas(df, cfg, [m.id for m in upcoming], now)
    ece = _league_ece(db, version.id)
    comps = {c.id: c for c in db.scalars(select(Competition))}

    results, skipped = [], 0
    for m in upcoming:
        if db.scalar(select(Prediction.id).where(Prediction.match_id == m.id, Prediction.is_final.is_(True))):
            skipped += 1
            continue  # finálna predikcia je zamknutá
        if m.id not in dc.index or m.id not in feats.index:
            skipped += 1
            continue
        results.append(_predict_match(db, m, comps[m.competition_id], feats.loc[m.id], dc.loc[m.id], cfg, version, s, ece, now))

    # Denný limit odporúčaní: ponechá iba najlepšie podľa EV v každý deň (ostatné → NO BET z dôvodu limitu)
    recommended = _apply_daily_cap(results, s["max_tips_per_day"])
    for pred, markets in results:
        db.add(pred)
        db.flush()
        for pm in markets:
            pm.prediction_id = pred.id
            db.add(pm)
    db.commit()
    _auto_paper_bets(db, [r for r in results if r[0].is_final], s)
    return {"predicted": len(results), "skipped": skipped, "recommended": recommended, "model": f"{version.name} {version.version}"}


def _apply_daily_cap(results: list, cap: int) -> int:
    by_day: dict = defaultdict(list)
    for pred, markets in results:
        rec = [pm for pm in markets if pm.recommended]
        if rec:
            by_day[pred.match.kickoff_utc.date()].append((rec[0].ev, pred, rec[0]))
    total = 0
    for day, items in by_day.items():
        items.sort(key=lambda x: -x[0])
        for i, (_, pred, pm) in enumerate(items):
            if i >= cap:
                pm.recommended = False
                pm.rejection_reason = f"denný limit {cap} tipov"
                pred.recommendation = {**pred.recommendation, "verdict": "NO BET",
                                       "no_bet_reason": f"Prekročený denný limit {cap} tipov – ponechané iba tipy s vyšším EV."}
            else:
                total += 1
    return total


def _predict_match(db, m: Match, comp: Competition, f: pd.Series, d: pd.Series, cfg, version, s: dict, ece, now):
    X = pd.DataFrame([{**{k: float(f[k]) for k in FEATURES}, "dc_lh": d["dc_lh"], "dc_la": d["dc_la"], "dc_rho": d["dc_rho"]}])
    lh_arr, la_arr = predict_lambdas(cfg, X)
    base_lh, base_la = float(lh_arr[0]), float(la_arr[0])

    # Player Availability Model
    adj = availability_adjustment(db, m)
    lh = base_lh * adj["home_attack_mult"] * adj["away_defence_mult"]
    la = base_la * adj["away_attack_mult"] * adj["home_defence_mult"]
    # Spätná väzba z vyhodnotení: štatisticky významná systematická chyba gólov v lige
    bias = db.scalar(select(AgentMemory).where(AgentMemory.scope == "league_goal_bias", AgentMemory.key == comp.code))
    bias_factor = float(bias.value.get("factor", 1.0)) if bias and bias.value.get("significant") else 1.0
    lh, la = lh * bias_factor, la * bias_factor
    matrix = score_matrix(lh, la, float(d["dc_rho"]))
    mk = markets_from_matrix(matrix)

    # Elo ako nezávislý model pre zhodu modelov
    from app.engine.elo import elo_1x2
    elo_h, elo_d, elo_a = elo_1x2(float(f["elo_exp_home"]))
    dc_only = markets_from_matrix(score_matrix(float(d["dc_lh"]), float(d["dc_la"]), float(d["dc_rho"])))["1X2"]
    disagreement = max(abs(mk["1X2"]["H"] - elo_h), abs(mk["1X2"]["A"] - elo_a), abs(mk["1X2"]["H"] - dc_only["H"]))

    odds_book, odds_time = _latest_odds(db, m, now)
    injuries_time = db.scalar(select(func.max(Injury.fetched_at)).where(Injury.match_id == m.id))
    has_lineups = bool(db.scalar(select(Lineup.id).where(Lineup.match_id == m.id).limit(1)))
    has_stats = not np.isnan(f["sot_for10_home"]) and not np.isnan(f["sot_for10_away"])
    has_xg = not np.isnan(f["xg_for10_home"]) and not np.isnan(f["xg_for10_away"])
    min_n = int(min(d.get("dc_n_home", 0), d.get("dc_n_away", 0)))
    conf = compute_confidence(
        has_history_home=f["n_hist_home"] >= 10, has_history_away=f["n_hist_away"] >= 10,
        has_shot_stats=has_stats, has_xg=has_xg, has_odds=bool(odds_book),
        has_lineups=has_lineups, has_injury_data=injuries_time is not None,
        odds_age_hours=(now - odds_time).total_seconds() / 3600 if odds_time else None,
        injuries_age_hours=(now - injuries_time).total_seconds() / 3600 if injuries_time else None,
        model_disagreement=disagreement, league_ece=ece, min_team_matches=min_n,
    )

    # ---------------- value
    min_ev = s["min_ev_top"] if comp.is_top_league else s["min_ev_other"]
    candidates = [("1X2", None, ["H", "D", "A"], mk["1X2"]), ("BTTS", None, ["YES", "NO"], mk["BTTS"]),
                  ("DC", None, ["1X", "12", "X2"], mk["DC"])]
    for line in ("1.5", "2.5", "3.5"):
        candidates.append(("OU", float(line), ["OVER", "UNDER"], mk["OU"][line]))
    markets: list[PredictionMarket] = []
    for market, line, sels, probs in candidates:
        prices = odds_book.get((market, line), {})
        mprob = _market_probabilities(prices, sels) if market != "DC" else None
        for sel in sels:
            price, bm = _best_price(prices.get(sel, {}))
            ev = evaluate_selection(probs[sel], price, mprob.get(sel) if mprob else None)
            reason = _rejection(ev, conf["score"], s, min_ev, comp.code, market, db)
            markets.append(PredictionMarket(market=market, selection=sel, line=line, probability=ev["probability"],
                                            fair_odds=ev["fair_odds"], best_price=price, bookmaker=bm,
                                            implied_probability=ev["implied_probability"], market_probability=ev["market_probability"],
                                            ev=ev["ev"], value_pct=ev["value_pct"], edge=ev["edge"],
                                            recommended=reason is None, rejection_reason=reason))
    # max 1 odporúčanie na zápas – najvyššie EV
    rec = sorted([pm for pm in markets if pm.recommended], key=lambda pm: -pm.ev)
    for pm in rec[1:]:
        pm.recommended = False
        pm.rejection_reason = "iný trh v zápase má vyššie EV"
    main = rec[0] if rec else None
    for pm in markets:
        if pm.recommended:
            st = recommended_stake(pm.probability, pm.best_price, 1.0, s["kelly_fraction"], s["max_stake_pct"])
            pm.stake_fraction = st["applied_fraction"]
    alt = sorted([pm for pm in markets if pm is not main and pm.ev is not None and pm.ev > 0
                  and pm.market != (main.market if main else None)], key=lambda pm: -pm.ev)
    alt_pick = alt[0] if alt else None

    stage = "final" if m.kickoff_utc - now <= timedelta(minutes=FINAL_WINDOW_MIN) else "preliminary"
    prev = db.scalar(select(func.count(Prediction.id)).where(Prediction.match_id == m.id)) or 0
    if prev and stage == "preliminary":
        stage = "update"

    absences = adj["absences"]
    reasoning = _reasoning(m, f, mk, lh, la, adj, main, conf, cfg.algorithm)
    gaps = []
    if not has_xg:
        gaps.append("Chýbajú xG dáta – model pracuje s gólmi a strelami.")
    if not has_stats:
        gaps.append("Chýbajú štatistiky striel.")
    if not odds_book:
        gaps.append("Nie sú dostupné kurzy – nedá sa vypočítať EV.")
    if injuries_time is None:
        gaps.append("Nie sú dostupné údaje o zraneniach a trestoch (vyžaduje API_FOOTBALL_KEY).")
    if not has_lineups:
        gaps.append("Zostavy ešte nie sú potvrdené.")
    if min_n < 15:
        gaps.append("Malá vzorka zápasov aspoň jedného tímu (napr. nováčik).")

    verdict = "BET" if main else "NO BET"
    recommendation = {
        "verdict": verdict,
        "main": _pick_dict(main),
        "alternative": _pick_dict(alt_pick),
        "confidence": conf["score"],
        "confidence_band": conf["band"],
        "risk": risk_level(conf["score"], main.probability if main else None, main.best_price if main else None),
        "no_bet_reason": None if main else _no_bet_reason(markets, conf["score"], s, bool(odds_book)),
        "low_confidence": conf["score"] < 60,
    }
    pred = Prediction(
        match_id=m.id, model_version_id=version.id, revision=prev + 1, created_at=now, is_final=stage == "final",
        stage=stage, lambda_home=lh, lambda_away=la, probabilities=mk, top_scores=top_scores(matrix),
        confidence_score=conf["score"], confidence_breakdown=conf["breakdown"], risk_level=recommendation["risk"],
        features_snapshot={**{k: (None if pd.isna(f[k]) else float(f[k])) for k in FEATURES},
                           "dc_lh": float(d["dc_lh"]), "dc_la": float(d["dc_la"]), "model_lh": base_lh, "model_la": base_la,
                           "league_bias_factor": bias_factor,
                           "elo_1x2": {"H": elo_h, "D": elo_d, "A": elo_a}},
        absences=absences, sources=_sources(db, m), data_gaps=gaps, reasoning=reasoning, recommendation=recommendation,
    )
    pred.match = m
    return pred, markets


def _rejection(ev: dict, confidence: int, s: dict, min_ev: float, comp_code: str, market: str, db) -> str | None:
    if ev["best_price"] is None:
        return "bez kurzu"
    if ev["ev"] < min_ev:
        return f"EV {ev['ev']:+.1%} pod prahom {min_ev:.0%}"
    if confidence < s["min_confidence"]:
        return f"Confidence {confidence} pod prahom {s['min_confidence']}"
    if not (s["min_odds"] <= ev["best_price"] <= s["max_odds"]):
        return f"kurz {ev['best_price']:.2f} mimo pásma {s['min_odds']}–{s['max_odds']}"
    if ev["edge"] is not None and ev["edge"] > s["max_edge_vs_market"]:
        return f"podozrivo veľký rozdiel voči trhu ({ev['edge']:+.1%}) – pravdepodobne chyba dát"
    blocked = _memory_blocked(db, comp_code, market)
    if blocked:
        return blocked
    return None


def _no_bet_reason(markets, conf, s, has_odds) -> str:
    if not has_odds:
        return "Nie sú dostupné kurzy, preto nie je možné nájsť hodnotu."
    if conf < s["min_confidence"]:
        return f"Nízka spoľahlivosť analýzy (Confidence {conf} < {s['min_confidence']})."
    best = max((pm for pm in markets if pm.ev is not None), key=lambda pm: pm.ev, default=None)
    if best is None:
        return "Žiadny trh s kurzom."
    return f"Žiadna príležitosť nespĺňa kritériá. Najvyššie EV: {best.market} {best.selection}" \
           f"{' ' + str(best.line) if best.line else ''} {best.ev:+.1%} ({best.rejection_reason})."


def _pick_dict(pm: PredictionMarket | None) -> dict | None:
    if pm is None:
        return None
    return {"market": pm.market, "selection": pm.selection, "line": pm.line, "probability": pm.probability,
            "fair_odds": pm.fair_odds, "price": pm.best_price, "bookmaker": pm.bookmaker, "ev": pm.ev,
            "value_pct": pm.value_pct, "edge": pm.edge, "stake_fraction": pm.stake_fraction}


def _reasoning(m, f, mk, lh, la, adj, main, conf, algorithm) -> list[str]:
    r = [
        f"Očakávané góly: {lh:.2f} – {la:.2f} (Dixon-Coles{' + LightGBM' if algorithm == 'dc_lgbm_ensemble' else ''}).",
        f"Elo: {f['elo_home']:.0f} vs {f['elo_away']:.0f} (rozdiel {f['elo_diff']:+.0f}, s domácou výhodou "
        f"očakávanie {f['elo_exp_home']:.0%}).",
        f"Forma (body/zápas, posledných 5): domáci {f['ppg5_home']:.2f}, hostia {f['ppg5_away']:.2f}; "
        f"doma/vonku: {f['home_form_home5_ppg']:.2f} / {f['away_form_away5_ppg']:.2f}.",
        f"Góly posledných 10: domáci {f['gf10_home']:.1f}:{f['ga10_home']:.1f}, hostia {f['gf10_away']:.1f}:{f['ga10_away']:.1f}.",
        f"Odpočinok: {f['rest_days_home']:.0f} vs {f['rest_days_away']:.0f} dní; zápasy za 14 dní {f['games14_home']:.0f} vs {f['games14_away']:.0f}.",
    ]
    if adj["absences"]:
        r.append(f"Absencie znižujú útok domácich na {adj['home_attack_mult']:.0%} a hostí na {adj['away_attack_mult']:.0%} pôvodnej sily.")
    if main:
        r.append(f"Hodnota: {main.market} {main.selection}{' ' + str(main.line) if main.line else ''} – model {main.probability:.1%} "
                 f"vs kurz {main.best_price:.2f} (fair {main.fair_odds:.2f}), EV {main.ev:+.1%}.")
    r.append(f"Confidence Score {conf['score']} ({conf['band']}) – hodnotí kvalitu dát, nie pravdepodobnosť výhry.")
    return r


def _sources(db: Session, m: Match) -> list[dict]:
    out = [{"type": "match", "source": m.source, "fetched_at": m.fetched_at.isoformat() if m.fetched_at else None,
            "reliability": m.reliability}]
    srcs = db.execute(select(OddsSnapshot.source, func.max(OddsSnapshot.fetched_at)).where(OddsSnapshot.match_id == m.id)
                      .group_by(OddsSnapshot.source)).all()
    out += [{"type": "odds", "source": s, "fetched_at": t.isoformat() if t else None, "reliability": 0.9} for s, t in srcs]
    inj = db.execute(select(Injury.source, func.max(Injury.fetched_at)).where(Injury.match_id == m.id).group_by(Injury.source)).all()
    out += [{"type": "injuries", "source": s, "fetched_at": t.isoformat() if t else None, "reliability": 0.85} for s, t in inj]
    ev = db.scalars(select(NewsEvent).where(NewsEvent.team_id.in_([m.home_team_id, m.away_team_id]),
                                            NewsEvent.fetched_at >= m.kickoff_utc - timedelta(days=7))).all()
    out += [{"type": "news", "source": e.source, "fetched_at": e.fetched_at.isoformat(), "reliability": e.reliability,
             "description": e.description, "confirmed": e.confirmed} for e in ev]
    return out


def _auto_paper_bets(db: Session, final_results: list, s: dict) -> None:
    """Finálne odporúčania sa automaticky zapíšu ako paper stávky (ak je to zapnuté)."""
    accounts = db.scalars(select(BankrollAccount).where(BankrollAccount.mode == "paper", BankrollAccount.auto_paper_bets.is_(True))).all()
    from app.services.bankroll import account_balance, remaining_daily_exposure

    for acc in accounts:
        for pred, markets in final_results:
            for pm in markets:
                if not pm.recommended or pm.best_price is None:
                    continue
                if db.scalar(select(Bet.id).where(Bet.account_id == acc.id, Bet.match_id == pred.match_id)):
                    continue
                bal = account_balance(db, acc)
                st = recommended_stake(pm.probability, pm.best_price, bal, acc.kelly_fraction, acc.max_stake_pct,
                                       remaining_daily_exposure(db, acc, s["max_daily_exposure_pct"]))
                if st["stake"] <= 0:
                    continue
                desc = f"{pred.match.home_team.name} – {pred.match.away_team.name}: {pm.market} {pm.selection}" + (f" {pm.line}" if pm.line else "")
                bet = Bet(account_id=acc.id, prediction_market_id=pm.id, match_id=pred.match_id, description=desc,
                          market=pm.market, selection=pm.selection, line=pm.line, bookmaker=pm.bookmaker,
                          price=pm.best_price, stake=st["stake"])
                db.add(bet)
                db.flush()
                db.add(BankrollLedger(account_id=acc.id, change=-st["stake"], balance_after=bal - st["stake"],
                                      reason=f"Vklad: {desc}", bet_id=bet.id))
    db.commit()
