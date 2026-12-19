"""C1 (ciclo 10): statistics of a blind pairwise comparison against known values.

Wilson intervals checked against the closed form and published values (e.g. 8/10 -> [0.4902, 0.9433]); the sign
test against hand-computed binomial tails.
"""

from __future__ import annotations

import math

import pytest

from matrix_server.evals.pairwise import sign_test_p_value, summarize, wilson_interval


@pytest.mark.parametrize(
    ("k", "n", "low", "high"),
    [
        (8, 10, 0.49016, 0.94331),
        (5, 10, 0.23659, 0.76341),
        (0, 10, 0.0, 0.27753),
        (10, 10, 0.72247, 1.0),
        (1, 1, 0.20654, 1.0),
    ],
)
def test_wilson_known_values(k, n, low, high):
    lo, hi = wilson_interval(k, n)
    assert lo == pytest.approx(low, abs=1e-4)
    assert hi == pytest.approx(high, abs=1e-4)


def test_wilson_edges():
    assert wilson_interval(0, 0) is None
    with pytest.raises(ValueError):
        wilson_interval(3, 2)
    lo, hi = wilson_interval(500, 1000)
    assert lo + hi == pytest.approx(1.0)  # symmetric around 0.5


@pytest.mark.parametrize(
    ("a", "b", "p"),
    [
        (8, 2, 112 / 1024),  # 2 * (1 + 10 + 45) / 2^10
        (5, 5, 1.0),
        (10, 0, 2 / 1024),
        (0, 10, 2 / 1024),
        (1, 0, 1.0),
        (9, 2, 2 * (1 + 11 + 55) / 2**11),
        (60, 40, 0.056887933),
    ],
)
def test_sign_test_known_values(a, b, p):
    assert sign_test_p_value(a, b) == pytest.approx(p, rel=1e-6)


def test_sign_test_large_n_stays_exact():
    p = sign_test_p_value(3000, 3000)
    assert p == 1.0
    tiny = sign_test_p_value(1000, 0)
    assert tiny == pytest.approx(2 / 2**1000, rel=1e-9) and tiny > 0
    assert sign_test_p_value(0, 0) is None


def test_summarize_leaves_ties_out_of_rate_and_test():
    s = summarize(["a"] * 8 + ["b"] * 2 + ["tie"] * 5)
    assert (s.wins_a, s.wins_b, s.ties) == (8, 2, 5)
    assert s.win_rate_a == pytest.approx(0.8)
    assert s.ci95 == pytest.approx(wilson_interval(8, 10))
    assert s.p_value == pytest.approx(112 / 1024)
    d = s.as_dict()
    assert d["votes"] == 15 and d["decisive_votes"] == 10
    assert set(d["ci95"]) == {"low", "high"}
    only_ties = summarize(["tie", "tie"])
    assert only_ties.win_rate_a is None and only_ties.ci95 is None and only_ties.p_value is None
    assert summarize([]).as_dict()["votes"] == 0
    with pytest.raises(ValueError):
        summarize(["x"])
    assert math.isfinite(summarize(["a"]).p_value)
