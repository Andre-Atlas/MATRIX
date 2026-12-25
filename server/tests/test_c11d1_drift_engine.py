"""D1 (ciclo 11): what the engine concludes. Planted drift is found, the unchanged column next to it is not accused, and
too little data gives no verdict."""

from __future__ import annotations

import json
import time

import numpy as np
import pytest

from matrix_server.drift.config import DriftConfig
from matrix_server.drift.engine import compare
from matrix_server.drift.sources import SourceError, _csv_rows, _header
from matrix_server.drift.table import Table, column_type, flatten

WINDOW = {"type": "traces", "window": {"from": "2026-12-01T00:00:00Z"}}


def config(**options) -> DriftConfig:
    return DriftConfig.model_validate({"reference": WINDOW, "current": WINDOW, **options})


def table(typed: bool = True, **columns) -> Table:
    rows = len(next(iter(columns.values()))) if columns else 0
    return Table({k: list(v) for k, v in columns.items()}, rows, rows, typed=typed)


def run(ref: Table, cur: Table, **options):
    summary, result = compare(ref, cur, config(**options))
    json.dumps([summary, result], allow_nan=False)  # everything can be stored
    return summary, result, {c["name"]: c for c in result["columns"]}


@pytest.fixture
def rng():
    return np.random.default_rng(11)


@pytest.mark.parametrize("rows", [120, 3000])
def test_planted_drift_is_found_and_the_equal_column_is_not_accused(rng, rows):
    plan = ["free", "pro", "team"]
    ref = table(price=rng.normal(100, 10, rows).tolist(), age=rng.normal(40, 8, rows).tolist(),
                plan=rng.choice(plan, rows, p=[0.6, 0.3, 0.1]).tolist(),
                region=rng.choice(["br", "us"], rows).tolist())
    cur = table(price=rng.normal(115, 10, rows).tolist(), age=rng.normal(40, 8, rows).tolist(),
                plan=rng.choice(plan, rows, p=[0.1, 0.3, 0.6]).tolist(),
                region=rng.choice(["br", "us"], rows).tolist())
    summary, _, columns = run(ref, cur)
    assert {n: c["verdict"] for n, c in columns.items()} == {
        "price": "drift", "age": "no_drift", "plan": "drift", "region": "no_drift"
    }
    assert (columns["price"]["drifted"], columns["age"]["drifted"]) == (True, False)
    assert summary["drifted_columns"] == ["price", "plan"]
    assert (summary["verdict"], summary["tested"], summary["share"], summary["quality_issues"]) == ("drift", 4, 0.5, 0)
    want = {"price": "wasserstein", "plan": "psi"} if rows >= 1000 else {"price": "ks", "plan": "chi2"}
    assert {n: columns[n]["test"] for n in want} == want


@pytest.mark.parametrize("test", ["ks", "psi", "wasserstein", "kl"])
def test_each_numeric_test_finds_the_shift_and_spares_the_equal_column(rng, test):
    n = 2000
    ref = table(moved=rng.normal(size=n).tolist(), same=rng.normal(size=n).tolist())
    cur = table(moved=rng.normal(1, size=n).tolist(), same=rng.normal(size=n).tolist())
    _, _, columns = run(ref, cur, tests={"moved": test, "same": test})
    assert [(c["test"], c["verdict"]) for c in columns.values()] == [(test, "drift"), (test, "no_drift")]


def test_unchanged_data_is_seldom_accused(rng):
    """200 reports of 12 unchanged columns: about 5% may have a false alarm, not the 46% of one raw p-value per column."""
    accused = 0
    for _ in range(200):
        ref = table(**{f"c{i}": rng.normal(size=80).tolist() for i in range(12)})
        cur = table(**{f"c{i}": rng.normal(size=80).tolist() for i in range(12)})
        accused += run(ref, cur)[0]["verdict"] == "drift"
    assert accused <= 20


def test_a_small_sample_gives_no_verdict(rng):
    ref = table(x=rng.normal(size=29).tolist(), k=["a"] * 29)
    cur = table(x=rng.normal(50, size=2000).tolist(), k=["b"] * 2000)
    for tests in ({}, {"x": "ks", "k": "chi2"}, {"x": "psi", "k": "psi"}, {"x": "kl"}, {"x": "wasserstein"}):
        summary, _, columns = run(ref, cur, tests=tests)
        for c in columns.values():
            assert (c["verdict"], c["drifted"], c["statistic"], c["p_value"]) == ("insufficient_data", None, None, None)
            assert "29 values" in c["reason"]
        assert (summary["verdict"], summary["share"], summary["insufficient_data"]) == ("insufficient_data", None, 2)


