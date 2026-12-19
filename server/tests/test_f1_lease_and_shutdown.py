"""F1 (ciclo 6, AND-84): the lease belongs to the worker that holds the job, and a job released at shutdown stops
its work and spends the attempt.

- Z1-M3 of the ciclo 4: each claimer compared `locked_at` with its own lease, so a worker with a short lease took
  healthy jobs from a worker with a long one and, on the last attempt, failed them while they ran.
- Z1-L14 of the ciclo 4: a job released after the shutdown grace kept running in the process that was leaving (a
  sandbox container could be left behind), and the release gave the attempt back, so a job that always outlived
  the grace never used up its attempts.

The queue tests run on SQLite and, when `MATRIX_TEST_DATABASE_URL` is set, on PostgreSQL.
"""

from __future__ import annotations

import os
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from matrix_server.storage import jobs
from matrix_server.storage.db import Base, as_utc, init_db, make_engine, make_session_factory, utcnow
from matrix_server.storage.models import Job
from matrix_server.workers import runner
from matrix_server.workers.context import JobLost, job_lost

PG_URL = os.environ.get("MATRIX_TEST_DATABASE_URL")


@pytest.fixture(params=["sqlite", "postgres"])
def factory(request, tmp_path):
    if request.param == "sqlite":
        eng = make_engine(f"sqlite:///{tmp_path / 'f1.db'}")
    else:
        if not PG_URL:
            pytest.skip("MATRIX_TEST_DATABASE_URL not set")
        eng = make_engine(PG_URL)
        Base.metadata.drop_all(eng)
    init_db(eng)
    yield make_session_factory(eng)
    if request.param == "postgres":
        Base.metadata.drop_all(eng)
    eng.dispose()


@pytest.fixture(autouse=True)
def isolated_handlers(monkeypatch):
    monkeypatch.setattr(runner, "HANDLERS", {})
    monkeypatch.setattr(runner, "FINAL_FAILURE_HOOKS", {})


def _enqueue(factory, kind="f1.job", **kw) -> str:
    with factory() as s, s.begin():
        return jobs.enqueue(s, "p1", kind, {}, **kw).id


def _get(factory, job_id) -> Job:
    with factory() as s:
        return s.get(Job, job_id)


def _seconds_from_now(value: datetime) -> float:
    return (as_utc(value) - datetime.now(UTC)).total_seconds()


# --------------------------------------------------------------------------- lease written by the holder (Z1-M3)


def test_the_claim_writes_the_lease_of_the_claimer_and_the_heartbeat_renews_it(factory):
    job_id = _enqueue(factory)
    job = jobs.claim(factory, "long", lease_seconds=600)
    assert job.id == job_id
    assert 590 < _seconds_from_now(job.lease_expires_at) <= 600
    with factory() as s, s.begin():  # as if claimed a minute ago
        s.execute(update(Job).where(Job.id == job_id).values(locked_at=utcnow() - timedelta(seconds=60)))
    assert jobs.heartbeat(factory, job_id, "long", lease_seconds=600)
    row = _get(factory, job_id)
    assert 590 < _seconds_from_now(row.lease_expires_at) <= 600
    assert _seconds_from_now(row.locked_at) > -5  # renewed too, for workers still on the 0014 code
    assert jobs.complete(factory, job_id, "long")
    assert _get(factory, job_id).lease_expires_at is None


def test_a_short_lease_worker_does_not_take_a_healthy_job_of_a_long_lease_worker(factory):
    """The holder claimed 60 s ago with a 600 s lease; a worker whose own lease is 15 s sees it as healthy."""
    job_id = _enqueue(factory, max_attempts=1)
    jobs.claim(factory, "long", lease_seconds=600)
    with factory() as s, s.begin():  # as if claimed a minute ago
        s.execute(update(Job).where(Job.id == job_id).values(locked_at=utcnow() - timedelta(seconds=60)))
    expired: list[str] = []
    assert jobs.claim(factory, "short", lease_seconds=15, on_expired=lambda j: expired.append(j.id)) is None
    assert expired == []  # on its last attempt, and still not failed
    row = _get(factory, job_id)
    assert row.status == "running" and row.locked_by == "long" and row.attempts == 1
    assert jobs.complete(factory, job_id, "long")


def test_a_lease_that_its_holder_let_expire_is_taken_whatever_the_claimer_lease(factory):
    job_id = _enqueue(factory)
    jobs.claim(factory, "gone", lease_seconds=15)
    with factory() as s, s.begin():  # claimed 20 s ago with its 15 s lease, never renewed
        s.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(locked_at=utcnow() - timedelta(seconds=20), lease_expires_at=utcnow() - timedelta(seconds=5))
        )
    job = jobs.claim(factory, "next", lease_seconds=3600)  # a long lease of its own does not matter
    assert job is not None and job.id == job_id and job.locked_by == "next" and job.attempts == 2
    assert _seconds_from_now(job.lease_expires_at) > 3500


