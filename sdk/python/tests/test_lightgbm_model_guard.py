"""CVE-2026-92786: LightGBM trusts the indices in a model file. The guard refuses a crafted file before LightGBM
parses it, and a crafted model already in memory before SHAP or `predict` runs."""

import re

import lightgbm as lgb
import numpy as np
import pytest

from matrix_sdk import evaluation as ev
from matrix_sdk.integrations.lightgbm import UnsafeModelError, check_model, check_model_text, load_model

BASE = {"verbose": -1, "num_leaves": 6, "min_data_in_leaf": 5, "seed": 0, "num_threads": 1}


def _train(cat=False, **params):
    rng = np.random.default_rng(0)
    X = rng.normal(size=(200, 4))
    X[:, 3] = rng.integers(0, 8, size=200)
    y = X[:, 0] * 2 + (X[:, 3] % 2) * 3 + rng.normal(scale=0.1, size=200)
    if params.get("num_class"):
        y = np.digitize(y, np.quantile(y, [0.33, 0.66]))
    elif params.get("objective") == "binary":
        y = (y > np.median(y)).astype(int)
    data = lgb.Dataset(X, y, categorical_feature=[3] if cat else "auto", params={"min_data_per_group": 1})
    return lgb.train({**BASE, "objective": "regression", **params}, data, num_boost_round=4), X


REAL = {
    "regression": {},
    "binary": {"objective": "binary"},
    "multiclass": {"objective": "multiclass", "num_class": 3},
    "ova": {"objective": "multiclassova", "num_class": 3},
    "categorical": {"cat": True, "cat_smooth": 0, "cat_l2": 0, "min_data_per_group": 1},
    "linear_tree": {"linear_tree": True},
    "dart": {"boosting": "dart"},
    "random_forest": {"boosting": "rf", "bagging_freq": 1, "bagging_fraction": 0.5},
    "single_leaf": {"min_data_in_leaf": 1000},
}


@pytest.mark.parametrize("kind", REAL)
def test_real_models_load_and_predict_the_same(tmp_path, kind):
    booster, X = _train(**REAL[kind])
    path = tmp_path / "model.txt"
    booster.save_model(path)
    if kind == "categorical":
        assert "cat_boundaries=" in path.read_text()
    check_model(booster)
    np.testing.assert_array_equal(load_model(path).predict(X), booster.predict(X))


def test_model_without_tree_sizes_loads(tmp_path):
    booster, X = _train()
    path = tmp_path / "model.txt"
    path.write_text(re.sub(r"tree_sizes=.*\n", "", booster.model_to_string()))
    np.testing.assert_array_equal(load_model(path).predict(X), booster.predict(X))


def _set(text, field, index, value, tree=0):
    """Replaces one number of `field` in one tree, and fixes `tree_sizes` so that only that number is wrong."""
    head, *trees = re.split(r"(?=^Tree=)", text, flags=re.MULTILINE)
    line = re.search(rf"^{field}=(.*)$", trees[tree], flags=re.MULTILINE)
    values = line[1].split(" ")
    values[index] = str(value)
    trees[tree] = trees[tree][:line.start(1)] + " ".join(values) + trees[tree][line.end(1):]
    sizes = [len(t.split("end of trees")[0].encode()) for t in trees]
    return re.sub(r"tree_sizes=.*", "tree_sizes=" + " ".join(map(str, sizes)), head) + "".join(trees)


CRAFTED = {
    "leaf out of range (the CVE write)": ("left_child", 0, -500000),
    "node out of range": ("right_child", 1, 500000),
    "root as child (cycle)": ("left_child", 1, 0),
    "leaf used twice": ("left_child", -1, -1),
    "feature out of range": ("split_feature", 0, 4),
    "negative feature": ("split_feature", 0, -1),
    "more leaves than arrays": ("num_leaves", 0, 900),
    "index that wraps in 32 bits": ("left_child", 0, 4294967295),
    "not a number": ("left_child", 0, "1x"),
}