@pytest.mark.parametrize("test", ["psi", "kl", "wasserstein"])
def test_a_distance_that_is_only_noise_gives_no_verdict(rng, test):
    """60 rows pass the minimum, but these distances would be near their threshold without any drift."""
    _, _, columns = run(table(x=rng.normal(size=60).tolist()), table(x=rng.normal(size=60).tolist()), tests={"x": test})
    assert columns["x"]["verdict"] == "insufficient_data"
    assert "without any drift" in columns["x"]["reason"]


def test_auto_falls_back_to_ks_when_wasserstein_cannot_tell(rng):
    constant = table(x=[7.0] * 1500)
    _, _, columns = run(constant, table(x=[7.0] * 1500))
    assert (columns["x"]["test"], columns["x"]["verdict"]) == ("ks", "no_drift")
    _, _, columns = run(constant, table(x=[7.0] * 1400 + [9.0] * 100))
    assert (columns["x"]["test"], columns["x"]["verdict"]) == ("ks", "drift")
    _, _, columns = run(constant, constant, tests={"x": "wasserstein"})
    assert columns["x"]["verdict"] == "not_tested"


def test_histograms_have_at_most_50_bins_and_count_every_value(rng):
    values = rng.normal(size=9000)
    values[0] = 1e9  # one extreme value does not squeeze the rest into one bin
    _, _, columns = run(table(x=values.tolist()), table(x=rng.normal(size=9000).tolist()))
    h = columns["x"]["histogram"]
    assert len(h["reference"]) == len(h["current"]) == len(h["edges"]) - 1 == 50
    assert sum(h["reference"]) == sum(h["current"]) == 9000
    assert max(h["reference"]) < 1000
    many = [f"k{i}" for i in range(80)] * 20
    _, _, columns = run(table(k=many), table(k=many))
    h = columns["k"]["histogram"]
    assert len(h["categories"]) == 50 and h["categories"][-1] == "(other)"
    assert sum(h["reference"]) == 1600


def test_a_new_category_is_drift():
    summary, _, columns = run(table(k=["a"] * 200), table(k=["a"] * 150 + ["new"] * 50))
    assert columns["k"]["verdict"] == "drift" and summary["drifted"] == 1


def test_kinds():
    n = 200
    ref = table(
        flag=[True, False] * 100, code=[f"id-{i}" for i in range(n)],
        question=[f"qual é o prazo do pedido {i}" for i in range(n)], few=["x", "y"] * 100, level=[1, 2, 3, 4] * 50,
    )
    _, _, columns = run(ref, ref, tests={"level": "chi2"})
    assert {k: c["kind"] for k, c in columns.items()} == {
        "flag": "categorical", "code": "identifier", "question": "text", "few": "categorical", "level": "categorical"
    }
    assert columns["code"]["verdict"] == "not_tested" and "identifier" in columns["code"]["reason"]
    assert columns["level"]["histogram"]["categories"] == ["1", "2", "3", "4"]


def test_quality_nulls_schema_types_and_outliers(rng):
    n = 400
    base = rng.normal(size=n)
    wild = base.copy()
    wild[:40] = 50
    ref = table(x=base.tolist(), y=base.tolist(), gone=[1] * n, code=[1, 2] * 200, ok=base.tolist())
    cur = table(x=wild.tolist(), y=[None] * 100 + base[100:].tolist(), added=[1] * n, code=["1", "b"] * 200,
                ok=base.tolist())
    summary, result, columns = run(ref, cur)
    quality = result["quality"]
    assert quality["schema"] == {"missing": ["gone"], "extra": ["added"],
                                 "type_changes": [{"column": "code", "from": "number", "to": "string"}]}
    assert (quality["nulls"]["y"]["reference"], quality["nulls"]["y"]["current"]) == (0.0, 0.25)
    assert (quality["nulls"]["y"]["verdict"], quality["nulls"]["ok"]["verdict"]) == ("drift", "no_drift")
    assert quality["outliers"]["x"]["current"] > quality["outliers"]["x"]["reference"] + 0.08
    assert summary["quality_issues"] == 4
    assert columns["code"]["current"]["invalid"] == n  # text where the reference has numbers
    assert set(columns) == {"x", "y", "code", "ok"}


def test_a_column_that_became_empty_is_reported(rng):
    x = rng.normal(size=300).tolist()
    summary, result, columns = run(table(x=x), table(x=[None] * 300))
    assert columns["x"]["verdict"] == "insufficient_data"
    assert result["quality"]["nulls"]["x"]["verdict"] == "drift"
    assert summary["quality_issues"] == 1


