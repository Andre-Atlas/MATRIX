"""R1 (cycle 4): queues and fairness.

- R-1 residual (a-c): the local model gate has a bounded wait that ends in 429, a per-project cap that
  keeps one project from taking every slot, and the vector routes go through the same gate as the
  gateway;
- S-2: the job claim alternates between projects, also with a single serial worker, and the routes
  that start work refuse a job past the per-project quota (429);
- P-7: the worker runs N slots plus a system slot, so a long job does not hold back the reaper or
  webhooks, and no job ever runs twice.
"""

from __future__ import annotations

import asyncio
import os
import threading
from types import SimpleNamespace

import anyio
import pytest
from fastapi.testclient import TestClient
from manual_clock import ManualClock, WorkerPasses, until
from rbac_helpers import project_with_roles
from sqlalchemy import select

from matrix_server.app import create_app
from matrix_server.config import Settings
from matrix_server.gateway import ollama
from matrix_server.gateway.local_gate import LocalModelGate, LocalModelGateSettings
from matrix_server.gateway.ollama import OllamaProvider
from matrix_server.gateway.router import ProviderBusyError
from matrix_server.storage import jobs
from matrix_server.storage.db import Base, init_db, make_engine, make_session_factory
from matrix_server.storage.models import Job
from matrix_server.workers import runner

PG_URL = os.environ.get("MATRIX_TEST_DATABASE_URL")


def _gate(clock: ManualClock | None = None, **kw) -> LocalModelGate:
    """A gate whose wait deadline runs on `clock` (a fresh manual clock by default): nothing here waits
    on the real clock (audit T-16)."""
    return LocalModelGate(LocalModelGateSettings(**kw), fail_after=(clock or ManualClock()).fail_after)


# --------------------------------------------------------------------------- local model gate (R-1)


def test_one_project_cannot_take_every_local_model_slot():
    started: list[str] = []
    release = threading.Event()

    def call(project: str) -> str:
        started.append(project)
        release.wait(5)
        return project

    async def scenario() -> list[str]:
        gate = _gate(concurrency=2, per_project=1, queue_seconds=5)
        tasks = [asyncio.create_task(gate.call("noisy", call, "noisy")) for _ in range(3)]
        await until(lambda: started == ["noisy"] and gate.waiting == 2, "one noisy call running, two waiting")
        victim = asyncio.create_task(gate.call("victim", call, "victim"))
        await until(lambda: "victim" in started, "the victim got the free slot")
        snapshot = list(started)
        release.set()
        await asyncio.gather(*tasks, victim)
        return snapshot

    snapshot = asyncio.run(scenario())
    assert snapshot == ["noisy", "victim"], snapshot


def test_waiting_for_a_local_model_slot_has_a_deadline():
    release = threading.Event()
    clock = ManualClock()

    async def scenario() -> None:
        gate = _gate(clock, concurrency=1, per_project=1, queue_seconds=0.2)
        holder = asyncio.create_task(gate.call("p", release.wait, 5))
        await until(lambda: gate.running == 1, "the holder took the only slot")
        waiter = asyncio.create_task(gate.call("q", lambda: None))
        await until(lambda: gate.waiting == 1 and clock.pending == 1, "the second call waits")
        clock.advance(0.19)  # before the deadline: still waiting
        await asyncio.sleep(0)
        assert not waiter.done() and gate.waiting == 1
        clock.advance(0.01)  # the deadline: busy, and the queue is empty again
        await until(waiter.done, "the waiter gave up at its deadline")
        with pytest.raises(ProviderBusyError) as info:
            await waiter
        assert info.value.status_code == 429 and info.value.retry_after >= 1
        assert not info.value.trips_circuit_breaker
        assert gate.waiting == 0 and clock.pending == 0
        release.set()
        await holder
        assert await gate.call("q", lambda: "ok") == "ok"  # the slot came back

    asyncio.run(scenario())


