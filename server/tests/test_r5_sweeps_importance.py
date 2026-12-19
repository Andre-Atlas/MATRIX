"""R5 / audit T-10: hyperparameter importance with the real scikit-learn RandomForest (`FakeRF` in
test_sweeps_api.py never exercises the feature matrix, the one-hot aggregation or the degenerate targets).

The forest is seeded (`seed=` of `compute_importance`), so the assertions are stable."""

from __future__ import annotations

import importlib.util
import math
import random

import pytest

from matrix_server.sweeps.engine import compute_importance

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("sklearn") is None, reason="scikit-learn is not installed (uv sync --extra vectors-engines)"
)

PARAMS = {
    "signal": {"type": "float", "min": 0.0, "max": 1.0},
    "noise": {"type": "float", "min": 0.0, "max": 1.0},
    "opt": {"type": "choice", "values": ["adam", "sgd", "lion"]},
    "fixed": {"type": "constant", "value": 1},
}


def _trials(n: int, target) -> list[tuple[dict, float]]:
    rng = random.Random(0)
    out = []
    for _ in range(n):
        p = {"signal": rng.random(), "noise": rng.random(), "opt": rng.choice(["adam", "sgd", "lion"]), "fixed": 1}
        out.append((p, target(p)))
    return out


def _by_param(importance):
    return {item["param"]: item["importance"] for item in importance}


def test_the_parameter_that_drives_the_target_dominates():
    params = {name: PARAMS[name] for name in ("noise", "opt", "fixed", "signal")}  # the winner is declared last
    importance, note = compute_importance(params, _trials(60, lambda p: 10.0 * p["signal"]), seed=1)
    assert note is None and importance is not None
    scores = _by_param(importance)
    assert importance[0]["param"] == "signal" and scores["signal"] > 0.8
    assert scores["fixed"] == 0.0  # a constant parameter carries no information
    assert math.isclose(sum(scores.values()), 1.0, rel_tol=1e-9)
    assert [i["importance"] for i in importance] == sorted((i["importance"] for i in importance), reverse=True)


def test_a_choice_parameter_gets_the_sum_of_its_one_hot_columns():
    target = {"adam": 0.0, "sgd": 5.0, "lion": 10.0}
    importance, note = compute_importance(PARAMS, _trials(60, lambda p: target[p["opt"]]), seed=1)
    assert note is None and importance is not None
    scores = _by_param(importance)
    assert importance[0]["param"] == "opt"
    assert scores["opt"] > 0.9  # three columns, one parameter: aggregated, not the largest column
    assert scores["signal"] + scores["noise"] < 0.1
    assert math.isclose(sum(scores.values()), 1.0, rel_tol=1e-9)


def test_importance_matches_an_independent_fit_of_the_same_forest():
    """Oracle: build the feature matrix by hand and aggregate the one-hot columns of `opt` ourselves."""
    from sklearn.ensemble import RandomForestRegressor

    target = {"adam": 0.0, "sgd": 3.0, "lion": 4.0}
    trials = _trials(60, lambda p: target[p["opt"]] + 2.0 * p["signal"])
    X = [[p["signal"], p["noise"], *[1.0 if p["opt"] == c else 0.0 for c in ("adam", "sgd", "lion")]] for p, _ in trials]
    rf = RandomForestRegressor(n_estimators=64, random_state=5).fit(X, [y for _, y in trials])
    imp = list(rf.feature_importances_)
    expected = {"signal": imp[0], "noise": imp[1], "opt": imp[2] + imp[3] + imp[4], "fixed": 0.0}
    importance, _note = compute_importance(PARAMS, trials, seed=5)
    got = _by_param(importance)
    for name, value in expected.items():
        assert math.isclose(got[name], value / sum(expected.values()), abs_tol=1e-9), name
    assert got["opt"] > max(imp[2:5])  # the sum of the columns, not the largest one


def test_a_log_scaled_parameter_is_ranked_first_when_it_drives_the_target():
    params = {"noise": PARAMS["noise"], "lr": {"type": "float", "min": 1e-5, "max": 1e-1, "log": True}}
    rng = random.Random(3)
    trials = []
    for _ in range(80):
        lr = 10 ** rng.uniform(-5, -1)
        trials.append(({"lr": lr, "noise": rng.random()}, math.log10(lr)))  # linear in log10(lr)
    importance, _note = compute_importance(params, trials, seed=2)
    assert importance is not None and importance[0]["param"] == "lr" and importance[0]["importance"] > 0.9


def test_a_run_with_a_missing_parameter_is_left_out_not_zero_filled():
    trials = _trials(30, lambda p: 10.0 * p["signal"])
    broken = [({k: v for k, v in p.items() if k != "signal"}, y) for p, y in trials[:25]]
    importance, note = compute_importance(PARAMS, broken + trials[25:], seed=1)
    assert importance is None and "valid parameters" in note  # only 5 usable runs remain


def test_only_constant_parameters_have_zero_importance():
    importance, note = compute_importance({"fixed": PARAMS["fixed"]}, [({"fixed": 1}, float(i)) for i in range(12)], seed=1)
    assert note is None and importance == [{"param": "fixed", "importance": 0.0}]


def test_a_constant_target_has_no_importance_to_report():
    importance, note = compute_importance(PARAMS, _trials(30, lambda p: 3.0), seed=1)
    assert importance is None
    assert note and "constant" in note.lower()


def test_constant_parameters_with_a_varying_target_do_not_blame_the_target():
    """Review R2-spec-3: when the parameters, not the target, are constant the note must say so."""
    trials = [({"lr": 0.5, "bs": 1}, 0.1 + 0.07 * i) for i in range(12)]
    params = {"lr": {"type": "float", "min": 0.0, "max": 1.0}, "bs": {"type": "int", "min": 1, "max": 8}}
    importance, note = compute_importance(params, trials, seed=1)
    assert importance is None
    assert note and "target metric is constant" not in note
    assert "parameters" in note.lower()
