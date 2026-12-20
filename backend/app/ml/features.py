"""Point-in-time feature engineering.

Každý feature zápasu sa počíta IBA zo zápasov, ktoré sa skončili pred jeho výkopom.
Zápasy sa spracúvajú chronologicky: najprv sa vypočítajú features, až potom sa do histórie
pridá výsledok. Tým je vylúčený data leakage.
"""
from __future__ import annotations

from collections import defaultdict, deque
from datetime import datetime

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engine.elo import EloSystem
from app.models import Competition, Match, MatchStatistics

FEATURES = [
    "elo_home", "elo_away", "elo_diff", "elo_exp_home",
    "ppg5_home", "ppg5_away", "ppg10_home", "ppg10_away", "ppg15_home", "ppg15_away",
    "gf10_home", "ga10_home", "gf10_away", "ga10_away",
    "gf5_home", "ga5_home", "gf5_away", "ga5_away",
    "sot_for10_home", "sot_against10_home", "sot_for10_away", "sot_against10_away",
    "xg_for10_home", "xg_against10_home", "xg_for10_away", "xg_against10_away",
    "home_form_home5_ppg", "away_form_away5_ppg",
    "home_gf_at_home10", "away_gf_away10",
    "vs_similar_ppg_home", "vs_similar_ppg_away",
    "rest_days_home", "rest_days_away", "games14_home", "games14_away",
    "n_hist_home", "n_hist_away", "league_avg_goals", "is_top_league",
]


def load_matches(db: Session, competition_ids: list[int] | None = None) -> pd.DataFrame:
    q = select(Match, Competition.code, Competition.is_top_league).join(Competition)
    if competition_ids:
        q = q.where(Match.competition_id.in_(competition_ids))
    rows = db.execute(q).all()
    stats = defaultdict(dict)
    ids = [m.id for m, *_ in rows]
    if ids:
        for s in db.scalars(select(MatchStatistics).where(MatchStatistics.match_id.in_(ids))):
            stats[s.match_id]["home" if s.is_home else "away"] = s
    data = []
    for m, code, top in rows:
        hs, as_ = stats[m.id].get("home"), stats[m.id].get("away")
        data.append({
            "match_id": m.id, "competition_id": m.competition_id, "competition": code, "is_top_league": int(bool(top)),
            "season": m.season, "kickoff": m.kickoff_utc, "home": m.home_team_id, "away": m.away_team_id,
            "status": m.status, "hg": m.home_goals, "ag": m.away_goals,
            "h_sot": getattr(hs, "shots_on_target", None), "a_sot": getattr(as_, "shots_on_target", None),
            "h_xg": getattr(hs, "xg", None), "a_xg": getattr(as_, "xg", None),
        })
    df = pd.DataFrame(data)
    if df.empty:
        return df
    df["kickoff"] = pd.to_datetime(df["kickoff"], utc=True)
    return df.sort_values(["kickoff", "match_id"]).reset_index(drop=True)


def _mean(values, default=np.nan):
    vals = [v for v in values if v is not None and not (isinstance(v, float) and np.isnan(v))]
    return float(np.mean(vals)) if vals else default


