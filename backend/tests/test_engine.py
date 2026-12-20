from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from app.engine.dixon_coles import DixonColesModel, score_matrix
from app.engine.markets import markets_from_matrix, selection_won
from app.engine.staking import max_drawdown, recommended_stake
from app.engine.value import closing_line_value, expected_value, remove_margin


def test_ev_example_from_spec():
    assert expected_value(0.60, 1.90) == pytest.approx(0.14)


def test_markets_are_consistent():
    mk = markets_from_matrix(score_matrix(1.6, 1.1, -0.06))
    assert sum(mk["1X2"].values()) == pytest.approx(1.0)
    for line, v in mk["OU"].items():
        assert v["OVER"] + v["UNDER"] == pytest.approx(1.0)
    assert mk["DC"]["1X"] == pytest.approx(mk["1X2"]["H"] + mk["1X2"]["D"])
    assert mk["BTTS"]["YES"] + mk["BTTS"]["NO"] == pytest.approx(1.0)
    assert mk["OU"]["1.5"]["OVER"] > mk["OU"]["2.5"]["OVER"] > mk["OU"]["3.5"]["OVER"]


def test_remove_margin_sums_to_one():
    p = remove_margin([1.90, 3.60, 4.20])
    assert sum(p) == pytest.approx(1.0)
    assert p[0] > p[1] > p[2]


def test_kelly_capped_and_no_bet_when_negative():
    st = recommended_stake(0.60, 1.90, 1000, fraction=1.0, max_stake_pct=0.02)
    assert st["stake"] == 20.0  # strop 2 % aj pri požiadavke na plný Kelly
    st = recommended_stake(0.60, 1.90, 1000, fraction=0.25, max_stake_pct=0.10)
    assert st["applied_fraction"] == pytest.approx(0.25 * (0.6 * 1.9 - 1) / 0.9)
    assert recommended_stake(0.40, 1.90, 1000)["stake"] == 0.0


def test_settlement_rules():
    assert selection_won("OU", "OVER", 2.5, 2, 1) == "win"
    assert selection_won("DNB", "H", None, 1, 1) == "push"
    assert selection_won("AH", "H", -0.5, 1, 1) == "loss"
    assert selection_won("DC", "X2", None, 0, 0) == "win"


def test_clv_and_drawdown():
    assert closing_line_value(2.10, 2.00) == pytest.approx(0.05)
    assert max_drawdown([100, 120, 90, 130])["max_drawdown"] == 30


def test_dixon_coles_recovers_known_strengths():
    rng = np.random.default_rng(0)
    n = 10
    att, de = rng.normal(0, 0.35, n), rng.normal(0, 0.35, n)
    att -= att.mean(); de -= de.mean()
    home, away, hg, ag, dates = [], [], [], [], []
    ref = datetime(2025, 6, 1, tzinfo=timezone.utc)
    for r in range(8):
        for i in range(n):
            for j in range(n):
                if i == j:
                    continue
                home.append(str(i)); away.append(str(j))
                hg.append(rng.poisson(np.exp(0.1 + 0.3 + att[i] - de[j]))); ag.append(rng.poisson(np.exp(0.1 + att[j] - de[i])))
                dates.append(ref - timedelta(days=int(rng.integers(1, 300))))
    m = DixonColesModel(xi=0.0).fit(home, away, np.array(hg), np.array(ag), dates, ref, l2=0.01)
    order = [m.teams.index(str(i)) for i in range(n)]
    assert np.corrcoef(m.attack[order], att)[0, 1] > 0.9
    assert m.home_adv == pytest.approx(0.3, abs=0.08)
