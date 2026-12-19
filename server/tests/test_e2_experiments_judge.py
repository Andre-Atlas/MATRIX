"""E2 (AND-57): judge provenance, no mixed averages, not_evaluated and judge time budgets in experiments."""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest
from fake_ollama import DEFAULT_JUDGE_MODEL, serve_fake_ollama
from manual_clock import ManualClock
from sqlalchemy import select
from test_experiments import (  # noqa: F401  (db_url and env are fixtures)
    _create,
    _drain,
    _get,
    _run,
    _variants,
    db_url,
    env,
)

from matrix_server.evals import runner as eval_runner
from matrix_server.evals.budget import use_clock
from matrix_server.storage.models import AuditLog, ExperimentResult
from matrix_server.workers.context import JobContext, JobLost, current_job

FAITH = [{"type": "faithfulness"}, {"type": "contains"}]
ONE_VARIANT = {"inline": {"template": "Answer briefly: {{question}}", "type": "text"}}


def _one_variant():
    return _variants(prompts=ONE_VARIANT, models=("model-a",))


def _good_judge(fake):
    fake.default_reply = '{"statements": ["a"], "verdict": 1, "reason": "ok"}'


@pytest.fixture
def fake(env, monkeypatch):  # noqa: F811
    with serve_fake_ollama(monkeypatch) as state:
        yield state


def test_heuristic_results_carry_simulated_provenance(env):  # noqa: F811
    body = _run(env, variants=_one_variant(), metrics=FAITH)
    score = body["results"][0]["scores"]["faithfulness"]
    assert score["judge_kind"] == "heuristic" and score["judge_model"] is None and score["simulated"] is True
    assert score["details"]["judge"] == "heuristic"  # existing field kept (statements next to it, E3)
    assert "judge_kind" not in body["results"][0]["scores"]["contains"]  # not judged
    (summary,) = [v for k, v in body["summary"].items() if k != "_meta"]
    assert summary["faithfulness"]["simulated"] is True and summary["faithfulness"]["judge_kind"] == "heuristic"
    assert "simulated" not in summary["contains"]
    meta = body["summary"]["_meta"]
    assert meta["judge"] == meta["judge_kind"] == "heuristic" and meta["simulated"] is True
    assert body["experiment"]["judge_kind"] == "heuristic" and body["experiment"]["simulated"] is True
    listed = env["client"].get("/api/v1/experiments", headers=env["auth"]).json()["items"][0]
    assert listed["judge_kind"] == "heuristic" and listed["simulated"] is True


def test_llm_results_name_the_model_and_are_not_simulated(env, fake):  # noqa: F811
    _good_judge(fake)
    body = _run(env, variants=_one_variant(), metrics=FAITH)
    with env["client"].app.state.session_factory() as s:  # J3: one audit row for the run's judge calls
        (row,) = s.scalars(select(AuditLog).where(AuditLog.action == "judge.calls")).all()
    assert row.target == f"experiment:{body['experiment']['id']}" and row.detail["calls"] == len(fake.chats())
    score = body["results"][0]["scores"]["faithfulness"]
    assert score["value"] == 1.0 and score["judge_kind"] == "llm" and score["simulated"] is False
    assert score["judge_model"] == DEFAULT_JUDGE_MODEL
    assert body["experiment"]["judge_model"] == DEFAULT_JUDGE_MODEL and body["experiment"]["simulated"] is False


@pytest.mark.parametrize("reply", ["not json", "", '{"statements": []}'])
def test_unusable_judge_output_is_counted_as_not_evaluated(env, fake, reply):  # noqa: F811
    fake.default_reply = reply
    body = _run(env, variants=_one_variant(), metrics=FAITH)
    for row in body["results"]:
        score = row["scores"]["faithfulness"]
        assert score["value"] is None and score["passed"] is None and score["not_evaluated"] is True
        assert score["judge_kind"] == "llm" and score["simulated"] is False
    (summary,) = [v for k, v in body["summary"].items() if k != "_meta"]
    assert summary["faithfulness"]["mean"] is None and summary["faithfulness"]["pass_rate"] is None
    assert summary["faithfulness"]["not_evaluated"] == 2
    assert body["summary"]["_meta"]["not_evaluated"] == 2


