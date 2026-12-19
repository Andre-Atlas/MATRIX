"""Experiments, online evals and scores with their judge provenance (E3), against canned server answers."""

from __future__ import annotations

import httpx
import pytest

import matrix_sdk as mx
from matrix_sdk.experiments import Experiment, ExperimentDetail, MetricScore, OnlineEval

LLM = {"judge_kind": "llm", "judge_model": "qwen2.5:1.5b", "simulated": False}
STATEMENTS = [
    {"statement": "Compare TTFT first.", "supported": True, "reason": ""},
    {"statement": "The deploy disabled caching.", "supported": False, "reason": "No context mentions caching."},
]


def _client(routes: dict[tuple[str, str], object]):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = routes[(request.method, request.url.path)]
        return httpx.Response(201 if request.method == "POST" else 200, json=body)

    c = mx.MatrixClient("mx_k", "http://m.test", transport=httpx.MockTransport(handler))
    return c, seen


def test_score_stays_a_dict_and_exposes_who_judged():
    c, seen = _client({("POST", "/api/v1/scores"): {"id": "s1", "name": "faithfulness", "value": 0.4, **LLM}})
    score = c.score("t1", "faithfulness", 0.4)
    assert isinstance(score, dict) and score["value"] == 0.4  # backward compatible
    assert (score.judge_kind, score.judge_model, score.simulated) == ("llm", "qwen2.5:1.5b", False)
    assert seen[0].url.path == "/api/v1/scores"
    c._http.close()


def test_score_from_a_server_before_e2_has_no_provenance():
    c, _ = _client({("POST", "/api/v1/scores"): {"id": "s1", "name": "x", "value": 1.0}})
    score = c.score("t1", "x", 1.0)
    assert (score.judge_kind, score.judge_model, score.simulated) == (None, None, False)
    c._http.close()


def test_experiments_list_carries_judge_and_aggregates():
    meta = {"cells_total": 2, "cells_failed": 0, "partial": False, "judge": "llm", **LLM, "not_evaluated": 1}
    agg = {"mean": 0.8, "pass_rate": 1.0, **LLM, "not_evaluated": 1}
    old = {"cells_total": 1, "cells_failed": 0, "partial": False, "judge": "heuristic"}
    c, _ = _client({("GET", "/api/v1/experiments"): {"items": [
        {"id": "e1", "name": "real", "dataset_id": "d", "status": "done", **LLM, "summary": {"A": {"faithfulness": agg}, "_meta": meta}},
        {"id": "e2", "name": "queued", "dataset_id": "d", "status": "queued", "judge_kind": None, "judge_model": None, "simulated": None, "summary": None},
        {"id": "e3", "name": "old", "dataset_id": "d", "status": "done", "summary": {"A": {"f": {"mean": 0.5, "pass_rate": None}}, "_meta": old}},
    ]}})
    real, queued, legacy = c.experiments.list()
    assert isinstance(real, Experiment)
    assert (real.judge_kind, real.judge_model, real.simulated) == ("llm", "qwen2.5:1.5b", False)
    assert real.summary["A"]["faithfulness"].not_evaluated == 1 and real.meta.not_evaluated == 1
    assert (queued.judge_kind, queued.simulated, queued.summary, queued.meta) == (None, None, {}, None)
    # Before E2 only `_meta.judge` existed: it is read as the heuristic, so simulated.
    assert (legacy.judge_kind, legacy.judge_model, legacy.simulated) == ("heuristic", None, True)
    assert legacy.summary["A"]["f"].judge_kind is None  # a metric no judge scored
    c._http.close()


def test_experiment_without_judged_metric_is_not_read_as_heuristic():
    # Z1 (ciclo 4): from E2 on `_meta` keeps the legacy `judge: "heuristic"` beside `judge_kind: None`
    # when no judged metric ran; that run was judged by nobody, not by the heuristic.
    meta = {"cells_total": 1, "cells_failed": 0, "partial": False, "judge": "heuristic",
            "judge_kind": None, "judge_model": None, "simulated": False}
    exp = Experiment.from_api({"id": "e4", "name": "latency only", "dataset_id": "d", "status": "done",
                               "judge_kind": None, "judge_model": None, "simulated": False, "summary": {"_meta": meta}})
    assert (exp.judge_kind, exp.simulated) == (None, False)
    assert (exp.meta.judge_kind, exp.meta.simulated) == (None, False)