@pytest.mark.parametrize("settings", [{"queue_seconds": 0}, {"queue_seconds": 5, "max_waiting": 0}])
def test_a_full_gate_answers_busy_at_once_when_waiting_is_off_or_the_queue_is_full(settings):
    release = threading.Event()
    clock = ManualClock()

    async def scenario() -> None:
        gate = _gate(clock, concurrency=1, **settings)
        holder = asyncio.create_task(gate.call("p", release.wait, 5))
        await until(lambda: gate.running == 1, "the holder took the only slot")
        with pytest.raises(ProviderBusyError):
            await gate.call("p", lambda: None)
        assert clock.entered == 0 and gate.waiting == 0  # refused without ever waiting
        release.set()
        await holder

    asyncio.run(scenario())


def test_the_per_project_queues_are_dropped_once_idle():
    async def scenario() -> LocalModelGate:
        gate = _gate(concurrency=4, per_project=2)
        await asyncio.gather(*(gate.call(f"p{i % 3}", lambda: None) for i in range(12)))
        return gate

    gate = asyncio.run(scenario())
    assert gate._projects == {} and gate.running == 0 and gate.waiting == 0


def test_one_project_cannot_fill_the_whole_waiting_queue():
    release = threading.Event()

    async def scenario():
        gate = _gate(concurrency=2, per_project=1, queue_seconds=5, max_waiting=8)
        assert gate.max_waiting_per_project == 2
        holders = [asyncio.create_task(gate.call(p, release.wait, 5)) for p in ("noisy", "other")]
        await until(lambda: gate.running == 2, "both slots taken")
        waiters = [asyncio.create_task(gate.call("noisy", lambda: None)) for _ in range(2)]
        await until(lambda: gate.waiting == 2, "two noisy calls waiting")
        with pytest.raises(ProviderBusyError):  # noisy already has 2 waiting
            await gate.call("noisy", lambda: None)
        victim = asyncio.create_task(gate.call("victim", lambda: "ok"))  # still has room to wait
        await until(lambda: gate.waiting == 3, "the victim waits too")
        assert not victim.done()
        release.set()
        await asyncio.gather(*holders, *waiters)
        return await victim

    assert asyncio.run(scenario()) == "ok"


@pytest.mark.parametrize(("concurrency", "per_project", "expected"), [(8, 8, 7), (8, 4, 4), (2, 5, 1), (1, 4, 1)])
def test_a_project_never_gets_every_slot_when_there_is_more_than_one(concurrency, per_project, expected):
    assert _gate(concurrency=concurrency, per_project=per_project).per_project == expected


def test_a_lane_cap_limits_a_project_inside_its_own_cap():
    release, started = threading.Event(), []

    def call(tag):
        started.append(tag)
        release.wait(5)

    async def scenario():
        gate = _gate(concurrency=4, per_project=3, queue_seconds=0)
        first = asyncio.create_task(gate.call("p", call, "v1", lane="vectors", lane_cap=1))
        await until(lambda: started == ["v1"], "the first vector call runs")
        with pytest.raises(ProviderBusyError):  # the lane is full for this project
            await gate.call("p", call, "v2", lane="vectors", lane_cap=1)
        other = asyncio.create_task(gate.call("q", call, "q-v", lane="vectors", lane_cap=1))
        chat = asyncio.create_task(gate.call("p", call, "chat"))  # the project's other calls still run
        await until(lambda: len(started) == 3, "the other project's vector call and the chat run")
        snapshot = sorted(started)
        release.set()
        await asyncio.gather(first, other, chat)
        assert gate._projects == {}
        return snapshot

    assert asyncio.run(scenario()) == ["chat", "q-v", "v1"]


def test_the_default_gate_waits_on_the_event_loop_clock():
    assert LocalModelGate()._fail_after is anyio.fail_after


def test_every_loop_gets_exactly_one_gate_even_under_concurrent_first_use():
    from matrix_server.gateway import local_gate

    async def get():
        return local_gate.local_model_gate()

    async def scenario():
        results = await asyncio.gather(*(asyncio.to_thread(lambda: None) for _ in range(2)))
        assert results == [None, None]
        return {id(await get()) for _ in range(5)}

    assert len(asyncio.run(scenario())) == 1
    assert hasattr(local_gate, "_GATES_LOCK")


