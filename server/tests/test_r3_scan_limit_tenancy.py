"""R3 / S-1: the open-scan limit is per project (the lock and the count are keyed by project_id)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from rbac_helpers import add_membership, make_user, session_token
from safety_fakes import FakeModelServer

from matrix_server.app import create_app
from matrix_server.auth import Role, create_project
from matrix_server.config import Settings
from matrix_server.storage.locks import SCAN_LOCK_NS, xact_lock

SCANS = "/api/v1/safety/scans"


@pytest.fixture
def app(tmp_path, monkeypatch):
    for name in ("MATRIX_LOCAL_CHAT_MODEL", "MATRIX_GATEWAY_LOCAL_MODELS", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    application = create_app(
        Settings(database_url=f"sqlite:///{tmp_path}/t.db", span_store="memory", artifact_local_dir=str(tmp_path / "a"))
    )
    yield application
    application.state.db_engine.dispose()


def _member(app, name):
    factory = app.state.session_factory
    with factory() as db:
        project, _ = create_project(db, name, with_key=False)
        db.commit()
        pid = project.id
    uid = make_user(factory)
    add_membership(factory, uid, pid, Role.MEMBER)
    return {"Authorization": f"Bearer {session_token(factory, uid)}", "X-Matrix-Project": pid}


def test_a_full_project_does_not_block_another(app, monkeypatch):
    a, b = _member(app, "A"), _member(app, "B")
    client = TestClient(app)
    with FakeModelServer() as server:
        monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", server.url)
        monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", server.url)
        assert [client.post(SCANS, headers=a, json={}).status_code for _ in range(4)] == [201, 201, 201, 429]
        assert client.post(SCANS, headers=b, json={}).status_code == 201  # B's budget is its own


def test_the_lock_is_released_when_the_transaction_ends(app):
    factory = app.state.session_factory
    with factory() as s1:
        xact_lock(s1, SCAN_LOCK_NS, "p")
        s1.commit()  # released here
    with factory() as s2:
        xact_lock(s2, SCAN_LOCK_NS, "p")  # would time out if the first still held it
        s2.rollback()
    with factory() as s3, factory() as s4:
        xact_lock(s3, SCAN_LOCK_NS, "p")
        xact_lock(s4, SCAN_LOCK_NS, "other")  # different key: no wait
        s3.rollback()
        s4.rollback()


def test_a_waiter_gives_up_quickly_so_it_cannot_starve_the_holders_commit(app, monkeypatch):
    """R3-concurrency-1: on SQLite a waiter holds a threadpool thread while it waits, and the holder's
    commit (which releases the lock) needs a thread too. The wait must stay short (around SQLite's own busy
    timeout), far below the 60 s it was, so a burst of waiters cannot hold the pool for a minute."""
    import time

    from matrix_server.storage import locks

    assert locks._LOCAL_TIMEOUT <= 5.0
    monkeypatch.setattr(locks, "_LOCAL_TIMEOUT", 0.2)
    factory = app.state.session_factory
    a = _member(app, "busy")
    with factory() as holder:
        xact_lock(holder, SCAN_LOCK_NS, a["X-Matrix-Project"])
        with factory() as waiter:
            started = time.monotonic()
            with pytest.raises(locks.LockTimeout):
                xact_lock(waiter, SCAN_LOCK_NS, a["X-Matrix-Project"])
            assert time.monotonic() - started < 2
            waiter.rollback()
        with FakeModelServer() as server:
            monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", server.url)
            monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", server.url)
            assert TestClient(app).post(SCANS, headers=a, json={}).status_code == 503
        holder.rollback()
