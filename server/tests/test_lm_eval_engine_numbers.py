"""Z1-L9: lm-eval metric values that are NaN or infinite count as absent, never as a score."""

from __future__ import annotations

import math

import pytest

from matrix_server.benchmarks.lm_eval_engine import _number, _split_metrics


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf"), 10**400, True, "0.5", None])
def test_lm_eval_number_rejects_non_finite_and_non_numbers(value):
    assert _number(value) is None


@pytest.mark.parametrize("value", [0, 1, 0.25, -3.5])
def test_lm_eval_number_keeps_finite_values(value):
    out = _number(value)
    assert out == float(value) and math.isfinite(out)


def test_lm_eval_split_metrics_drops_non_finite_values():
    values, errors = _split_metrics({
        "exact_match,flexible-extract": float("nan"),
        "exact_match_stderr,flexible-extract": float("inf"),
        "acc,none": 0.5,
        "acc_stderr,none": 0.1,
    })
    assert values == {"acc": 0.5} and errors == {"acc": 0.1}