@pytest.fixture
def local_app(monkeypatch, tmp_path):
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "MATRIX_LOCAL_CHAT_MODEL", "MATRIX_GATEWAY_LOCAL_MODELS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", "http://127.0.0.1:9")
    monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_CONCURRENCY", "1")
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_QUEUE_SECONDS", "0")
    application = create_app(
        Settings(database_url=f"sqlite:///{tmp_path}/r1.db", span_store="memory", artifact_local_dir=str(tmp_path / "a"))
    )
    _pid, heads = project_with_roles(application.state.session_factory, "R1 gate")
    yield application, heads
    application.state.db_engine.dispose()


def _hold_the_gate_with_a_projection(monkeypatch, client, headers):
    """Start a `/vectors/projection` whose body blocks; returns (release event, thread, result)."""
    entered, release, result = threading.Event(), threading.Event(), {}
    real = __import__("matrix_server.api.vectors", fromlist=["_vector_projection"])

    def blocking_projection(*args):
        entered.set()
        release.wait(10)
        return real_projection(*args)

    real_projection = real._vector_projection
    monkeypatch.setattr(real, "_vector_projection", blocking_projection)

    def go() -> None:
        result["resp"] = client.get("/api/v1/vectors/projection", headers=headers)

    t = threading.Thread(target=go)
    t.start()
    assert entered.wait(5), "the projection never started"
    return release, t, result


def test_vector_routes_and_the_gateway_share_the_local_model_gate(monkeypatch, local_app):
    application, heads = local_app
    member = heads["member"]
    monkeypatch.setattr(OllamaProvider, "_post_sync", lambda *a: {"choices": [{"message": {"content": "x"}}]})
    with TestClient(application) as client:  # one event loop for every request, as in production
        release, t, result = _hold_the_gate_with_a_projection(monkeypatch, client, member)
        try:
            drift = client.get("/api/v1/vectors/drift", headers=member)
            chat = client.post(
                "/api/v1/gateway/chat/completions",
                headers=member,
                json={"model": "ollama/local", "messages": [{"role": "user", "content": "hi"}]},
            )
            emb = client.post("/api/v1/gateway/embeddings", headers=member, json={"model": "local", "input": ["a"]})
        finally:
            release.set()
            t.join(10)
        assert result["resp"].status_code == 200
        for resp in (drift, chat, emb):
            assert resp.status_code == 429, resp.text
            assert int(resp.headers["Retry-After"]) >= 1
            assert resp.json()["detail"]["code"] == "local_model_busy"
        # Free again: the gateway call goes through.
        ok = client.post(
            "/api/v1/gateway/chat/completions",
            headers=member,
            json={"model": "ollama/local", "messages": [{"role": "user", "content": "hi"}]},
        )
        assert ok.status_code == 200, ok.text


def test_vector_routes_skip_the_gate_without_a_local_model(monkeypatch, local_app):
    application, heads = local_app
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", "")
    with TestClient(application) as client:
        release, t, result = _hold_the_gate_with_a_projection(monkeypatch, client, heads["member"])
        try:
            drift = client.get("/api/v1/vectors/drift", headers=heads["member"])
        finally:
            release.set()
            t.join(10)
    assert drift.status_code == 200 and result["resp"].status_code == 200


def test_the_default_concurrency_is_still_exported():
    assert ollama.MAX_BLOCKING_MODEL_CALLS == LocalModelGateSettings().concurrency == 8


# --------------------------------------------------------------------------- job queue (S-2)


def _db_url(request, tmp_path) -> str:
    if request.param == "sqlite":
        return f"sqlite:///{tmp_path}/r1j.db"
    if not PG_URL:
        pytest.skip("MATRIX_TEST_DATABASE_URL not set")
    eng = make_engine(PG_URL)
    Base.metadata.drop_all(eng)
    eng.dispose()
    return PG_URL


@pytest.fixture(params=["sqlite", "postgres"])
def factory(request, tmp_path):
    eng = make_engine(_db_url(request, tmp_path))
    init_db(eng)
    yield make_session_factory(eng)
    if request.param == "postgres":
        Base.metadata.drop_all(eng)
    eng.dispose()


def _enqueue(factory, project: str, n: int, kind: str = "test.job") -> list[str]:
    with factory() as s, s.begin():
        return [jobs.enqueue(s, project, kind, {"i": i}).id for i in range(n)]