def test_summary_never_mixes_real_and_simulated():
    def row(value, simulated):
        return SimpleNamespace(variant="v", scores={"faithfulness": {
            "value": value, "passed": value >= 0.7, "judge_kind": "heuristic" if simulated else "llm",
            "judge_model": None if simulated else "m", "simulated": simulated}})

    out = eval_runner.summarize([row(0.2, False), row(1.0, True), row(1.0, True)], ["faithfulness"])
    entry = out["v"]["faithfulness"]
    assert entry["mean"] == pytest.approx(0.2) and entry["pass_rate"] == 0.0
    assert entry["simulated"] is False and entry["judge_model"] == "m"
    assert entry["simulated_excluded"] == 2
    only = eval_runner.summarize([row(1.0, True)], ["faithfulness"])["v"]["faithfulness"]
    assert only["mean"] == 1.0 and only["simulated"] is True and "simulated_excluded" not in only


def test_legacy_heuristic_cells_are_simulated():
    legacy = {"value": 1.0, "passed": True, "details": {"judge": "heuristic"}}
    out = eval_runner.summarize([SimpleNamespace(variant="v", scores={"f": legacy})], ["f"])
    assert out["v"]["f"]["simulated"] is True
    assert eval_runner.with_provenance({"f": legacy})["f"]["simulated"] is True


def test_regressions_do_not_compare_real_with_simulated_but_report_not_evaluated():
    def row(item, value, simulated, **extra):
        score = {"value": value, "passed": None if value is None else value >= 0.7, "simulated": simulated,
                 "judge_kind": "heuristic" if simulated else "llm", **extra}
        return SimpleNamespace(item_id=item, variant="v", scores={"f": score}, output="o", error=None)

    base = [row("1", 1.0, True), row("2", 1.0, False)]
    current = [row("1", 0.0, False), row("2", None, False, not_evaluated=True)]
    regressions = eval_runner.find_regressions(base, current)
    assert [(r["item_id"], r.get("not_evaluated")) for r in regressions] == [("2", True)]
    assert [r["item_id"] for r in eval_runner.find_incomparable(base, current)] == ["1"]


def test_slow_judge_is_cut_by_the_cell_budget(env, fake, monkeypatch):  # noqa: F811
    _good_judge(fake)
    # A minute late: had the budget not cut the call, the good reply would come back and be scored. So the
    # outcome alone shows the cut, with no assertion on how long the run took (audit T-16).
    fake.delay_s = 60.0
    monkeypatch.setenv("MATRIX_JUDGE_CELL_TIMEOUT_S", "0.3")
    body = _run(env, variants=_one_variant(), metrics=FAITH)
    for row in body["results"]:
        score = row["scores"]["faithfulness"]
        assert score["value"] is None and score["not_evaluated"] is True
        assert "time budget" in score["reason"]
        assert row["scores"]["contains"]["value"] is not None
    assert body["experiment"]["status"] == "done"


def test_the_cell_budget_runs_on_the_budget_clock(env, fake, monkeypatch):  # noqa: F811
    """No real waiting: each judge call moves an injected clock past the cell budget, so the next call of
    the same cell is never made and the metric is `not_evaluated` (audit T-16)."""
    _good_judge(fake)
    monkeypatch.setenv("MATRIX_EXPERIMENT_CONCURRENCY", "1")
    monkeypatch.setenv("MATRIX_JUDGE_CELL_TIMEOUT_S", "100")
    clock = ManualClock()
    fake.on_chat = lambda: clock.advance(101)
    with use_clock(clock):
        body = _run(env, variants=_one_variant(), metrics=FAITH)
    assert len(fake.chats()) == len(body["results"])  # one call per cell, then the budget was spent
    for row in body["results"]:
        score = row["scores"]["faithfulness"]
        assert score["value"] is None and score["not_evaluated"] is True
        assert "time budget" in score["reason"]
    assert body["experiment"]["status"] == "done"


