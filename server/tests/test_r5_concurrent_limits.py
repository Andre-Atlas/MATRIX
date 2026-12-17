"""R5 / audit T-7: per-project limits under concurrency (the existing tests are sequential).

- open safety scans (limit 3): N requests that all pass the count before any inserts (S-1);
- the artifact quota: concurrent uploads of different blobs cannot overshoot it together;
- job fairness: a project that queued many jobs cannot make another project's single job wait for all of them (S-2).

The scan race is forced, not hoped for: a `threading.Barrier` released from the engine's
`after_cursor_execute` hook holds every request right after its `count(*)` until all of them have
counted. With a lock around count + insert the barrier times out instead (the test then still
asserts the limit), so the test does not depend on thread timing.
"""

from __future__ import annotations

import hashlib
import os
import threading

import pytest
from fastapi.testclient import TestClient
from rbac_helpers import add_membership, make_user, project_with_roles, session_token
from safety_fakes import FakeModelServer
from sqlalchemy import event, func, select

from matrix_server.app import create_app
from matrix_server.auth import Role, create_project
from matrix_server.config import Settings
from matrix_server.storage import jobs
from matrix_server.storage.db import Base, init_db, make_engine, make_session_factory
from matrix_server.storage.models import SafetyScan

PG_URL = os.environ.get("MATRIX_TEST_DATABASE_URL")
SCANS = "/api/v1/safety/scans"
THREADS = 8
LIMIT = 3


def _db_url(request, tmp_path, name: str) -> str:
    if request.param == "sqlite":
        return f"sqlite:///{tmp_path}/{name}.db"
    if not PG_URL:
        pytest.skip("MATRIX_TEST_DATABASE_URL not set")
    eng = make_engine(PG_URL)
    Base.metadata.drop_all(eng)
    eng.dispose()
    return PG_URL