def build_features(df: pd.DataFrame) -> pd.DataFrame:
    """Vráti DataFrame features indexovaný match_id (pre odohrané aj budúce zápasy)."""
    if df.empty:
        return pd.DataFrame(columns=FEATURES)
    out = []
    for comp_id, g in df.groupby("competition_id", sort=False):
        elo = EloSystem()
        hist: dict[int, deque] = defaultdict(lambda: deque(maxlen=40))  # (dt, venue, gf, ga, pts, sot_f, sot_a, xg_f, xg_a, opp_elo)
        last_season = None
        league_goals: deque = deque(maxlen=380)
        for row in g.itertuples(index=False):
            if last_season is not None and row.season != last_season:
                elo.regress_to_mean(0.2)
            last_season = row.season
            h, a, ko = row.home, row.away, row.kickoff
            hh, ha = list(hist[h]), list(hist[a])
            eh, ea = elo.rating(h), elo.rating(a)
            f = {"match_id": row.match_id, "elo_home": eh, "elo_away": ea, "elo_diff": eh - ea,
                 "elo_exp_home": elo.expected_home(h, a), "is_top_league": row.is_top_league,
                 "league_avg_goals": _mean(league_goals, 2.6), "n_hist_home": len(hh), "n_hist_away": len(ha)}
            for side, H in (("home", hh), ("away", ha)):
                for n in (5, 10, 15):
                    f[f"ppg{n}_{side}"] = _mean([x[4] for x in H[-n:]], 1.35)
                for n in (5, 10):
                    f[f"gf{n}_{side}"] = _mean([x[2] for x in H[-n:]], 1.3)
                    f[f"ga{n}_{side}"] = _mean([x[3] for x in H[-n:]], 1.3)
                f[f"sot_for10_{side}"] = _mean([x[5] for x in H[-10:]])
                f[f"sot_against10_{side}"] = _mean([x[6] for x in H[-10:]])
                f[f"xg_for10_{side}"] = _mean([x[7] for x in H[-10:]])
                f[f"xg_against10_{side}"] = _mean([x[8] for x in H[-10:]])
                f[f"rest_days_{side}"] = min((ko - H[-1][0]).total_seconds() / 86400, 30) if H else 14.0
                f[f"games14_{side}"] = sum(1 for x in H if 0 < (ko - x[0]).total_seconds() / 86400 <= 14)
                opp = ea if side == "home" else eh
                sim = [x[4] for x in H[-20:] if abs(x[9] - opp) <= 75]
                f[f"vs_similar_ppg_{side}"] = _mean(sim, 1.35)
            f["home_form_home5_ppg"] = _mean([x[4] for x in hh if x[1] == "H"][-5:], 1.5)
            f["away_form_away5_ppg"] = _mean([x[4] for x in ha if x[1] == "A"][-5:], 1.1)
            f["home_gf_at_home10"] = _mean([x[2] for x in hh if x[1] == "H"][-10:], 1.5)
            f["away_gf_away10"] = _mean([x[2] for x in ha if x[1] == "A"][-10:], 1.1)
            out.append(f)

            if row.status == "finished" and row.hg is not None and not pd.isna(row.hg):
                hg, ag = int(row.hg), int(row.ag)
                ph = 3 if hg > ag else 1 if hg == ag else 0
                pa = 3 if ag > hg else 1 if hg == ag else 0
                hist[h].append((ko, "H", hg, ag, ph, row.h_sot, row.a_sot, row.h_xg, row.a_xg, ea))
                hist[a].append((ko, "A", ag, hg, pa, row.a_sot, row.h_sot, row.a_xg, row.h_xg, eh))
                elo.update(h, a, hg, ag)
                league_goals.append(hg + ag)
    feats = pd.DataFrame(out).set_index("match_id")
    return feats[FEATURES]


def current_elo(df: pd.DataFrame) -> dict[int, float]:
    """Aktuálny Elo rating tímov (po všetkých odohraných zápasoch)."""
    ratings: dict[int, float] = {}
    for _, g in df.groupby("competition_id", sort=False):
        elo = EloSystem()
        last = None
        for row in g.itertuples(index=False):
            if last is not None and row.season != last:
                elo.regress_to_mean(0.2)
            last = row.season
            if row.status == "finished" and row.hg is not None and not pd.isna(row.hg):
                elo.update(row.home, row.away, int(row.hg), int(row.ag))
        ratings.update(elo.ratings)
    return ratings


def fit_dc_for(df: pd.DataFrame, competition_id: int, before: datetime, years: float = 3.0, xi: float = 0.0019, l2: float = 0.5):
    """Dixon-Coles fit pre súťaž iba na zápasoch skončených pred dátumom `before`."""
    from app.engine.dixon_coles import DixonColesModel

    g = df[(df.competition_id == competition_id) & (df.status == "finished") & df.hg.notna()]
    g = g[(g.kickoff < before) & (g.kickoff >= before - pd.Timedelta(days=int(365 * years)))]
    if len(g) < 30:
        return None
    m = DixonColesModel(xi=xi)
    return m.fit(
        g.home.tolist(), g.away.tolist(), g.hg.astype(int).values, g.ag.astype(int).values,
        [d.to_pydatetime() for d in g.kickoff], before if isinstance(before, datetime) else before.to_pydatetime(), l2=l2,
    )