def test_a_serial_worker_alternates_between_projects(factory):
    _enqueue(factory, "noisy", 6)
    _enqueue(factory, "victim", 2)
    order = []
    while (job := jobs.claim(factory, "w")) is not None:
        order.append(job.project_id)
        assert jobs.complete(factory, job.id, "w")
    assert order[:4] == ["noisy", "victim", "noisy", "victim"], order
    assert sorted(order) == ["noisy"] * 6 + ["victim"] * 2


def test_within_a_project_jobs_still_run_oldest_first(factory):
    ids = _enqueue(factory, "p", 4)
    got = []
    while (job := jobs.claim(factory, "w")) is not None:
        got.append(job.id)
        jobs.complete(factory, job.id, "w")
    assert got == ids


def test_a_project_with_running_jobs_yields_to_one_without(factory):
    _enqueue(factory, "busy", 3)
    first = jobs.claim(factory, "w1")
    assert first.project_id == "busy"
    _enqueue(factory, "late", 1)
    assert jobs.claim(factory, "w2").project_id == "late"  # newer, but its project runs nothing


def test_the_open_jobs_quota_counts_queued_and_running_only(factory):
    _enqueue(factory, "p", 2, kind="benchmark.run")
    with factory() as s, s.begin(), pytest.raises(jobs.JobQuotaExceeded) as info:
        jobs.enqueue(s, "p", "sandbox.run", {}, quota=2)
    assert info.value.limit == 2 and info.value.open_jobs == 2
    job = jobs.claim(factory, "w")
    jobs.complete(factory, job.id, "w")
    with factory() as s, s.begin():
        jobs.enqueue(s, "p", "sandbox.run", {}, quota=2)  # one finished: room again
        jobs.enqueue(s, "other", "sandbox.run", {}, quota=1)  # quotas are per project
    with factory() as s:
        assert jobs.open_job_count(s, "p") == 2


def test_system_and_follow_up_jobs_do_not_count_against_the_quota(factory):
    # A backlog of online-eval scoring, webhook deliveries and purges must not lock the project out
    # of starting benchmarks, sandboxes, experiments, evaluations or scans (review H1).
    for kind in ("online_eval.score", "webhooks.deliver", "project.purge_spans", "runs.purge_metrics", "test.job"):
        _enqueue(factory, "p", 3, kind=kind)
    with factory() as s:
        assert jobs.open_job_count(s, "p") == 0
    with factory() as s, s.begin():
        for kind in sorted(jobs.QUOTA_KINDS):
            jobs.enqueue(s, "p", kind, {}, quota=len(jobs.QUOTA_KINDS))
    with factory() as s, s.begin(), pytest.raises(jobs.JobQuotaExceeded):
        jobs.enqueue(s, "p", "benchmark.run", {}, quota=len(jobs.QUOTA_KINDS))


def test_the_counted_kinds_are_the_routes_job_kinds():
    from matrix_server.safety.service import JOB_KIND as SCAN_KIND
    from matrix_server.workers.calibration_handlers import CALIBRATE_JOB
    from matrix_server.workers.drift_handlers import DRIFT_JOB
    from matrix_server.workers.synthetic_handlers import SYNTHETIC_JOB

    assert {"benchmark.run", "mlops.evaluate", "sandbox.run", "experiment.run", SCAN_KIND,
            CALIBRATE_JOB, SYNTHETIC_JOB, DRIFT_JOB, "benchmark.run.lm_eval",
            "mlops.evaluate.lm_eval"} == set(jobs.QUOTA_KINDS)