def test_empty_sides_say_nothing():
    for ref, cur in ((table(), table()), (table(x=[1.0] * 50), table(x=[])), (table(x=[1.0] * 50), table())):
        summary, result, _ = run(ref, cur)
        assert summary["verdict"] == "insufficient_data" and summary["share"] is None
        assert result["quality"]["schema"]["missing"] == []


WORDS = ["o", "pedido", "chegou", "hoje", "na", "loja", "e", "o", "cliente", "ficou", "feliz", "com", "a", "entrega", "rápida", "do", "produto", "novo"]


def _texts(rng, n, words=WORDS, low=6, high=14):
    return [" ".join(rng.choice(words, rng.integers(low, high))) + "." for _ in range(n)]


def test_text_drift_by_descriptor(rng):
    ref = _texts(rng, 300)
    _, result, columns = run(table(t=ref), table(t=_texts(rng, 300)))
    assert columns["t"]["verdict"] == "no_drift"  # the vocabulary's own half is not compared with itself
    assert set(result["text"]["t"]["descriptors"]) == {"length", "tokens", "oov", "readability"}

    _, result, columns = run(table(t=ref), table(t=_texts(rng, 300, low=20, high=30)))
    found = result["text"]["t"]["descriptors"]
    assert columns["t"]["verdict"] == "drift" and "length" in columns["t"]["reason"]
    assert (found["length"]["verdict"], found["tokens"]["verdict"], found["oov"]["verdict"]) == ("drift", "drift", "no_drift")

    other = ["le", "colis", "est", "arrivé", "hier", "dans", "une", "boutique", "avec", "beaucoup", "de", "retard"]
    _, result, _ = run(table(t=ref), table(t=_texts(rng, 300, words=other)))
    oov = result["text"]["t"]["descriptors"]["oov"]
    assert oov["verdict"] == "drift" and oov["current"]["mean"] > 0.8 and oov["reference"]["mean"] < 0.05


def test_forbidden_patterns(rng):
    ref, cur = _texts(rng, 200), _texts(rng, 200)
    cur[:40] = [t + " cpf 123.456.789-00" for t in cur[:40]]
    patterns = [r"\d{3}\.\d{3}\.\d{3}-\d{2}", "senha"]
    _, result, _ = run(table(t=ref), table(t=cur), forbidden_patterns=patterns)
    found = result["text"]["t"]["descriptors"]
    first, second = found["forbidden_pattern_1"], found["forbidden_pattern_2"]
    assert (first["verdict"], first["pattern"], first["current"]) == (
        "drift", patterns[0], {"count": 200, "hits": 40, "share": 0.2})
    assert (second["verdict"], second["reference"]["hits"]) == ("no_drift", 0)


def test_short_text_samples_give_no_verdict(rng):
    _, _, columns = run(table(t=_texts(rng, 12)), table(t=_texts(rng, 200)), text_columns=["t"])
    assert columns["t"]["verdict"] == "insufficient_data"


def test_columns_asked_for(rng):
    side = table(a=rng.normal(size=50).tolist(), b=rng.normal(size=50).tolist())
    _, result, columns = run(side, side, columns=["b", "zzz"])
    assert list(columns) == ["b"] and result["warnings"] == ["column 'zzz' is on neither side"]


def test_column_types_and_flatten():
    assert column_type(["1", "2.5", "-3e2"], typed=False) == "number"
    assert column_type(["1", "2.5"], typed=True) == "string"  # JSON text that looks like a number is a text
    assert column_type(["true", "False"], typed=False) == "boolean"
    assert column_type([None, None], typed=True) == "empty"
    assert column_type(["1"] * 96 + ["x"] * 4, typed=False) == "number"
    assert column_type(["1"] * 90 + ["x"] * 10, typed=False) == "string"
    assert column_type(["1_000", "infinity", "nan"], typed=False) == "string"
    assert column_type([10**400, 10**400], typed=True) == "string"  # past what a float holds
    assert flatten({"a": {"b": 1, "c": [1, 2]}, "d": float("nan")}) == {"a.b": 1, "a.c": "[1, 2]", "d": None}


def test_the_csv_header_names_are_unique_and_a_huge_one_is_refused_fast():
    """The header is read before the limit on the columns: a quadratic pass over it held a worker for hours."""
    assert _header(["a", " a ", "", "a", "a_2", "column_3"]) == ["a", "a_2", "column_3", "a_3", "a_2_2", "column_3_2"]
    started = time.perf_counter()
    for names in (["a"] * 100_000, [f"c{i}" for i in range(100_000)]):
        assert len(set(_header(names))) == 100_000
    with pytest.raises(SourceError, match="100000 columns"):
        next(_csv_rows(iter([",".join("a" * 100_000), "1"]), ",", None))
    assert time.perf_counter() - started < 10
