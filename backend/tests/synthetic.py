"""Syntetická liga IBA pre testy: tímy so známou silou, Poissonove góly, kurzy s maržou.
Nikdy sa nepoužíva v aplikácii – slúži na overenie, že pipeline funguje a model sa naučí známe parametre."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np

from app.engine.dixon_coles import score_matrix
from app.engine.markets import markets_from_matrix
from app.providers.base import MatchRecord, OddsRecord, TeamStatsRecord


def make_league(code="EPL", n_teams=12, seasons=4, seed=1, start_year=2021, home_adv=0.3, base=0.15, upcoming_from=None):
    rng = np.random.default_rng(seed)
    teams = [f"Team {chr(65 + i)}" for i in range(n_teams)]
    att = rng.normal(0, 0.3, n_teams)
    de = rng.normal(0, 0.3, n_teams)
    att -= att.mean(); de -= de.mean()
    recs = []
    for s in range(seasons):
        y = start_year + s
        d0 = datetime(y, 8, 10, 15, tzinfo=timezone.utc)
        fixtures = [(i, j) for i in range(n_teams) for j in range(n_teams) if i != j]
        rng.shuffle(fixtures)
        for k, (i, j) in enumerate(fixtures):
            ko = d0 + timedelta(days=int(k / (n_teams / 2)) * 3.5)
            lh = np.exp(base + home_adv + att[i] - de[j]); la = np.exp(base + att[j] - de[i])
            hg, ag = rng.poisson(lh), rng.poisson(la)
            mk = markets_from_matrix(score_matrix(lh, la, -0.05))
            noise = rng.normal(0, 0.03, 3)
            p = np.clip(np.array([mk["1X2"]["H"], mk["1X2"]["D"], mk["1X2"]["A"]]) + noise, 0.05, None); p /= p.sum()
            pre = 1 / (p * 1.05)
            close = 1 / (np.array([mk["1X2"]["H"], mk["1X2"]["D"], mk["1X2"]["A"]]) * 1.03)
            po = mk["OU"]["2.5"]["OVER"]
            odds = [OddsRecord("Pinnacle", "1X2", sel, float(pr), is_opening=True) for sel, pr in zip("HDA", pre)]
            odds += [OddsRecord("Pinnacle", "1X2", sel, float(pr), is_closing=True) for sel, pr in zip("HDA", close)]
            odds += [OddsRecord("Pinnacle", "OU", "OVER", 1 / (po * 1.04), 2.5, is_opening=True),
                     OddsRecord("Pinnacle", "OU", "UNDER", 1 / ((1 - po) * 1.04), 2.5, is_opening=True)]
            finished = upcoming_from is None or ko < upcoming_from
            recs.append(MatchRecord(
                competition_code=code, season=f"{y}/{y + 1}", kickoff_utc=ko, home_team=teams[i], away_team=teams[j],
                status="finished" if finished else "scheduled", home_goals=int(hg) if finished else None,
                away_goals=int(ag) if finished else None, provider="synthetic-test",
                home_stats=TeamStatsRecord(shots=int(rng.poisson(lh * 8)), shots_on_target=int(rng.poisson(lh * 3))) if finished else None,
                away_stats=TeamStatsRecord(shots=int(rng.poisson(la * 8)), shots_on_target=int(rng.poisson(la * 3))) if finished else None,
                odds=odds if finished else [OddsRecord("Pinnacle", "1X2", s_, float(pr), captured_at=ko - timedelta(hours=3))
                                            for s_, pr in zip("HDA", pre)] + [
                    OddsRecord("Bet365", "1X2", s_, float(pr * 1.06), captured_at=ko - timedelta(hours=3)) for s_, pr in zip("HDA", pre)],
            ))
    return recs, {"teams": teams, "att": att, "def": de, "home_adv": home_adv}
