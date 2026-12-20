"""Statistics of a blind pairwise comparison (C1, ciclo 10; contract G9, "Comparação cega par a par").

Each vote says which of two outputs is better (`a`, `b`) or that they tie. The summary counts the votes:

- `win_rate_a` is `wins_a / (wins_a + wins_b)`: ties are left out of the rate, of its interval and of the
  test, as in the sign test. With no decisive vote the rate, the interval and the p-value are `None`
  (never a made-up 0.5).
- `ci95` is the Wilson score interval at 95% (z = 1.959963984540054) for that rate.
- `p_value` is the exact two-sided sign test against "A and B are equally good" (binomial, p = 0.5):
  `min(1, 2 * P(X <= min(wins_a, wins_b)))`.

Votes on the same item by several evaluators count one by one (each is a judgement), so with more than one
vote per item the votes are not independent and the p-value is optimistic; the response says how many votes
and items it rests on.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

Z_95 = 1.959963984540054


def wilson_interval(successes: int, trials: int, z: float = Z_95) -> tuple[float, float] | None:
    """Wilson score interval for `successes / trials`; `None` when there is no trial."""
    if trials < 0 or successes < 0 or successes > trials:
        raise ValueError("need 0 <= successes <= trials")
    if trials == 0:
        return None
    p = successes / trials
    z2 = z * z
    denom = 1.0 + z2 / trials
    center = (p + z2 / (2 * trials)) / denom
    half = (z / denom) * math.sqrt(p * (1.0 - p) / trials + z2 / (4 * trials * trials))
    return max(0.0, center - half), min(1.0, center + half)


def sign_test_p_value(wins_a: int, wins_b: int) -> float | None:
    """Exact two-sided sign test (ties already left out); `None` with no decisive vote."""
    if wins_a < 0 or wins_b < 0:
        raise ValueError("wins must be non-negative")
    n = wins_a + wins_b
    if n == 0:
        return None
    k = min(wins_a, wins_b)
    tail = sum(math.comb(n, i) for i in range(k + 1))
    # Exact integer arithmetic up to the last division keeps large n accurate.
    return min(1.0, 2 * tail / (2**n))


@dataclass(frozen=True)
class PairwiseSummary:
    wins_a: int
    wins_b: int
    ties: int
    win_rate_a: float | None
    ci95: tuple[float, float] | None
    p_value: float | None

    def as_dict(self) -> dict[str, object]:
        return {
            "wins_a": self.wins_a,
            "wins_b": self.wins_b,
            "ties": self.ties,
            "votes": self.wins_a + self.wins_b + self.ties,
            "decisive_votes": self.wins_a + self.wins_b,
            "win_rate_a": self.win_rate_a,
            "ci95": None if self.ci95 is None else {"low": self.ci95[0], "high": self.ci95[1]},
            "p_value": self.p_value,
        }


def summarize(winners: Iterable[str]) -> PairwiseSummary:
    """Summary of votes given as their winner side: `a`, `b` or `tie`."""
    wins_a = wins_b = ties = 0
    for winner in winners:
        if winner == "a":
            wins_a += 1
        elif winner == "b":
            wins_b += 1
        elif winner == "tie":
            ties += 1
        else:
            raise ValueError(f"unknown winner {winner!r}")
    decisive = wins_a + wins_b
    return PairwiseSummary(
        wins_a=wins_a,
        wins_b=wins_b,
        ties=ties,
        win_rate_a=(wins_a / decisive) if decisive else None,
        ci95=wilson_interval(wins_a, decisive),
        p_value=sign_test_p_value(wins_a, wins_b),
    )
