"""R5 / audit T-12: the aggregates users read first.

- benchmarks: `summary_metrics.mean_primary_score` (F-7) and the real/simulated task split;
- sandboxes: `pass_rate` of a run that stopped before its planned tasks (F-8).
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from rbac_helpers import project_with_roles

import matrix_server.benchmarks.runner as bench_runner
import matrix_server.sandboxes.runner as sandbox_runner
from matrix_server.app import create_app
from matrix_server.artifacts import build_artifact_store
from matrix_server.benchmarks.runner import LocalSimBenchmarkEngine, run_benchmark_job
from matrix_server.config import Settings
from matrix_server.storage.models import BenchmarkRun, SandboxRun


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("MATRIX_ENV", "test")
    application = create_app(
        Settings(
            database_url=f"sqlite:///{tmp_path}/r5agg.db",
            span_store="memory",
            artifact_backend="local",
            artifact_local_dir=str(tmp_path / "artifacts"),
        )
    )
    factory = application.state.session_factory
    pid, roles = project_with_roles(factory, "R5 aggregates")
    yield {"app": application, "client": TestClient(application), "factory": factory, "pid": pid, "member": roles["member"]}
    application.state.db_engine.dispose()


class _ScoredEngine(LocalSimBenchmarkEngine):
    """local_sim rows with chosen primary scores and real/simulated flags, in task order."""

    def __init__(self, scores: list[float], simulated: list[bool]) -> None:
        super().__init__()
        self.scores, self.flags = scores, simulated

    def run(self, run, task_defs, *, session_factory):
        rows = super().run(run, task_defs, session_factory=session_factory)
        for row, score, sim in zip(rows, self.scores, self.flags, strict=True):
            row.primary_score, row.simulated = score, sim
            row.metrics = {row.primary_metric: score}
        return rows


def _benchmark_summary(env, monkeypatch, engine, tasks: list[str]) -> tuple[dict, bool]:
    monkeypatch.setattr(bench_runner, "get_benchmark_engine", lambda backend: engine)
    resp = env["client"].post(
        "/api/v1/benchmarks/runs",
        headers=env["member"],
        json={"name": "r5", "suite": "lm_eval", "tasks": tasks, "runner_backend": "local_sim", "target_model": "m",
              "sync_exec": False},
    )
    assert resp.status_code == 201, resp.text
    run_id = resp.json()["id"]
    run_benchmark_job(env["factory"], run_id)
    with env["factory"]() as s:
        run = s.get(BenchmarkRun, run_id)
        assert run.status == "completed", (run.status, run.error)
        return run.summary_metrics, run.simulated


def test_mean_primary_score_is_the_rounded_mean_of_the_task_scores(env, monkeypatch):
    engine = _ScoredEngine([0.5, 0.75, 0.9], [True, True, True])
    summary, simulated = _benchmark_summary(env, monkeypatch, engine, ["bbh", "ifeval", "gsm8k"])
    assert summary["mean_primary_score"] == pytest.approx(0.7167, abs=1e-4)
    assert summary["total_tasks"] == 3
    assert summary["tasks"] == {"bbh": 0.5, "ifeval": 0.75, "gsm8k": 0.9}
    assert simulated is True and summary["real_tasks"] == [] and summary["simulated_tasks"] == ["bbh", "gsm8k", "ifeval"]


def test_a_mixed_run_is_simulated_and_lists_which_tasks_are_real(env, monkeypatch):
    engine = _ScoredEngine([0.5, 0.75], [False, True])
    summary, simulated = _benchmark_summary(env, monkeypatch, engine, ["bbh", "ifeval"])
    assert simulated is True  # one simulated task makes the run simulated
    assert summary["real_tasks"] == ["bbh"] and summary["simulated_tasks"] == ["ifeval"]


@pytest.mark.xfail(strict=True, reason="F-7: mean_primary_score averages real and simulated (hash) task scores")
def test_mean_primary_score_does_not_blend_real_and_simulated_tasks(env, monkeypatch):
    engine = _ScoredEngine([0.5, 0.99], [False, True])  # one real score, one made-up one
    summary, _ = _benchmark_summary(env, monkeypatch, engine, ["bbh", "ifeval"])
    assert summary["mean_primary_score"] in (0.5, None)


# --- sandbox pass_rate of an interrupted run ----------------------------------------------------------


def _store(env):
    return build_artifact_store(env["app"].state.settings)  # under tmp_path, never ./artifacts of the checkout


def _three_task_run(env) -> str:
    steps = [{"tool_name": "file_edit", "tool_args": {"path": "output.json", "content": "{}"}}]
    resp = env["client"].post(
        "/api/v1/sandboxes/runs",
        headers=env["member"],
        json={
            "name": "r5-partial",
            "runner_backend": "fake",
            "solver_config": {"tasks": [{"task_key": f"t{i}", "steps": steps} for i in range(3)]},
            "scorer_config": {"name": "file_exists", "files": ["output.json"]},
            "sync_exec": False,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _interrupt_on_second_task(monkeypatch):
    real = sandbox_runner.run_solver
    calls = []

    def flaky(**kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("worker died mid-run")
        return real(**kwargs)

    monkeypatch.setattr(sandbox_runner, "run_solver", flaky)


def _run_row(env, run_id) -> SandboxRun:
    with env["factory"]() as s:
        row = s.get(SandboxRun, run_id)
        s.expunge(row)
        return row


def test_an_interrupted_sandbox_run_is_failed_and_counts_only_the_tasks_that_ran(env, monkeypatch):
    _interrupt_on_second_task(monkeypatch)
    run_id = _three_task_run(env)
    sandbox_runner.run_sandbox_job(env["factory"], run_id, artifact_store=_store(env))
    row = _run_row(env, run_id)
    assert row.status == "failed" and "worker died" in (row.error or "")
    assert (row.total_tasks, row.passed_tasks) == (1, 1)


@pytest.mark.xfail(strict=True, reason="F-8: pass_rate divides by the transcripts received, so 1 of 3 planned tasks reads 1.0")
def test_pass_rate_of_an_interrupted_sandbox_run_is_not_a_full_score(env, monkeypatch):
    _interrupt_on_second_task(monkeypatch)
    run_id = _three_task_run(env)
    sandbox_runner.run_sandbox_job(env["factory"], run_id, artifact_store=_store(env))
    row = _run_row(env, run_id)
    assert row.pass_rate is None or row.pass_rate <= 1 / 3 + 1e-9
