"""A queued job wakes an idle worker at once (PostgreSQL `NOTIFY`), and the poll is still there for what it misses."""

import os
import threading
import time
from datetime import timedelta

import pytest
from sqlalchemy import text

from matrix_server.storage import jobs
from matrix_server.storage.db import Base, init_db, make_engine, make_session_factory
from matrix_server.workers import runner

PG_URL = os.environ.get("MATRIX_TEST_DATABASE_URL")
LONG_POLL = 60.0  # far beyond the test: only a wake-up can start the job in time


@pytest.fixture
def factory():
    if not PG_URL:
        pytest.skip("MATRIX_TEST_DATABASE_URL not set")
    engine = make_engine(PG_URL)
    Base.metadata.drop_all(engine)
    init_db(engine)
    yield make_session_factory(engine)
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def ran(monkeypatch):
    seen: dict[str, threading.Event] = {}

    def handle(session, job):
        seen.setdefault(job.id, threading.Event()).set()

    monkeypatch.setattr(runner, "HANDLERS", {"test.ok": handle})
    return lambda job_id, timeout: seen.setdefault(job_id, threading.Event()).wait(timeout)


@pytest.fixture
def worker(factory, ran, monkeypatch):
    monkeypatch.setattr(runner, "_LISTEN_RETRY_SECONDS", 0.05)
    stop = threading.Event()
    thread = threading.Thread(
        target=runner.run_forever, args=(factory,), kwargs={"poll_interval": LONG_POLL, "stop_event": stop, "slots": 2}
    )
    thread.start()
    _until(lambda: _listeners(factory) == 1)
    time.sleep(0.2)  # the slots are past the look they do when the listener connects
    yield
    stop.set()
    thread.join(5)
    assert not thread.is_alive(), "an idle worker must stop at once, not at its next poll"


def _until(check, timeout=10.0):
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.02)


def _listeners(factory) -> int:
    with factory() as s:
        return s.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
                             " AND pid <> pg_backend_pid() AND query LIKE 'LISTEN%'"))


def _enqueue(factory, **kw) -> str:
    with factory() as s, s.begin():
        return jobs.enqueue(s, "p1", "test.ok", {}, **kw).id


def test_a_queued_job_starts_without_waiting_for_the_poll(factory, ran, worker):
    for _ in range(3):
        assert ran(_enqueue(factory), 5)


def test_a_job_with_a_delay_or_rolled_back_wakes_nobody(factory, ran, worker):
    later = _enqueue(factory, delay=timedelta(hours=1))
    with factory() as s:
        gone = jobs.enqueue(s, "p1", "test.ok", {}).id
        s.rollback()
    assert not ran(later, 0.5) and not ran(gone, 0.1)


def test_the_worker_listens_again_after_losing_the_connection(factory, ran, worker):
    with factory() as s, s.begin():
        s.execute(text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
                       " WHERE datname = current_database() AND query LIKE 'LISTEN%' AND pid <> pg_backend_pid()"))
    missed = _enqueue(factory)  # queued while nobody listens, or just after: found on reconnect or by its notification
    assert ran(missed, 10)
    _until(lambda: _listeners(factory) == 1)
    assert ran(_enqueue(factory), 5)


def test_a_wake_between_the_look_and_the_wait_is_not_missed():
    wake = runner._Wake()
    seen = wake.generation
    wake.set()
    started = time.monotonic()
    wake.wait(seen, 5)
    assert time.monotonic() - started < 1
