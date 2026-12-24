"""R2 of ciclo 8 (AND-130): the server items of the final audit of ciclo 7 (Z1, AND-100) triaged by K1 (AND-105).

- R1-L2: the reaper and the artifact GC schedule their successors by the database's clock (they used this host's
  `utcnow() + delay`), and the queue gauges split `queued` from `scheduled` by the database's clock too.
- R1-L3: on PostgreSQL `enqueue`, `claim`, `heartbeat` and `fail_status` no longer run a separate
  `SELECT statement_timestamp()`; the clock is read inside their own statements.
- M1-L1: the worker's `/metrics` listens on 127.0.0.1 by default; only the compose sets 0.0.0.0.

The backup items (H1-06, H1-07) are in test_backup_script.py, the load report ones (C1-01, C1-02) in
test_c1_load_report.py, and the flaky gateway test in test_g1_gateway_roundtrips.py. Each test failed before R2.
"""

from __future__ import annotations

import os
from datetime import timedelta

import pytest
import yaml
from sqlalchemy import event, select

from matrix_server import metrics_http
from matrix_server.artifacts import service as artifacts_service
from matrix_server.config import Settings
from matrix_server.runs import service as runs_service
from matrix_server.storage import jobs
from matrix_server.storage.db import Base, as_utc, init_db, make_engine, make_session_factory, utcnow
from matrix_server.storage.models import Job

PG_URL = os.environ.get("MATRIX_TEST_DATABASE_URL")
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture
def pg():
    if not PG_URL:
        pytest.skip("MATRIX_TEST_DATABASE_URL not set")
    eng = make_engine(PG_URL)
    Base.metadata.drop_all(eng)
    init_db(eng)
    statements: list[str] = []

    @event.listens_for(eng, "before_cursor_execute")
    def _record(conn, cursor, statement, parameters, context, executemany):
        statements.append(" ".join(statement.split()))

    yield make_session_factory(eng), statements
    event.remove(eng, "before_cursor_execute", _record)
    Base.metadata.drop_all(eng)
    eng.dispose()


def _seconds(a, b) -> float:
    return (as_utc(a) - as_utc(b)).total_seconds()


def _db_time(factory):
    with factory() as s:
        return jobs.db_now(s)


# --- R1-L3 ----------------------------------------------------------------------------------------------------


def _clock_queries(statements: list[str]) -> list[str]:
    return [q for q in statements if q.upper().startswith("SELECT STATEMENT_TIMESTAMP()")]


def test_queue_operations_read_the_clock_inside_their_own_statements(pg):
    factory, statements = pg
    statements.clear()
    with factory() as s, s.begin():
        job_id = jobs.enqueue(s, "p1", "r2.job", {}).id
        jobs.enqueue(s, "p1", "r2.later", {}, delay=timedelta(minutes=5))
    job = jobs.claim(factory, "w1", kinds=["r2.job"], lease_seconds=300)
    assert job is not None and job.id == job_id
    assert jobs.heartbeat(factory, job_id, "w1", lease_seconds=300)
    assert jobs.fail_status(factory, job_id, "boom", worker_id="w1") == "queued"
    assert statements, "the listener saw no statement"
    assert _clock_queries(statements) == []  # before R2: one per enqueue, claim, heartbeat and fail_status


def test_the_database_clock_still_sets_every_lease_time_on_postgres(pg, monkeypatch):
    """The F1-L2 guarantee holds without the extra query: a host clock 2 h ahead changes nothing."""
    factory, _ = pg
    real = utcnow
    monkeypatch.setattr(jobs, "utcnow", lambda: real() + timedelta(hours=2))
    with factory() as s, s.begin():
        job_id = jobs.enqueue(s, "p1", "r2.job", {}).id
    now = _db_time(factory)
    job = jobs.claim(factory, "w1", lease_seconds=300)
    assert job is not None and job.id == job_id
    # the claimed object carries its lease, read back from the same UPDATE (no detached or missing attribute)
    assert job.attempts == 1 and job.locked_by == "w1"
    assert 240 < _seconds(job.lease_expires_at, now) < 360
    assert abs(_seconds(job.locked_at, now)) < 60
    assert jobs.fail_status(factory, job_id, "boom", worker_id="w1") == "queued"
    with factory() as s:
        row = s.get(Job, job_id)
        assert 0 < _seconds(row.run_after, now) < 60  # 2**1 s backoff, not 2 h ahead
    job = jobs.claim(factory, "w1", lease_seconds=300)
    assert job is None  # the backoff has not passed yet by the database's clock
    with factory() as s, s.begin():
        assert jobs.mark_done(s, job_id) is False  # not running
    with factory() as s:
        assert s.get(Job, job_id).status == "queued"