def test_routes_answer_429_past_the_open_jobs_quota(tmp_path):
    application = create_app(
        Settings(
            database_url=f"sqlite:///{tmp_path}/r1q.db",
            span_store="memory",
            artifact_local_dir=str(tmp_path / "a"),
            max_open_jobs_per_project=2,
        )
    )
    client = TestClient(application)
    pid, heads = project_with_roles(application.state.session_factory, "R1 quota")
    body = {"name": "q", "suite": "lm_eval", "tasks": ["gsm8k"], "runner_backend": "local_sim",
            "target_model": "m", "sync_exec": False}
    statuses = [client.post("/api/v1/benchmarks/runs", headers=heads["member"], json=body).status_code for _ in range(3)]
    assert statuses == [201, 201, 429]
    resp = client.post("/api/v1/benchmarks/runs", headers=heads["member"], json=body)
    assert resp.json()["detail"]["code"] == "job_quota_exceeded" and resp.headers["Retry-After"]
    with application.state.session_factory() as s:
        assert len(s.scalars(select(Job).where(Job.project_id == pid)).all()) == 2
        listing = client.get("/api/v1/benchmarks/runs", headers=heads["member"]).json()
    runs = listing if isinstance(listing, list) else next(v for v in listing.values() if isinstance(v, list))
    assert len(runs) == 2  # the refused request left no orphan run behind
    application.state.db_engine.dispose()


# --------------------------------------------------------------------------- worker slots (P-7)


def test_system_jobs_kinds_match_the_job_constants():
    from matrix_server.artifacts.service import GC_JOB_KIND
    from matrix_server.mlops.webhooks import WEBHOOK_DELIVER_JOB
    from matrix_server.rule_webhooks import RULE_WEBHOOK_JOB
    from matrix_server.runs.service import REAPER_KIND

    assert set(runner.SYSTEM_JOB_KINDS) == {REAPER_KIND, GC_JOB_KIND, WEBHOOK_DELIVER_JOB, RULE_WEBHOOK_JOB}


def _run_worker(factory, stop: threading.Event, **kw) -> threading.Thread:
    t = threading.Thread(
        target=runner.run_forever, args=(factory,), kwargs={"poll_interval": 0.02, "stop_event": stop, **kw}
    )
    t.start()
    return t


def _status(factory, job_id: str) -> str:
    with factory() as s:
        return s.get(Job, job_id).status


@pytest.fixture
def passes(monkeypatch) -> WorkerPasses:
    """Waits for worker passes instead of sleeping (W1, Z1-L5): see `manual_clock.WorkerPasses`."""
    tracker = WorkerPasses()
    monkeypatch.setattr(runner, "run_once", tracker.wrap(runner.run_once))
    return tracker


def test_a_long_job_does_not_hold_back_the_reaper(factory, monkeypatch, passes):
    release, started = threading.Event(), threading.Event()

    def long_job(_session, _job):
        started.set()
        release.wait(10)

    monkeypatch.setitem(runner.HANDLERS, "test.long", long_job)
    monkeypatch.setitem(runner.HANDLERS, "runs.reaper", lambda _s, _j: None)
    [long_id] = _enqueue(factory, "p", 1, kind="test.long")
    stop = threading.Event()
    t = _run_worker(factory, stop, slots=1, system_slot=True)
    try:
        assert started.wait(5)
        [reaper_id] = _enqueue(factory, "_system", 1, kind="runs.reaper")
        passes.until(lambda: _status(factory, reaper_id) == "done", "the reaper ran beside the long job")
        assert _status(factory, long_id) == "running"
    finally:
        release.set()
        stop.set()
        t.join(10)
    assert not t.is_alive()
    assert _status(factory, long_id) == "done"


def test_the_system_slot_never_takes_a_long_job(factory, monkeypatch, passes):
    seen: list[str] = []
    monkeypatch.setitem(runner.HANDLERS, "test.job", lambda _s, j: seen.append(threading.current_thread().name))
    _enqueue(factory, "p", 5)
    stop = threading.Event()
    t = _run_worker(factory, stop, slots=1, system_slot=True, worker_id="wk")
    try:
        passes.until(lambda: len(seen) == 5, "the five jobs ran")
    finally:
        stop.set()
        t.join(10)
    assert len(seen) == 5 and all(name.endswith("wk/0") for name in seen), seen