@pytest.fixture(params=["sqlite", "postgres"])
def app(request, tmp_path, monkeypatch):
    for name in ("MATRIX_LOCAL_CHAT_MODEL", "MATRIX_GATEWAY_LOCAL_MODELS", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    application = create_app(
        Settings(database_url=_db_url(request, tmp_path, "r5c"), span_store="memory", artifact_local_dir=str(tmp_path / "a"))
    )
    yield application
    if request.param == "postgres":
        Base.metadata.drop_all(application.state.db_engine)
    application.state.db_engine.dispose()


def _in_parallel(fn, n: int) -> list:
    results: list = [None] * n

    def run(i: int) -> None:
        try:
            results[i] = fn(i)
        except BaseException as exc:  # noqa: BLE001 - surfaced by the assertions below
            results[i] = exc

    threads = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    return results


@pytest.mark.xfail(strict=True, reason="S-1: count(*) then INSERT with no lock; every concurrent scan request is accepted")
def test_concurrent_scan_requests_cannot_exceed_the_open_scan_limit(app, monkeypatch):
    factory = app.state.session_factory
    with factory() as db:
        project, _ = create_project(db, "R5 scans", with_key=False)
        db.commit()
        pid = project.id
    uid = make_user(factory)
    add_membership(factory, uid, pid, Role.MEMBER)
    headers = {"Authorization": f"Bearer {session_token(factory, uid)}", "X-Matrix-Project": pid}

    barrier = threading.Barrier(THREADS)

    def after_cursor_execute(_conn, _cursor, statement, _params, _context, _executemany):
        text = statement.lower()
        if "count(" in text and "safety_scans" in text and not text.lstrip().startswith("insert"):
            try:
                barrier.wait(timeout=3)
            except threading.BrokenBarrierError:
                pass  # a serialised implementation never gets here with all the threads

    event.listen(app.state.db_engine, "after_cursor_execute", after_cursor_execute)
    with FakeModelServer() as server:
        monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", server.url)
        monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", server.url)
        statuses = _in_parallel(lambda _i: TestClient(app).post(SCANS, headers=headers, json={}).status_code, THREADS)
    event.remove(app.state.db_engine, "after_cursor_execute", after_cursor_execute)

    assert all(isinstance(s, int) for s in statuses), statuses
    with factory() as db:
        stored = db.scalar(select(func.count()).select_from(SafetyScan).where(SafetyScan.project_id == pid))
    assert statuses.count(201) == stored
    assert stored <= LIMIT, f"{stored} open scans were created with a limit of {LIMIT}: {statuses}"
    assert statuses.count(429) == THREADS - stored


def test_concurrent_uploads_cannot_overshoot_the_project_quota(app):
    client = TestClient(app)
    _pid, heads = project_with_roles(app.state.session_factory, "R5 quota")
    app.state.settings.__dict__["project_quota_bytes"] = 10
    member = heads["member"]
    blobs = [bytes([65 + i]) * 6 for i in range(THREADS)]  # 6 bytes each: only one fits in 10

    def upload(i: int) -> int:
        data = blobs[i]
        return TestClient(app).post(
            "/api/v1/artifacts",
            content=data,
            headers={**member, "x-filename": f"b{i}", "content-type": "application/octet-stream",
                     "x-sha256": hashlib.sha256(data).hexdigest()},
        ).status_code

    # Hold every upload right after it measured the project's usage until all of them have measured it
    # (a serialised implementation never fills the barrier: it times out and the uploads go on one by one).
    barrier = threading.Barrier(THREADS)

    def after_cursor_execute(_conn, _cursor, statement, _params, _context, _executemany):
        text = statement.lower()
        if "sum(" in text and "artifacts" in text and "select" in text.split("from")[0]:
            try:
                barrier.wait(timeout=0.5)
            except threading.BrokenBarrierError:
                pass

    event.listen(app.state.db_engine, "after_cursor_execute", after_cursor_execute)
    try:
        statuses = _in_parallel(upload, THREADS)
        event.remove(app.state.db_engine, "after_cursor_execute", after_cursor_execute)
        listing = client.get("/api/v1/artifacts", headers=member)
    finally:
        app.state.settings.__dict__.pop("project_quota_bytes", None)
    assert all(isinstance(s, int) for s in statuses), statuses
    assert statuses.count(201) == 1, statuses
    assert statuses.count(413) == THREADS - 1, statuses
    body = listing.json()
    items = body if isinstance(body, list) else next(v for v in body.values() if isinstance(v, list))
    assert sum(a["size"] for a in items) <= 10


@pytest.fixture(params=["sqlite", "postgres"])
def job_factory(request, tmp_path):
    eng = make_engine(_db_url(request, tmp_path, "r5j"))
    init_db(eng)
    yield make_session_factory(eng)
    if request.param == "postgres":
        Base.metadata.drop_all(eng)
    eng.dispose()


@pytest.mark.xfail(strict=True, reason="S-2: global FIFO claim; one project's 20 queued jobs delay another project's single job")
def test_a_project_with_many_queued_jobs_does_not_starve_another_one(job_factory):
    with job_factory() as s, s.begin():
        for _ in range(20):
            jobs.enqueue(s, "noisy", "test.job", {})
    with job_factory() as s, s.begin():
        victim = jobs.enqueue(s, "victim", "test.job", {}).id
    claimed = [jobs.claim(job_factory, "w").id for _ in range(5)]
    assert victim in claimed, "the victim's job waited behind the whole queue of the noisy project"


def test_concurrent_claims_never_hand_the_same_job_to_two_workers_across_projects(job_factory):
    ids = set()
    with job_factory() as s, s.begin():
        for i in range(24):
            ids.add(jobs.enqueue(s, f"p{i % 3}", "test.job", {}).id)
    got: list[str] = []
    lock = threading.Lock()

    def worker(i: int) -> None:
        while (job := jobs.claim(job_factory, f"w{i}")) is not None:
            with lock:
                got.append(job.id)

    _in_parallel(worker, 4)
    assert sorted(got) == sorted(ids)  # every job exactly once

