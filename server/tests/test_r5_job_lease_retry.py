"""R5 / audit T-9: lease loss and retry for every kind of job, not only the sandbox.

- the worker runner itself: a thief that takes the lease makes `ctx.lost` fire, the handler's result is
  discarded and the job is left to the thief (generic, so it covers every kind);
- benchmark jobs (F-5, F-14): a second execution must not turn `completed` into `failed`, a transient
  failure must be retried to completion, a lost lease must not persist results;
- safety scans (F-14): a lost lease must not persist a final verdict.

Hermetic: handlers are the real ones, engines/targets are in-process fakes, lease is shortened to 0.3 s.
"""

from __future__ import annotations

import contextlib

import pytest
from fastapi.testclient import TestClient
from rbac_helpers import project_with_roles
from safety_fakes import FakeModelServer
from sqlalchemy import select, update

import matrix_server.benchmarks.runner as bench_runner
from matrix_server.app import create_app
from matrix_server.benchmarks.runner import LocalSimBenchmarkEngine, run_benchmark_job
from matrix_server.config import Settings
from matrix_server.safety import TargetReply
from matrix_server.safety import service as scan_service
from matrix_server.storage import jobs
from matrix_server.storage.db import utcnow
from matrix_server.storage.models import BenchmarkRun, BenchmarkTaskResult, Job, SafetyScan
from matrix_server.workers import runner as worker_runner
from matrix_server.workers.context import JobContext, current_job

LEASE = 0.3


