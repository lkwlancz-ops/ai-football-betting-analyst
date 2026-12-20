"""Elo rating s výhodou domáceho prostredia a násobkom podľa gólového rozdielu (World Football Elo štýl)."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

BASE = 1500.0


@dataclass
class EloSystem:
    k: float = 20.0
    home_adv: float = 65.0
    new_team_rating: float = 1450.0  # nováčik (postup) začína pod priemerom
    ratings: dict[str, float] = field(default_factory=dict)
    games: dict[str, int] = field(default_factory=dict)

    def rating(self, team: str) -> float:
        return self.ratings.get(team, self.new_team_rating)

    def expected_home(self, home: str, away: str) -> float:
        diff = self.rating(home) + self.home_adv - self.rating(away)
        return 1.0 / (1.0 + 10 ** (-diff / 400.0))

    def update(self, home: str, away: str, hg: int, ag: int) -> None:
        exp = self.expected_home(home, away)
        score = 1.0 if hg > ag else 0.5 if hg == ag else 0.0
        gd = abs(hg - ag)
        mult = 1.0 if gd <= 1 else 1.5 if gd == 2 else (11 + gd) / 8.0
        delta = self.k * mult * (score - exp)
        self.ratings[home] = self.rating(home) + delta
        self.ratings[away] = self.rating(away) - delta
        self.games[home] = self.games.get(home, 0) + 1
        self.games[away] = self.games.get(away, 0) + 1

    def regress_to_mean(self, factor: float = 0.2) -> None:
        """Medzi sezónami: čiastočný návrat k priemeru (zmeny kádrov)."""
        for t, r in self.ratings.items():
            self.ratings[t] = r + factor * (BASE - r)


def elo_1x2(elo_home_prob: float, draw_base: float = 0.27) -> tuple[float, float, float]:
    """Hrubý prevod Elo očakávania na 1X2 (iba ako feature/kontrola, nie hlavný model)."""
    draw = draw_base * (1 - abs(elo_home_prob - 0.5) * 1.2)
    home = max(elo_home_prob - draw / 2, 0.01)
    away = max(1 - elo_home_prob - draw / 2, 0.01)
    s = home + draw + away
    return home / s, draw / s, away / s


def logistic(x: float) -> float:
    return 1 / (1 + math.exp(-x))