def test_a_job_claimed_before_0015_keeps_the_old_rule(factory):
    """No `lease_expires_at` (claimed by the 0014 code): `locked_at` against the claimer's lease, as before."""
    job_id = _enqueue(factory)
    with factory() as s, s.begin():
        s.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(status="running", attempts=1, locked_by="old", locked_at=utcnow() - timedelta(seconds=60))
        )
    assert jobs.claim(factory, "w", lease_seconds=300) is None
    job = jobs.claim(factory, "w", lease_seconds=30)
    assert job is not None and job.id == job_id and job.lease_expires_at is not None


def test_a_worker_still_on_0014_does_not_take_a_healthy_job_renewed_by_0015(factory):
    """During a deploy: the 0014 rule (`locked_at` against its own lease) sees the renewed `locked_at`."""
    job_id = _enqueue(factory)
    jobs.claim(factory, "new", lease_seconds=600)
    with factory() as s, s.begin():
        s.execute(update(Job).where(Job.id == job_id).values(locked_at=utcnow() - timedelta(seconds=60)))
    assert jobs.heartbeat(factory, job_id, "new", lease_seconds=600)
    with factory() as s:
        locked_at = as_utc(s.get(Job, job_id).locked_at)
    assert locked_at > datetime.now(UTC) - timedelta(seconds=15)  # what a 15 s lease on 0014 compares


def test_a_stale_lease_left_by_an_earlier_claim_does_not_expose_a_job_held_by_0014(factory):
    """Claimed once by 0015, requeued, then claimed and renewed by a 0014 worker (which writes only `locked_at`):
    the old `lease_expires_at` is before `locked_at`, so it is not the holder's and the old rule applies."""
    job_id = _enqueue(factory)
    with factory() as s, s.begin():
        s.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(
                status="running", attempts=2, locked_by="old", locked_at=utcnow() - timedelta(seconds=5),
                lease_expires_at=utcnow() - timedelta(minutes=10),
            )
        )
    assert jobs.claim(factory, "new", lease_seconds=300) is None  # healthy by the holder's rule
    job = jobs.claim(factory, "new", lease_seconds=1)  # 5 s without renewal > 1 s: the old rule takes it
    assert job is not None and job.id == job_id and job.locked_by == "new"


def test_two_workers_with_different_leases_run_the_job_once(factory):
    """The reproduction of Z1-M3 with real workers: the holder heartbeats its 3 s lease every second while a
    worker with a 0.1 s lease polls the queue. Before F1 the poller took the job after 0.1 s and, on this last
    attempt, failed it while it ran."""
    calls: list[str] = []
    release = threading.Event()

    def slow(_session, job):
        calls.append(job.locked_by)
        release.wait(5)

    runner.HANDLERS["f1.slow"] = slow
    finals: list[str] = []
    runner.FINAL_FAILURE_HOOKS["f1.slow"] = [lambda _f, job: finals.append(job.id)]
    job_id = _enqueue(factory, "f1.slow", max_attempts=1)
    holder = threading.Thread(target=runner.run_once, args=(factory, "long"), kwargs={"lease_seconds": 3})
    holder.start()
    try:
        deadline = time.monotonic() + 5
        while not calls and time.monotonic() < deadline:
            time.sleep(0.01)
        assert calls == ["long"]
        stop_polling = time.monotonic() + 1.5
        while time.monotonic() < stop_polling:
            assert runner.run_once(factory, "short", lease_seconds=0.1) is False
            time.sleep(0.05)
    finally:
        release.set()
        holder.join(10)
    row = _get(factory, job_id)
    assert row.status == "done" and row.attempts == 1 and row.error is None
    assert calls == ["long"] and finals == []


# --------------------------------------------------------------------------- release at shutdown (Z1-L14)


class _Container:
    """Stands for an external effect (a sandbox container) that the handler must remove when it stops."""

    def __init__(self) -> None:
        self.running = False
        self.removed = threading.Event()


def _stoppable_handler(container: _Container, started: threading.Event):
    def handle(_session, _job):
        container.running = True
        started.set()
        try:
            while not job_lost():
                time.sleep(0.01)
            raise JobLost("lease lost; container removed")
        finally:
            container.running = False
            container.removed.set()

    return handle


def _run_until_shutdown(factory, started: threading.Event, **kw) -> None:
    stop = threading.Event()
    t = threading.Thread(
        target=runner.run_forever,
        kwargs={
            "session_factory": factory, "poll_interval": 0.02, "stop_event": stop, "worker_id": "w",
            "slots": 1, "kinds": ["f1.long"], "shutdown_grace": 0.2, "release_wait": 5, **kw,
        },
    )
    t.start()
    assert started.wait(5)
    stop.set()
    t.join(15)
    assert not t.is_alive()


def test_a_job_released_at_shutdown_stops_its_work_first_and_spends_the_attempt(factory):
    container, started = _Container(), threading.Event()
    runner.HANDLERS["f1.long"] = _stoppable_handler(container, started)
    job_id = _enqueue(factory, "f1.long", max_attempts=3)
    _run_until_shutdown(factory, started)
    assert container.removed.is_set() and not container.running  # cleaned up before the worker returned
    row = _get(factory, job_id)
    assert row.status == "queued" and row.locked_by is None and row.lease_expires_at is None
    assert row.attempts == 1  # the attempt counts