def test_enqueue_with_a_delay_on_sqlite_uses_the_host_clock(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path / 'r2.db'}")
    try:
        init_db(eng)
        factory = make_session_factory(eng)
        with factory() as s, s.begin():
            job_id = jobs.enqueue(s, "p1", "r2.later", {}, delay=timedelta(minutes=5)).id
        with factory() as s:
            assert 290 < _seconds(s.get(Job, job_id).run_after, utcnow()) < 310
    finally:
        eng.dispose()


# --- R1-L2 ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "module, ensure, kind",
    [
        (runs_service, runs_service.ensure_reaper_scheduled, runs_service.REAPER_KIND),
        (artifacts_service, artifacts_service.ensure_gc_scheduled, artifacts_service.GC_JOB_KIND),
    ],
    ids=["reaper", "artifact-gc"],
)
def test_periodic_system_jobs_are_scheduled_by_the_database_clock(pg, monkeypatch, module, ensure, kind):
    factory, _ = pg
    real = utcnow
    monkeypatch.setattr(module, "utcnow", lambda: real() + timedelta(hours=3))  # this host runs 3 h ahead
    monkeypatch.setattr(jobs, "utcnow", lambda: real() + timedelta(hours=3))
    with factory() as s, s.begin():
        assert ensure(s, delay=timedelta(seconds=60)) is True
    now = _db_time(factory)
    with factory() as s:
        run_after = s.scalar(select(Job.run_after).where(Job.kind == kind))
    assert 30 < _seconds(run_after, now) < 90  # before R2: 3 h + 60 s ahead


def test_queue_gauges_split_queued_and_scheduled_by_the_database_clock(pg, monkeypatch):
    factory, _ = pg
    with factory() as s, s.begin():
        jobs.enqueue(s, "p1", "experiment.run", {}, delay=timedelta(minutes=-1))  # runnable a minute ago
        jobs.enqueue(s, "p1", "runs.reaper", {}, delay=timedelta(minutes=10))  # not yet

    real = utcnow

    class HostTwoHoursBehind:
        @staticmethod
        def now(tz=None):
            return real() - timedelta(hours=2)

    monkeypatch.setattr(metrics_http, "datetime", HostTwoHoursBehind, raising=False)  # the clock R2 stopped using
    samples = {}
    for line in metrics_http.JobQueueMetrics(factory, "postgresql").render():
        if line and not line.startswith("#"):
            name, value = line.rsplit(" ", 1)
            samples[name] = float(value)
    assert samples['matrix_jobs{kind="experiment.run",state="queued"}'] == 1  # before R2: "scheduled"
    assert samples['matrix_jobs{kind="runs.reaper",state="scheduled"}'] == 1
    assert 30 < samples['matrix_jobs_oldest_queued_age_seconds{kind="experiment.run"}'] < 120


# --- M1-L1 ----------------------------------------------------------------------------------------------------


def test_worker_metrics_listen_on_this_machine_only_by_default(monkeypatch):
    monkeypatch.delenv("MATRIX_WORKER_METRICS_HOST", raising=False)
    assert Settings().worker_metrics_host == "127.0.0.1"  # before R2: 0.0.0.0


def test_the_compose_worker_still_listens_on_the_compose_network():
    with open(os.path.join(REPO, "deploy", "compose.yaml"), encoding="utf-8") as handle:
        compose = yaml.safe_load(handle)
    env = compose["services"]["worker"]["environment"]
    assert env["MATRIX_WORKER_METRICS_HOST"] == "0.0.0.0"
    assert "MATRIX_WORKER_METRICS_HOST" not in compose["services"]["api"]["environment"]