def test_n_slots_run_jobs_at_once_and_never_run_one_twice(factory, monkeypatch, passes):
    lock, calls, active, peak = threading.Lock(), [], [0], [0]
    overlap = threading.Event()

    def handler(_session, job):
        with lock:
            calls.append(job.id)
            active[0] += 1
            peak[0] = max(peak[0], active[0])
            if active[0] >= 2:
                overlap.set()
        # Hold every job until two ran at once (no sleep: the overlap is a state, audit T-16). Serial
        # slots never get there: the first job then gives up after the guard and `peak` stays 1.
        overlap.wait(10)
        with lock:
            active[0] -= 1

    monkeypatch.setitem(runner.HANDLERS, "test.job", handler)
    ids = [i for p in ("a", "b", "c") for i in _enqueue(factory, p, 8)]
    stop = threading.Event()
    workers = [_run_worker(factory, stop, slots=3, worker_id=f"proc{n}") for n in range(2)]  # two processes

    def all_done() -> bool:
        with factory() as s:
            return all(s.get(Job, i).status == "done" for i in ids)

    try:
        passes.until(all_done, "every job is done")
    finally:
        stop.set()
        for t in workers:
            t.join(10)
    assert sorted(calls) == sorted(ids)  # every job exactly once
    assert peak[0] >= 2  # slots really overlap
    with factory() as s:
        assert {s.get(Job, i).status for i in ids} == {"done"}


def test_one_slot_without_system_slot_keeps_the_plain_worker_id(factory, monkeypatch, passes):
    monkeypatch.setitem(runner.HANDLERS, "test.job", lambda _s, _j: None)
    [jid] = _enqueue(factory, "p", 1)
    stop = threading.Event()
    t = _run_worker(factory, stop, worker_id="solo")
    try:
        passes.until(lambda: _status(factory, jid) == "done", "the job is done")
    finally:
        stop.set()
        t.join(10)
    with factory() as s:
        assert s.get(Job, jid).locked_by == "solo"


def test_experiments_count_against_the_open_jobs_quota(tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path}/q.db",
        span_store="memory",
        artifact_local_dir=str(tmp_path / "a"),
        max_open_jobs_per_project=1,
    )
    application = create_app(settings)
    with TestClient(application) as client:
        pid, heads = project_with_roles(application.state.session_factory, "R1 experiments")
        head = heads["member"]
        ds = client.post("/api/v1/datasets", headers=head, json={"name": "d"}).json()
        assert client.post(f"/api/v1/datasets/{ds['id']}/items", headers=head, json={"input": {"q": "a"}}).status_code == 201
        with application.state.session_factory() as s, s.begin():
            jobs.enqueue(s, pid, "online_eval.score", {})  # not counted (H1)
        with application.state.session_factory() as s, s.begin():
            jobs.enqueue(s, pid, "benchmark.run", {})
        body = {
            "name": "e",
            "dataset_id": ds["id"],
            "variants": [{"label": "v", "model": {"provider": "fake", "name": "m"}, "prompt": {"template": "x"}}],
            "metrics": [{"type": "equals"}],
        }
        resp = client.post("/api/v1/experiments", headers=head, json=body)
        assert resp.status_code == 429 and resp.json()["detail"]["code"] == "job_quota_exceeded", resp.text
        assert client.get("/api/v1/experiments", headers=head).json()["items"] == []