def test_job_budget_stops_judge_calls(env, fake, monkeypatch):  # noqa: F811
    _good_judge(fake)
    monkeypatch.setenv("MATRIX_JUDGE_JOB_TIMEOUT_S", "0.000001")
    body = _run(env, variants=_one_variant(), metrics=FAITH)
    assert fake.chats() == []
    assert body["summary"]["_meta"]["not_evaluated"] == 2


def test_lost_lease_stops_the_judge(env, fake, monkeypatch):  # noqa: F811
    _good_judge(fake)
    monkeypatch.setenv("MATRIX_EXPERIMENT_CONCURRENCY", "1")
    lost = threading.Event()
    fake.on_chat = lost.set  # the lease is lost during the first judge call
    resp = _create(env, variants=_one_variant(), metrics=FAITH)
    factory = env["client"].app.state.session_factory
    token = current_job.set(JobContext(job_id="j", worker_id="w", lost=lost))
    try:
        with factory() as s:
            from matrix_server.storage.models import Experiment

            with pytest.raises(JobLost):
                eval_runner.run_experiment(s, s.get(Experiment, resp.json()["id"]))
    finally:
        current_job.reset(token)
    assert len(fake.chats()) == 1
    with factory() as s:
        assert list(s.scalars(select(ExperimentResult))) == []


def test_the_judge_budget_counts_down_on_an_injected_clock():
    """The budget arithmetic, on a clock that only moves when told (audit T-16)."""
    from matrix_server.evals import budget

    clock = ManualClock()
    with use_clock(clock):
        assert budget.monotonic() == clock.now
        with budget.judge_budget(0.3):
            assert budget.call_timeout(10.0) == pytest.approx(0.3)  # shortened to the time left
            assert budget.call_timeout(0.1) == pytest.approx(0.1)  # never lengthened
            clock.advance(0.2)
            assert budget.call_timeout(10.0) == pytest.approx(0.1) and not budget.expired()
            budget.check_budget()
            clock.advance(0.1)
            assert budget.expired()
            assert budget.call_timeout(10.0) == budget._MIN_CALL_TIMEOUT_S
            with pytest.raises(budget.JudgeTimeout):
                budget.check_budget()
        with budget.judge_budget(5.0, deadline=clock.now + 1.0):  # the job deadline comes first
            assert budget.call_timeout(10.0) == pytest.approx(1.0)
        with budget.judge_budget(1.0, deadline=clock.now + 5.0):  # the cell budget comes first
            assert budget.call_timeout(10.0) == pytest.approx(1.0)
        cancel = threading.Event()
        with budget.judge_budget(None, cancel=cancel):
            assert budget.call_timeout(7.0) == 7.0 and not budget.expired()
            cancel.set()
            with pytest.raises(budget.JudgeCancelled):
                budget.check_budget()
        assert budget.call_timeout(7.0) == 7.0  # no budget outside the block
    assert budget.monotonic() != clock.now  # the real clock is back


def test_regressions_do_not_compare_two_judge_models():
    """Z1 do ciclo 6 (J-M4): a baseline judged by qwen2.5:1.5b and a run judged by qwen2.5:7b (ADR-020)."""
    def row(item, value, model, **extra):
        score = {"value": value, "passed": None if value is None else value >= 0.7, "simulated": False,
                 "judge_kind": "llm", "judge_model": model, **extra}
        return SimpleNamespace(item_id=item, variant="v", scores={"f": score}, output="o", error=None)

    base = [row("1", 1.0, "qwen2.5:1.5b"), row("2", 1.0, "qwen2.5:7b"), row("3", 1.0, None),
            row("4", 1.0, "qwen2.5:1.5b")]
    current = [row("1", 0.2, "qwen2.5:7b"), row("2", 0.2, "qwen2.5:7b"), row("3", 0.2, "qwen2.5:7b"),
               row("4", None, "qwen2.5:7b", not_evaluated=True)]
    regressions = eval_runner.find_regressions(base, current)
    assert sorted((r["item_id"], bool(r.get("not_evaluated"))) for r in regressions) == [
        ("2", False), ("3", False), ("4", True)
    ]
    incomparable = eval_runner.find_incomparable(base, current)
    assert [(c["item_id"], c["reason"]) for c in incomparable] == [("1", "judge_model")]