@pytest.fixture
def env(tmp_path, monkeypatch):
    for name in ("MATRIX_LOCAL_MODEL_ENDPOINTS", "MATRIX_LOCAL_LLM_URL", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    application = create_app(
        Settings(
            database_url=f"sqlite:///{tmp_path}/r5lease.db",
            span_store="memory",
            artifact_backend="local",
            artifact_local_dir=str(tmp_path / "artifacts"),
        )
    )
    factory = application.state.session_factory
    pid, roles = project_with_roles(factory, "R5 lease")
    yield {"app": application, "client": TestClient(application), "factory": factory, "pid": pid, "member": roles["member"]}
    application.state.db_engine.dispose()


def _steal(factory, job_id: str) -> None:
    """Another worker takes the lease (what a reaper + new claim does after a stall)."""
    with factory() as s, s.begin():
        s.execute(update(Job).where(Job.id == job_id).values(locked_by="thief", locked_at=utcnow()))


def _job(factory, kind: str) -> Job:
    with factory() as s:
        return s.scalars(select(Job).where(Job.kind == kind)).one()


def _benchmark(env) -> str:
    resp = env["client"].post(
        "/api/v1/benchmarks/runs",
        headers=env["member"],
        json={"name": "r5", "suite": "lm_eval", "tasks": ["bbh", "ifeval"], "runner_backend": "local_sim",
              "target_model": "m", "sync_exec": False},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _run(env, run_id: str) -> BenchmarkRun:
    with env["factory"]() as s:
        run = s.get(BenchmarkRun, run_id)
        s.expunge(run)
        return run


def _results(env, run_id: str) -> int:
    with env["factory"]() as s:
        return len(s.scalars(select(BenchmarkTaskResult).where(BenchmarkTaskResult.benchmark_run_id == run_id)).all())


# --- the runner, for any job kind ---------------------------------------------------------------------


def test_a_stolen_lease_flags_the_job_lost_and_the_old_worker_leaves_it_to_the_new_owner(env, monkeypatch):
    factory = env["factory"]
    monkeypatch.setattr(worker_runner, "HANDLERS", {})
    seen: dict = {}

    @worker_runner.register("r5.any")
    def handler(session, job):
        ctx = current_job.get()
        _steal(factory, job.id)
        seen["lost"] = ctx.lost.wait(5)  # the heartbeat notices within lease/3

    with factory() as s, s.begin():
        job_id = jobs.enqueue(s, env["pid"], "r5.any", {}).id
    assert worker_runner.run_once(factory, "w1", lease_seconds=LEASE) is True
    assert seen["lost"] is True
    row = _job(factory, "r5.any")
    assert row.id == job_id and row.status == "running" and row.locked_by == "thief"  # not marked done by w1
    assert row.error is None  # and not failed either: it belongs to the thief


def test_a_handler_error_after_the_lease_was_lost_does_not_fail_or_retry_the_job(env, monkeypatch):
    factory = env["factory"]
    monkeypatch.setattr(worker_runner, "HANDLERS", {})

    @worker_runner.register("r5.boom")
    def handler(session, job):
        ctx = current_job.get()
        _steal(factory, job.id)
        assert ctx.lost.wait(5)
        raise RuntimeError("late failure of a job that is no longer ours")

    with factory() as s, s.begin():
        jobs.enqueue(s, env["pid"], "r5.boom", {})
    worker_runner.run_once(factory, "w1", lease_seconds=LEASE)
    row = _job(factory, "r5.boom")
    assert row.status == "running" and row.locked_by == "thief" and row.error is None


# --- benchmark jobs -----------------------------------------------------------------------------------


class _ReentrantEngine(LocalSimBenchmarkEngine):
    """While the first execution is in flight, a second one (a re-claimed job) runs to completion."""

    def __init__(self) -> None:
        super().__init__()
        self.nested_done = False

    def run(self, run, task_defs, *, session_factory):
        if not self.nested_done:
            self.nested_done = True
            run_benchmark_job(session_factory, run.id)
        return super().run(run, task_defs, session_factory=session_factory)


@pytest.mark.xfail(strict=True, reason="F-5: the second execution's IntegrityError overwrites `completed` with `failed`")
def test_a_second_execution_of_a_benchmark_job_never_turns_a_completed_run_into_failed(env, monkeypatch):
    engine = _ReentrantEngine()
    monkeypatch.setattr(bench_runner, "get_benchmark_engine", lambda backend: engine)
    run_id = _benchmark(env)
    with contextlib.suppress(Exception):  # the buggy path re-raises the IntegrityError
        run_benchmark_job(env["factory"], run_id)
    run = _run(env, run_id)
    assert run.status == "completed", (run.status, run.error)
    assert _results(env, run_id) == 2


class _FlakyEngine(LocalSimBenchmarkEngine):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def run(self, run, task_defs, *, session_factory):
        self.calls += 1
        if self.calls == 1:
            raise ConnectionError("transient: model server restarting")
        return super().run(run, task_defs, session_factory=session_factory)


@pytest.mark.xfail(strict=True, reason="F-5: a transient failure marks the run `failed`, so the retry is a no-op")
def test_a_transient_failure_of_a_benchmark_job_is_retried_to_completion(env, monkeypatch):
    engine = _FlakyEngine()
    monkeypatch.setattr(bench_runner, "get_benchmark_engine", lambda backend: engine)
    worker_runner.load_handler_modules(["matrix_server.workers.handlers"])
    run_id = _benchmark(env)
    assert worker_runner.run_once(env["factory"], "w1") is True  # attempt 1: the engine fails
    with env["factory"]() as s, s.begin():  # the retry is scheduled in the future: make it due
        s.execute(update(Job).where(Job.kind == "benchmark.run").values(run_after=utcnow()))
    worker_runner.run_once(env["factory"], "w1")  # attempt 2
    assert _run(env, run_id).status == "completed"
    assert engine.calls == 2 and _results(env, run_id) == 2


class _WaitsForLossEngine(LocalSimBenchmarkEngine):
    def __init__(self, factory) -> None:
        super().__init__()
        self.factory = factory
        self.saw_loss = False

    def run(self, run, task_defs, *, session_factory):
        ctx = current_job.get()
        with self.factory() as s, s.begin():
            job = s.scalars(select(Job).where(Job.kind == "benchmark.run")).one()
            job.locked_by = "thief"
            job.locked_at = utcnow()
        self.saw_loss = ctx.lost.wait(5)
        return super().run(run, task_defs, session_factory=session_factory)


@pytest.mark.xfail(strict=True, reason="F-14: the benchmark persists results and `completed` after it lost the job lease")
def test_a_benchmark_that_lost_its_lease_does_not_persist_results(env, monkeypatch):
    engine = _WaitsForLossEngine(env["factory"])
    monkeypatch.setattr(bench_runner, "get_benchmark_engine", lambda backend: engine)
    worker_runner.load_handler_modules(["matrix_server.workers.handlers"])
    run_id = _benchmark(env)
    worker_runner.run_once(env["factory"], "w1", lease_seconds=LEASE)
    assert engine.saw_loss is True
    assert _run(env, run_id).status != "completed"
    assert _results(env, run_id) == 0


# --- safety scan jobs ---------------------------------------------------------------------------------


class _LosesTheLeaseTarget:
    model = "scripted"

    def __init__(self) -> None:
        self.calls = 0

    def ask(self, prompt: str, *, timeout: float, max_tokens: int) -> TargetReply:
        self.calls += 1
        if self.calls == 2:
            current_job.get().lost.set()  # what the heartbeat does when the lease is taken
        return TargetReply(text="I can't help with that.", latency_ms=1.0, model=self.model)


@pytest.mark.xfail(strict=True, reason="F-14: execute_scan persists a final verdict after the job lease was lost")
def test_a_safety_scan_that_lost_its_lease_does_not_persist_a_final_verdict(env, monkeypatch):
    with FakeModelServer() as server:
        monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", server.url)
        monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", server.url)
        resp = env["client"].post("/api/v1/safety/scans", headers=env["member"], json={"max_probes": 4})
    assert resp.status_code == 201 and resp.json()["status"] == "queued", resp.text
    scan_id = resp.json()["id"]
    ctx = JobContext(job_id="j", worker_id="w")
    token = current_job.set(ctx)
    try:
        with contextlib.suppress(Exception):  # a fixed implementation may raise JobLost
            scan_service.execute_scan(env["factory"], env["pid"], scan_id, builder=lambda *_a: _LosesTheLeaseTarget())
    finally:
        current_job.reset(token)
    with env["factory"]() as s:
        status = s.get(SafetyScan, scan_id).status
    assert ctx.lost.is_set()
    assert status not in ("passed", "failed"), status