@pytest.mark.parametrize("case", CRAFTED)
@pytest.mark.parametrize("tree", [0, 3])
def test_crafted_file_never_reaches_lightgbm(tmp_path, monkeypatch, case, tree):
    booster, _ = _train()
    text = booster.model_to_string()
    assert _set(text, "num_leaves", 0, 6, tree) == text  # the helper alone changes nothing
    path = tmp_path / "model.txt"
    path.write_text(_set(text, *CRAFTED[case], tree=tree))
    monkeypatch.setattr(lgb, "Booster", lambda *a, **k: pytest.fail("LightGBM parsed a refused model"))
    with pytest.raises(UnsafeModelError):
        load_model(path)


def test_crafted_categorical_and_linear_indices():
    text = _train(**REAL["categorical"])[0].model_to_string()
    kinds = re.search(r"^decision_type=(.*)$", text, flags=re.MULTILINE)[1].split(" ")
    node = next(i for i, k in enumerate(kinds) if int(k) & 1)
    for field, index, value in (("threshold", node, 999), ("cat_boundaries", 1, -4), ("cat_boundaries", -1, 9999)):
        with pytest.raises(UnsafeModelError):
            check_model_text(_set(text, field, index, value))
    text = _train(**REAL["linear_tree"])[0].model_to_string()
    trees = re.findall(r"^num_features=(.*)$", text, flags=re.MULTILINE)
    tree = next(i for i, t in enumerate(trees) if any(map(int, t.split())))
    counts = trees[tree].split()
    with pytest.raises(UnsafeModelError):
        check_model_text(_set(text, "num_features", 0, int(counts[0]) + 5, tree))
    line = re.findall(r"^leaf_features=(.*)$", text, flags=re.MULTILINE)[tree].split(" ")
    with pytest.raises(UnsafeModelError, match="leaf_features"):
        check_model_text(_set(text, "leaf_features", next(i for i, v in enumerate(line) if v), 77, tree))


def test_text_that_lightgbm_would_read_differently_is_refused():
    text = _train()[0].model_to_string()
    check_model_text(text)
    size = re.search(r"tree_sizes=(\d+)", text)[1]
    for bad in (
        text.replace(f"tree_sizes={size}", f"tree_sizes={int(size) + 1}"),  # would jump past the checked trees
        text.replace("left_child=", "left_child=0\nleft_child=", 1),
        text.replace("max_feature_idx=3", "max_feature_idx=3\nmax_feature_idx=900"),
        text.replace("max_feature_idx=3", "=max_feature_idx=900\nmax_feature_idx=3"),
        text.replace("num_tree_per_iteration=1", "num_tree_per_iteration=4"),
        text.replace("num_cat=0\n", "num_cat=0\r", 1),
        text.replace("num_cat=0\n", "num_cat=0\0\n", 1),
        text[:text.index("right_child=") + 14],
        "",
    ):
        with pytest.raises(UnsafeModelError):
            check_model_text(bad)


def test_evaluation_refuses_a_crafted_model_in_memory(server, make_run, monkeypatch):
    booster, X = _train()
    crafted = lgb.Booster(model_str=_set(booster.model_to_string(), "left_child", 0, -500000))  # parsing is harmless
    monkeypatch.setattr(lgb.Booster, "predict", lambda *a, **k: pytest.fail("ran a refused model"))
    y = np.zeros(len(X))
    for method in ("auto", "shap", "model", "permutation"):
        with pytest.raises(UnsafeModelError):
            ev.feature_importance_data(crafted, X, y, method=method)
    run = make_run()
    with pytest.raises(UnsafeModelError):
        ev.evaluate_and_log(run, crafted, X, y, task="regression")
    run.finish(timeout=2)


def test_evaluation_still_explains_trained_lightgbm_models(server, make_run):
    pytest.importorskip("shap")
    booster, X = _train()
    assert ev.feature_importance_data(booster, X)["method"] == "shap"
    run = make_run()
    y = (X[:, 0] > 0).astype(int)
    out = ev.evaluate_and_log(run, lgb.LGBMClassifier(n_estimators=5, verbose=-1).fit(X, y), X, y)
    run.finish(timeout=2)
    assert out["task"] == "classification" and out["importance"]["method"] == "shap"