def test_experiment_detail_has_not_evaluated_cells_decomposition_and_incomparable():
    missed = {"value": None, "passed": None, "reason": "judge time budget exceeded", **LLM, "not_evaluated": True,
              "details": {"not_evaluated": True, "statements": []}}
    scored = {"value": 0.5, "passed": False, "reason": "1/2", **LLM, "details": {"statements": STATEMENTS}}
    c, _ = _client({("GET", "/api/v1/experiments/e1"): {
        "experiment": {"id": "e1", "name": "n", "dataset_id": "d", "status": "done", "baseline_experiment_id": "b", **LLM, "summary": {}},
        "results": [
            {"item_id": "i1", "variant": "A", "output": "o", "scores": {"faithfulness": scored, "latency": {"value": 1, "passed": True, "reason": "ok"}}},
            {"item_id": "i2", "variant": "A", "output": "o", "scores": {"faithfulness": missed}},
        ],
        "summary": {},
        "regressions": [{"item_id": "i2", "variant": "A", "metric": "faithfulness", "baseline": 0.9, "current": None,
                         "errored": False, "not_evaluated": True},
                        {"item_id": "i1", "variant": "A", "metric": "latency", "baseline": 1, "current": 0, "errored": False}],
        "regressions_incomparable": [{"item_id": "i1", "variant": "A", "metric": "faithfulness"}],
    }})
    d = c.experiments.get("e1")
    assert isinstance(d, ExperimentDetail)
    first, second = d.results
    assert first.scores["faithfulness"].statements == STATEMENTS
    assert first.scores["faithfulness"].judge_model == "qwen2.5:1.5b"
    assert first.scores["latency"].judge_kind is None and first.scores["latency"].simulated is None
    gap = second.scores["faithfulness"]
    assert gap.not_evaluated and gap.value is None and gap.passed is None
    assert d.regressions[0].not_evaluated and d.regressions[0].current is None and not d.regressions[1].not_evaluated
    assert [(x.item_id, x.metric) for x in d.regressions_incomparable] == [("i1", "faithfulness")]
    c._http.close()


def test_a_not_evaluated_flag_only_in_details_is_still_not_evaluated():
    assert MetricScore.from_api({"value": None, "passed": None, "details": {"not_evaluated": True}}).not_evaluated
    assert not MetricScore.from_api({"value": None, "passed": None, "reason": "n/a"}).not_evaluated


def test_online_evals_carry_stats_and_tolerate_older_servers():
    stats = {"scored": 38, "scored_simulated": 3, "not_evaluated": 4, "not_evaluated_rate": 4 / 42}
    c, _ = _client({("GET", "/api/v1/online-evals"): {"items": [
        {"id": "o1", "name": "n", "metric": "faithfulness", "sampling_rate": 0.1, "enabled": True, "stats": stats},
        {"id": "o2", "name": "old", "metric": "faithfulness", "sampling_rate": 1.0},
    ]}})
    new, old = c.experiments.list_online_evals()
    assert isinstance(new, OnlineEval)
    assert (new.stats.scored, new.stats.scored_simulated, new.stats.not_evaluated) == (38, 3, 4)
    assert new.stats.not_evaluated_rate == pytest.approx(4 / 42)
    assert old.stats is None
    c._http.close()


@pytest.mark.parametrize("bad", [".", ".."])
def test_dot_path_segments_are_refused(bad):
    # Z1 (ciclo 4): httpx resolves `.`/`..`, so get("..") would GET /api/v1 instead of an experiment.
    from matrix_sdk.client import _seg

    with pytest.raises(ValueError):
        _seg(bad)
    assert _seg("a/b") == "a%2Fb" and _seg("...") == "..."


def test_incomparable_cells_say_why_and_rejudge_posts_to_the_server():
    # Two judge models give `judge_model` (Z1 do ciclo 6); an older server sends no reason. Rejudge: J1, ciclo 8.
    from matrix_sdk.experiments import INCOMPARABLE_JUDGE_MODEL, IncomparableCell

    c, seen = _client({
        ("GET", "/api/v1/experiments/e2"): {
            "experiment": {"id": "e2", "name": "n", "dataset_id": "d", "status": "done", "baseline_experiment_id": "b",
                           "rejudged_from_experiment_id": "e1", **LLM, "summary": {}},
            "results": [], "summary": {}, "regressions": [],
            "regressions_incomparable": [
                {"item_id": "i1", "variant": "A", "metric": "faithfulness", "reason": "judge_model"},
                {"item_id": "i2", "variant": "A", "metric": "faithfulness", "reason": "simulated"},
            ],
        },
        ("POST", "/api/v1/experiments/e1/rejudge"): {"id": "e3", "status": "queued", "rejudged_from_experiment_id": "e1"},
    })
    d = c.experiments.get("e2")
    assert d.experiment.rejudged_from_experiment_id == "e1"
    assert [(x.item_id, x.reason, x.judge_model_changed) for x in d.regressions_incomparable] == [
        ("i1", INCOMPARABLE_JUDGE_MODEL, True), ("i2", "simulated", False)]
    assert IncomparableCell.from_api({"item_id": "i", "variant": "v", "metric": "m"}).reason is None
    assert c.experiments.rejudge("e1") == {"id": "e3", "status": "queued", "rejudged_from_experiment_id": "e1"}
    c.experiments.rejudge("e1", name="7b", baseline_experiment_id=None)
    import json as _json
    assert [_json.loads(r.content) for r in seen if r.method == "POST"] == [
        {}, {"name": "7b", "baseline_experiment_id": None}]
    c._http.close()