def test_safety_scans_count_against_the_open_jobs_quota(tmp_path, monkeypatch):
    from safety_fakes import FakeModelServer

    from matrix_server.storage.models import SafetyScan

    for name in ("MATRIX_LOCAL_CHAT_MODEL", "MATRIX_GATEWAY_LOCAL_MODELS", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    application = create_app(
        Settings(
            database_url=f"sqlite:///{tmp_path}/qs.db",
            span_store="memory",
            artifact_local_dir=str(tmp_path / "a"),
            max_open_jobs_per_project=1,
        )
    )
    pid, heads = project_with_roles(application.state.session_factory, "R1 scans")
    with FakeModelServer() as server:
        monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", server.url)
        monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", server.url)
        client = TestClient(application)
        first = client.post("/api/v1/safety/scans", headers=heads["member"], json={})
        second = client.post("/api/v1/safety/scans", headers=heads["member"], json={})
    assert first.status_code == 201, first.text
    assert second.status_code == 429 and second.json()["detail"]["code"] == "job_quota_exceeded", second.text
    with application.state.session_factory() as s:
        assert len(s.scalars(select(SafetyScan).where(SafetyScan.project_id == pid)).all()) == 1
    application.state.db_engine.dispose()


def test_lm_eval_harness_runs_are_serialized_across_worker_slots(monkeypatch):
    """simple_evaluate seeds process-wide RNGs (random, numpy, torch): two slots must not interleave (M3)."""
    import sys
    import types
    from types import SimpleNamespace

    from matrix_server.benchmarks import lm_eval_engine
    from matrix_server.benchmarks.catalog import TASK_CATALOG
    from matrix_server.benchmarks.errors import RealEngineError

    lock, active, peak, held = threading.Lock(), [0], [0], []

    def simple_evaluate(**_kw):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        held.append(lm_eval_engine._HARNESS_LOCK.locked())  # the harness runs under the process lock
        with lock:
            active[0] -= 1
        # returns None ("no results"): run_lm_eval_task raises after the harness returns

    fake = types.ModuleType("lm_eval")
    fake.evaluator = types.SimpleNamespace(simple_evaluate=simple_evaluate)
    fake.tasks = types.SimpleNamespace(TaskManager=lambda **_k: None)
    monkeypatch.setitem(sys.modules, "lm_eval", fake)
    monkeypatch.setitem(sys.modules, "lm_eval.evaluator", fake.evaluator)
    monkeypatch.setitem(sys.modules, "lm_eval.tasks", fake.tasks)
    monkeypatch.setattr(lm_eval_engine, "lm_eval_version", lambda: "0")
    monkeypatch.setattr(lm_eval_engine, "_build_lm", lambda *a: object())
    monkeypatch.setattr(lm_eval_engine, "ensure_answered", lambda *a, **k: 0)
    name = next(iter(lm_eval_engine.TEXT_FIXTURES))
    task = next(t for t in TASK_CATALOG.values() if t.name == name) if isinstance(TASK_CATALOG, dict) else next(
        t for t in TASK_CATALOG if t.name == name
    )
    errors = []

    def go():
        try:
            lm_eval_engine.run_lm_eval_task(
                task,
                run=SimpleNamespace(num_fewshot=0),
                cfg=SimpleNamespace(max_tokens=8, limit=1, seed=1),
                session=SimpleNamespace(answers=0, empty_answers=0),
                control=None,
            )
        except RealEngineError as exc:
            errors.append(exc)

    threads = [threading.Thread(target=go) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert len(errors) == 3 and peak[0] == 1 and held == [True, True, True]


def test_the_worker_sizes_its_database_pool_from_its_slots(tmp_path, monkeypatch):
    """Each slot can hold a claim, a handler and a heartbeat connection at once (M4)."""
    import signal

    from matrix_server import cli, hooks
    from matrix_server.storage import db as db_mod
    from matrix_server.workers import online_handlers

    seen: dict = {}
    real_make_engine = db_mod.make_engine

    def spy(url, **kw):
        seen.update(kw)
        return real_make_engine(url, **kw)

    monkeypatch.setattr(signal, "signal", lambda *a: None)
    monkeypatch.setattr(db_mod, "make_engine", spy)
    monkeypatch.setattr(runner, "run_forever", lambda *a, **k: seen.setdefault("run", k))
    monkeypatch.setenv("MATRIX_DATABASE_URL", f"sqlite:///{tmp_path}/w.db")
    monkeypatch.setenv("MATRIX_WORKER_SLOTS", "4")
    monkeypatch.setenv("MATRIX_WORKER_SYSTEM_SLOT", "true")
    try:
        cli.run_worker()
    finally:
        online_handlers.set_span_store(None)
        hooks._uninstall_previous_hooks()
    assert seen["pool_size"] == cli.worker_pool_size(4, True) >= 3 * 5
    assert seen["run"]["slots"] == 4 and seen["run"]["system_slot"] is True


def test_postgres_engines_take_the_pool_size():
    eng = make_engine("postgresql+psycopg://u:p@127.0.0.1:1/x", pool_size=17)
    try:
        assert eng.pool.size() == 17
    finally:
        eng.dispose()


def test_worker_slots_are_bounded():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings(worker_slots=17)


class _Fatal(BaseException):
    pass


@pytest.mark.parametrize("slots", [1, 2])
def test_a_slot_that_dies_stops_the_whole_worker_loudly(factory, monkeypatch, caplog, slots):
    def fatal(_s, _j):
        raise _Fatal("boom")

    monkeypatch.setitem(runner.HANDLERS, "test.job", fatal)
    _enqueue(factory, "p", 1)
    stop = threading.Event()
    with caplog.at_level("CRITICAL", logger="matrix_server.workers.runner"), pytest.raises(BaseException) as info:
        runner.run_forever(factory, poll_interval=0.02, stop_event=stop, slots=slots, system_slot=slots > 1)
    assert stop.is_set()
    assert isinstance(info.value, (_Fatal, RuntimeError))
    assert any("died" in r.getMessage() for r in caplog.records)


# --------------------------------------------------------------------------- judge text (review L1)

_DIRTY = "ok\x00 then \ud800 lone"


def test_storable_text_drops_nul_and_lone_surrogates():
    from matrix_server.storage.text import storable_text

    clean = storable_text(_DIRTY)
    assert "\x00" not in clean
    clean.encode("utf-8")  # no lone surrogate left
    assert clean.startswith("ok then ") and storable_text(None) is None


def test_experiment_scores_store_a_clean_judge_reason():
    from types import SimpleNamespace

    from matrix_server.evals import runner as eval_runner

    out = eval_runner._score_dict(SimpleNamespace(value=1.0, passed=True, reason=_DIRTY))
    assert "\x00" not in out["reason"]
    out["reason"].encode("utf-8")
    na = eval_runner._na_scores([SimpleNamespace(name="m")], _DIRTY)
    na["m"]["reason"].encode("utf-8")
    assert "\x00" not in na["m"]["reason"]


def test_online_eval_not_evaluated_stores_a_clean_reason():
    from matrix_server.storage.models import OnlineEvalNotEvaluated
    from matrix_server.workers import online_handlers

    calls = []

    class _NoRow:
        def first(self):
            return None

    class _Session:
        def scalars(self, _q):
            return _NoRow()

        def add(self, row):
            calls.append(row)

        def flush(self):
            pass

        def get_bind(self):  # D1: the new record is counted (`online_eval_stats.bump`) in the same session
            return SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))

        def execute(self, stmt):
            bumps.append(stmt)

    bumps = []
    online_handlers._record_not_evaluated(_Session(), "p", ("e", "t", "s"), _DIRTY, {})
    assert len(bumps) == 1
    [row] = calls
    assert isinstance(row, OnlineEvalNotEvaluated)
    assert "\x00" not in row.reason
    row.reason.encode("utf-8")


