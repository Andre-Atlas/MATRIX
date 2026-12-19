"""P-9: the `jobs` table no longer grows without bound. Finished jobs (done, cancelled, failed) older
than their retention are deleted in bounded batches by the `runs.reaper` job, which already runs every
minute (and itself left one `done` row per minute behind)."""

import os
from datetime import timedelta

import pytest
from sqlalchemy import select

from matrix_server.runs import service as runs_service
from matrix_server.storage import job_retention
from matrix_server.storage.db import Base, init_db, make_engine, make_session_factory, utcnow
from matrix_server.storage.models import Job
from matrix_server.workers import runner

PG_URL = os.environ.get("MATRIX_TEST_DATABASE_URL")


@pytest.fixture(params=["sqlite", "postgres"])
def factory(request, tmp_path):
    if request.param == "sqlite":
        eng = make_engine(f"sqlite:///{tmp_path / 'matrix.db'}")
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


def _job(s, job_id: str, status: str, *, age_days: float, finished: bool = True, kind: str = "test.k") -> None:
    then = utcnow() - timedelta(days=age_days)
    run_after = utcnow() + timedelta(days=1) if status == "queued" else then  # never claimed by the test worker
    s.add(Job(id=job_id, project_id="p1", kind=kind, payload={}, status=status, attempts=1, max_attempts=3,
              run_after=run_after, created_at=then, finished_at=then if finished else None))


def _seed(factory) -> None:
    done_days = job_retention.DONE_RETENTION.days
    failed_days = job_retention.FAILED_RETENTION.days
    with factory() as s, s.begin():
        _job(s, "done-old", "done", age_days=done_days + 1)
        _job(s, "done-new", "done", age_days=done_days - 1)
        _job(s, "cancelled-old", "cancelled", age_days=done_days + 1, finished=False)  # cancel sets no finished_at
        _job(s, "cancelled-new", "cancelled", age_days=1, finished=False)
        _job(s, "failed-mid", "failed", age_days=done_days + 1)  # failures are kept longer, for diagnosis
        _job(s, "failed-old", "failed", age_days=failed_days + 1)
        _job(s, "queued-old", "queued", age_days=failed_days + 5, finished=False)
        _job(s, "running-old", "running", age_days=failed_days + 5, finished=False)


def _ids(factory) -> set[str]:
    with factory() as s:
        return set(s.scalars(select(Job.id)))


def test_purge_deletes_only_finished_jobs_past_their_retention(factory):
    _seed(factory)
    with factory() as s, s.begin():
        assert job_retention.purge_finished_jobs(s) == 3
    assert _ids(factory) == {"done-new", "cancelled-new", "failed-mid", "queued-old", "running-old"}
    with factory() as s, s.begin():
        assert job_retention.purge_finished_jobs(s) == 0  # idempotent


def test_purge_is_bounded_per_call(factory):
    with factory() as s, s.begin():
        for i in range(5):
            _job(s, f"d{i}", "done", age_days=job_retention.DONE_RETENTION.days + 2)
    with factory() as s, s.begin():
        assert job_retention.purge_finished_jobs(s, limit=2) == 2
    assert len(_ids(factory)) == 3


def test_reaper_job_purges_old_jobs(factory):
    runner.load_handler_modules(["matrix_server.workers.run_handlers"])
    _seed(factory)
    with factory() as s, s.begin():
        _job(s, "old-reaper", "done", age_days=job_retention.DONE_RETENTION.days + 1, kind=runs_service.REAPER_KIND)
        assert runs_service.ensure_reaper_scheduled(s) is True
    assert runner.run_once(factory, "w")
    ids = _ids(factory)
    assert not {"done-old", "cancelled-old", "failed-old", "old-reaper"} & ids
    assert {"done-new", "failed-mid", "queued-old", "running-old"} <= ids