def test_a_job_that_always_outlives_the_grace_uses_up_its_attempts(factory):
    container, started = _Container(), threading.Event()
    runner.HANDLERS["f1.long"] = _stoppable_handler(container, started)
    finals: list[tuple[str, str]] = []
    runner.FINAL_FAILURE_HOOKS["f1.long"] = [lambda _f, job: finals.append((job.id, job.error))]
    job_id = _enqueue(factory, "f1.long", max_attempts=2)
    for attempt in (1, 2):
        started.clear()
        with factory() as s, s.begin():  # the retry is due at once (the release sets `run_after = now`)
            s.execute(update(Job).where(Job.id == job_id).values(run_after=utcnow() - timedelta(seconds=1)))
        _run_until_shutdown(factory, started)
        assert _get(factory, job_id).attempts == attempt
    row = _get(factory, job_id)
    assert row.status == "failed" and row.finished_at is not None
    assert row.error == runner.RELEASED_AFTER_LAST_ATTEMPT_ERROR
    assert finals == [(job_id, runner.RELEASED_AFTER_LAST_ATTEMPT_ERROR)]
    assert jobs.claim(factory, "w2") is None


def test_a_handler_that_ignores_the_stop_keeps_its_job_until_the_lease_ends(factory):
    """R1 of ciclo 7 (F1-L1): queued again at once, another worker could start the job while this process
    still runs it. It stays `running` until its lease ends, then goes back to the queue with the attempt spent."""
    started, release = threading.Event(), threading.Event()

    def stubborn(_session, _job):
        started.set()
        release.wait(20)

    runner.HANDLERS["f1.long"] = stubborn
    job_id = _enqueue(factory, "f1.long")
    begin = time.monotonic()
    try:
        _run_until_shutdown(factory, started, release_wait=0.3)
        assert time.monotonic() - begin < 5
        row = _get(factory, job_id)
        assert row.status == "running" and row.attempts == 1 and row.locked_by == "w"
        assert jobs.claim(factory, "w2", kinds=["f1.long"]) is None  # no second run while it may still run
    finally:
        release.set()
        time.sleep(0.2)
    # the late handler sees its job lost and does not mark it done
    assert _get(factory, job_id).status == "running"
    with factory() as s, s.begin():  # the process is gone: nobody renewed the lease since
        s.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(locked_at=utcnow() - timedelta(seconds=400), lease_expires_at=utcnow() - timedelta(seconds=100))
        )
    again = jobs.claim(factory, "w2", kinds=["f1.long"])
    assert again is not None and again.id == job_id and again.attempts == 2


def test_a_stubborn_handler_on_its_last_attempt_is_left_to_lease_expiry(factory):
    """Failing it at release would run the final-failure hooks while the handler may still write; it stays
    `running` without a renewer once the process is gone, and the next claim after its lease fails it."""
    started, release = threading.Event(), threading.Event()

    def stubborn(_session, _job):
        started.set()
        release.wait(20)

    runner.HANDLERS["f1.long"] = stubborn
    finals: list[str] = []
    runner.FINAL_FAILURE_HOOKS["f1.long"] = [lambda _f, job: finals.append(job.error)]
    job_id = _enqueue(factory, "f1.long", max_attempts=1)
    try:
        _run_until_shutdown(factory, started, release_wait=0.3)
        row = _get(factory, job_id)
        assert row.status == "running" and row.attempts == 1 and finals == []
    finally:
        release.set()
        time.sleep(0.2)
    with factory() as s, s.begin():  # the process is gone: nobody renewed the lease since
        s.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(locked_at=utcnow() - timedelta(seconds=400), lease_expires_at=utcnow() - timedelta(seconds=100))
        )
    assert runner.run_once(factory, "w2") is False
    assert finals == [jobs.LEASE_EXPIRED_ERROR]


def test_only_the_slots_of_this_worker_are_flagged(factory):
    with runner._ACTIVE_LOCK:
        assert runner._ACTIVE == {}
    other = runner.JobContext(job_id="x", worker_id="other/0")
    with runner._ACTIVE_LOCK:
        runner._ACTIVE["other/0"] = other
    try:
        assert runner._flag_active_jobs(["w"]) == 0
        assert not other.lost.is_set()
    finally:
        with runner._ACTIVE_LOCK:
            runner._ACTIVE.pop("other/0", None)


def test_the_active_registry_is_emptied_after_each_job(factory):
    runner.HANDLERS["f1.job"] = lambda _s, _j: None
    _enqueue(factory)
    assert runner.run_once(factory, "w")
    with runner._ACTIVE_LOCK:
        assert "w" not in runner._ACTIVE
    with factory() as s:
        assert s.scalars(select(Job.status)).one() == "done"