def test_the_worker_tests_wait_for_states_not_on_the_real_clock():
    """W1 (Z1-L5 of cycle 5): the worker tests above wait with `WorkerPasses` (a condition woken by each
    worker pass) and events, never by sleeping or by a deadline on the real clock."""
    from pathlib import Path

    source = Path(__file__).read_text(encoding="utf-8")
    for banned in ("time." + "sleep", "time." + "monotonic", "import " + "time\n"):
        assert banned not in source, banned


def test_a_worker_leaves_a_kind_it_has_no_handler_for_in_the_queue(factory, monkeypatch, passes):
    """AND-134: the compose worker has no `lm-eval`, so it has no handler for `benchmark.run.lm_eval`; it must not
    claim that job (and fail it as "no handler"), but leave it queued for a worker that can run it."""
    seen: list[str] = []
    monkeypatch.setitem(runner.HANDLERS, "test.job", lambda _s, j: seen.append(j.id))
    monkeypatch.delitem(runner.HANDLERS, "benchmark.run.lm_eval", raising=False)
    [mine] = _enqueue(factory, "p", 1, kind="test.job")
    [theirs] = _enqueue(factory, "p", 1, kind="benchmark.run.lm_eval")
    stop = threading.Event()
    t = _run_worker(factory, stop, slots=1)
    try:
        passes.until(lambda: _status(factory, mine) == "done", "the job it can run was done")
        passes.until(lambda: True, "one more pass")
    finally:
        stop.set()
        t.join(10)
    assert _status(factory, theirs) == "queued" and seen == [mine]
