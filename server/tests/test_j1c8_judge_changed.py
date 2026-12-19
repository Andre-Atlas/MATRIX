"""J1 (ciclo 8, AND-101): a regression is computed only when the baseline and the run had the same judge
(`judge_kind` and `judge_model`); otherwise the cell is `regressions_incomparable` with reason
`judge_changed`. `POST /experiments/{id}/rejudge` scores an experiment's stored outputs again with the
current judge, as a new experiment that points at the source; the source is left as it was."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fake_ollama import serve_fake_ollama
from sqlalchemy import select
from test_experiments import (  # noqa: F401  (db_url and env are fixtures)
    _create,
    _drain,
    _get,
    _variants,
    db_url,
    env,
)

from matrix_server.evals import runner as eval_runner
from matrix_server.storage.models import Experiment, ExperimentResult

OLD_JUDGE = "qwen2.5:1.5b"
NEW_JUDGE = "qwen2.5:7b"
FAITH = [{"type": "faithfulness"}, {"type": "contains"}]


def _row(item, value, *, kind="llm", model=NEW_JUDGE, metric="f", **extra):
    score = {"value": value, "passed": None if value is None else value >= 0.7, "judge_kind": kind,
             "judge_model": model, "simulated": kind == "heuristic", **extra}
    return SimpleNamespace(item_id=item, variant="v", scores={metric: score}, output="o", error=None)


# --- comparison ----------------------------------------------------------------------------------------------------


def test_another_judge_model_is_judge_changed_not_a_regression():
    """Failed before J1: a 1.5b baseline against a 7b run was compared (the 0.9 -> 0.2 drop was a regression)."""
    base = [_row("1", 0.9, model=OLD_JUDGE)]
    current = [_row("1", 0.2, model=NEW_JUDGE)]
    assert eval_runner.find_regressions(base, current) == []
    assert eval_runner.find_incomparable(base, current) == [
        {"item_id": "1", "variant": "v", "metric": "f", "reason": "judge_changed"}
    ]


def test_same_judge_still_regresses_and_is_comparable():
    base = [_row("1", 0.9)]
    current = [_row("1", 0.2)]
    assert [r["metric"] for r in eval_runner.find_regressions(base, current)] == ["f"]
    assert eval_runner.find_incomparable(base, current) == []


def test_not_evaluated_under_another_judge_is_incomparable_not_a_regression():
    base = [_row("1", 0.9, model=OLD_JUDGE)]
    current = [_row("1", None, not_evaluated=True)]
    assert eval_runner.find_regressions(base, current) == []
    assert [c["reason"] for c in eval_runner.find_incomparable(base, current)] == ["judge_changed"]


def test_real_against_simulated_keeps_its_own_reason():
    base = [_row("1", 1.0, kind="heuristic", model=None)]
    current = [_row("1", 0.0)]
    assert eval_runner.find_regressions(base, current) == []
    assert [c["reason"] for c in eval_runner.find_incomparable(base, current)] == ["simulated_mixed"]


def test_a_judge_whose_model_was_never_stored_does_not_compare_with_a_known_one():
    legacy = SimpleNamespace(item_id="1", variant="v", output="o", error=None,
                             scores={"f": {"value": 0.9, "passed": True, "details": {"judge": "llm"}}})
    current = [_row("1", 0.2)]
    assert eval_runner.find_regressions([legacy], current) == []
    assert [c["reason"] for c in eval_runner.find_incomparable([legacy], current)] == ["judge_changed"]


def test_heuristic_on_both_sides_and_unjudged_metrics_still_compare():
    base = [_row("1", 0.9, kind="heuristic", model=None)]
    current = [_row("1", 0.2, kind="heuristic", model=None)]
    assert [r["metric"] for r in eval_runner.find_regressions(base, current)] == ["f"]
    plain = lambda v: SimpleNamespace(item_id="1", variant="v", output="o", error=None,  # noqa: E731
                                      scores={"contains": {"value": v, "passed": v == 1.0}})
    assert [r["metric"] for r in eval_runner.find_regressions([plain(1.0)], [plain(0.0)])] == ["contains"]
    assert eval_runner.find_incomparable([plain(1.0)], [plain(0.0)]) == []


def test_an_errored_cell_is_a_regression_whoever_judged_the_baseline():
    base = [_row("1", 0.9, model=OLD_JUDGE)]
    errored = SimpleNamespace(item_id="1", variant="v", output=None, error="boom",
                              scores={"f": {"value": None, "passed": None, "reason": "skipped: provider error"}})
    assert [r["errored"] for r in eval_runner.find_regressions(base, [errored])] == [True]
    assert eval_runner.find_incomparable(base, [errored]) == []


# --- end to end with the local judge --------------------------------------------------------------------------------


@pytest.fixture
def fake(env, monkeypatch):  # noqa: F811
    with serve_fake_ollama(monkeypatch) as state:
        state.default_reply = '{"statements": ["a"], "verdict": 1, "reason": "ok"}'
        yield state


def _run_with_judge(env, monkeypatch, model, **overrides):  # noqa: F811
    monkeypatch.setenv("MATRIX_JUDGE_MODEL", model)
    resp = _create(env, variants=_variants(prompts={"inline": {"template": "Answer: {{question}}"}},
                                           models=("model-a",)), metrics=FAITH, **overrides)
    assert resp.status_code == 201, resp.text
    _drain(env)
    return _get(env, resp.json()["id"])


def test_rejudge_scores_the_same_outputs_with_the_current_judge(env, fake, monkeypatch):  # noqa: F811
    old = _run_with_judge(env, monkeypatch, OLD_JUDGE)
    assert old["experiment"]["judge_model"] == OLD_JUDGE
    assert old["experiment"]["rejudged_from_experiment_id"] is None
    new = _run_with_judge(env, monkeypatch, NEW_JUDGE, baseline_experiment_id=old["experiment"]["id"])
    assert new["regressions"] == []
    reasons = {(c["metric"], c["reason"]) for c in new["regressions_incomparable"]}
    assert reasons == {("faithfulness", "judge_changed")}  # `contains` is not judged: it still compares

    # The judge is now the 7b: rejudge the old baseline. No variant is called again (the variants use the
    # `fake` provider; the judge is `ollama`).
    real_get_provider = eval_runner.get_provider

    def no_variant_call(name, **kwargs):
        if name == "fake":
            raise AssertionError("a rejudge must not call the variant")
        return real_get_provider(name, **kwargs)

    monkeypatch.setattr(eval_runner, "get_provider", no_variant_call)
    client, auth = env["client"], env["auth"]
    resp = client.post(f"/api/v1/experiments/{old['experiment']['id']}/rejudge", json={}, headers=auth)
    assert resp.status_code == 201, resp.text
    rejudged_id = resp.json()["id"]
    assert resp.json()["rejudged_from_experiment_id"] == old["experiment"]["id"]
    _drain(env)
    rejudged = _get(env, rejudged_id)
    exp = rejudged["experiment"]
    assert exp["status"] == "done", exp["error"]
    assert exp["rejudged_from_experiment_id"] == old["experiment"]["id"]
    assert exp["judge_kind"] == "llm" and exp["judge_model"] == NEW_JUDGE
    assert exp["name"] == f"{old['experiment']['name']} (rejudged)"
    assert exp["variants"] == old["experiment"]["variants"] and exp["metrics"] == old["experiment"]["metrics"]
    by_cell = {(r["item_id"], r["variant"]): r for r in old["results"]}
    assert len(rejudged["results"]) == len(old["results"])
    for row in rejudged["results"]:
        before = by_cell[(row["item_id"], row["variant"])]
        assert row["output"] == before["output"] and row["latency_ms"] == before["latency_ms"]
        assert row["scores"]["faithfulness"]["judge_model"] == NEW_JUDGE
    listed = {e["id"]: e for e in client.get("/api/v1/experiments", headers=auth).json()["items"]}
    assert listed[rejudged_id]["rejudged_from_experiment_id"] == old["experiment"]["id"]

    # The source is left as it was.
    assert _get(env, old["experiment"]["id"]) == old

    # The rejudged run and the 7b run had the same judge: they compare again.
    monkeypatch.setattr(eval_runner, "get_provider", real_get_provider)
    again = _run_with_judge(env, monkeypatch, NEW_JUDGE, baseline_experiment_id=rejudged_id)
    assert again["regressions_incomparable"] == []


def test_rejudged_baseline_makes_the_run_comparable(env, fake, monkeypatch):  # noqa: F811
    old = _run_with_judge(env, monkeypatch, OLD_JUDGE)
    resp = env["client"].post(f"/api/v1/experiments/{old['experiment']['id']}/rejudge",
                              json={"name": "baseline 7b", "baseline_experiment_id": None}, headers=env["auth"])
    assert resp.status_code == 201, resp.text
    monkeypatch.setenv("MATRIX_JUDGE_MODEL", NEW_JUDGE)
    _drain(env)
    rejudged = _get(env, resp.json()["id"])["experiment"]
    assert rejudged["name"] == "baseline 7b" and rejudged["baseline_experiment_id"] is None
    assert rejudged["judge_model"] == NEW_JUDGE
    new = _run_with_judge(env, monkeypatch, NEW_JUDGE, baseline_experiment_id=rejudged["id"])
    assert new["regressions_incomparable"] == []


def test_rejudge_keeps_the_source_baseline_by_default_and_failed_cells_stay_failed(env, fake, monkeypatch):  # noqa: F811
    base = _run_with_judge(env, monkeypatch, OLD_JUDGE)
    run = _run_with_judge(env, monkeypatch, OLD_JUDGE, baseline_experiment_id=base["experiment"]["id"])
    factory = env["client"].app.state.session_factory
    with factory() as s, s.begin():  # one cell of the run had a provider error
        row = s.scalars(select(ExperimentResult).where(
            ExperimentResult.experiment_id == run["experiment"]["id"])).first()
        row.output, row.error, failed_item = None, "provider error: boom", row.item_id
    monkeypatch.setenv("MATRIX_JUDGE_MODEL", NEW_JUDGE)
    resp = env["client"].post(f"/api/v1/experiments/{run['experiment']['id']}/rejudge", headers=env["auth"])
    assert resp.status_code == 201, resp.text
    _drain(env)
    rejudged = _get(env, resp.json()["id"])
    assert rejudged["experiment"]["baseline_experiment_id"] == base["experiment"]["id"]
    failed = [r for r in rejudged["results"] if r["item_id"] == failed_item]
    assert failed and failed[0]["output"] is None and failed[0]["error"] == "provider error: boom"
    assert failed[0]["scores"]["faithfulness"]["value"] is None
    assert rejudged["summary"]["_meta"]["cells_failed"] == 1
    # The base was judged by the 1.5b: judged metrics do not compare, the failed cell is still a regression.
    assert {c["reason"] for c in rejudged["regressions_incomparable"]} == {"judge_changed"}
    assert {(r["item_id"], r["errored"]) for r in rejudged["regressions"]} >= {(failed_item, True)}


def test_rejudge_validation(env):  # noqa: F811
    client, auth = env["client"], env["auth"]
    assert client.post("/api/v1/experiments/nope/rejudge", json={}, headers=auth).status_code == 404
    queued = _create(env).json()["id"]
    resp = client.post(f"/api/v1/experiments/{queued}/rejudge", json={}, headers=auth)
    assert resp.status_code == 422 and "finished" in resp.text
    _drain(env)
    assert client.post(f"/api/v1/experiments/{queued}/rejudge", json={}, headers=env["other"]).status_code == 404
    resp = client.post(f"/api/v1/experiments/{queued}/rejudge", json={"baseline_experiment_id": "nope"},
                       headers=auth)
    assert resp.status_code == 422 and "baseline" in resp.text
    assert client.post(f"/api/v1/experiments/{queued}/rejudge", json={"name": ""}, headers=auth).status_code == 422
    with client.app.state.session_factory() as s:
        assert s.scalar(select(Experiment).where(Experiment.rejudged_from_experiment_id == queued)) is None


def test_rejudge_of_a_dataset_whose_items_are_gone_fails_cleanly(env):  # noqa: F811
    client, auth = env["client"], env["auth"]
    exp_id = _create(env).json()["id"]
    _drain(env)
    items = client.get(f"/api/v1/datasets/{env['dataset_id']}/items", headers=auth).json()["items"]
    resp = client.post(f"/api/v1/experiments/{exp_id}/rejudge", json={}, headers=auth)
    assert resp.status_code == 201
    for item in items[:1]:
        assert client.delete(f"/api/v1/datasets/{env['dataset_id']}/items/{item['id']}",
                             headers=auth).status_code == 204
    _drain(env)
    rejudged = _get(env, resp.json()["id"])
    assert rejudged["experiment"]["status"] == "done"
    assert {r["item_id"] for r in rejudged["results"]} == {i["id"] for i in items[1:]}
