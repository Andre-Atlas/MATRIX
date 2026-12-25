"""Z1 of cycle 10 (AND-129): a worker that lost its lease without knowing it does not undo the result of the worker
that took the job over. Found by the drift review of AND-133 in `judge.calibrate`; `experiment.run` and
`dataset.synthetic` had the same write. SQLite, and PostgreSQL when `MATRIX_TEST_DATABASE_URL` is set."""

from __future__ import annotations

import os

import pytest
from sqlalchemy import update

from matrix_server.storage.db import Base, init_db, make_engine, make_session_factory, utcnow
from matrix_server.storage.models import Dataset, Experiment, Job, JudgeCalibration, SyntheticJob
from matrix_server.workers import calibration_handlers, handlers, synthetic_handlers
from matrix_server.workers.context import JobLost

PG_URL = os.environ.get("MATRIX_TEST_DATABASE_URL")

CASES = {
    "calibration": (JudgeCalibration, "calibration_id", calibration_handlers, "run_calibration",
                    calibration_handlers.run_judge_calibration),
    "experiment": (Experiment, "experiment_id", handlers, "run_experiment", handlers.run_experiment_job),
    "synthetic": (SyntheticJob, "synthetic_id", synthetic_handlers, "run_synthetic",
                  synthetic_handlers.run_synthetic_job),
}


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


@pytest.fixture(params=list(CASES))
def case(request, factory):
    """The domain row and its job, claimed once: `(model, module, runner name, handler, the stale worker's job)`."""
    model, key, module, run_name, handler = CASES[request.param]
    with factory() as s, s.begin():
        s.add(Dataset(id="ds", project_id="p1", name="d"))
        s.flush()
        extra = {
            "calibration": {"name": "c", "dataset_id": "ds", "commit_id": "c", "set_tree_hash": "h",
                            "metric_types": ["g_eval"]},
            "experiment": {"dataset_id": "ds", "name": "e"},
            "synthetic": {"name": "s", "source": {}, "params": {}},
        }[request.param]
        s.add(model(id="row", project_id="p1", status="queued", **extra))
        s.add(Job(id="job", project_id="p1", kind="k", payload={key: "row"}, status="running", attempts=1,
                  max_attempts=3, run_after=utcnow()))
    with factory() as s:
        stale = s.get(Job, "job")
        s.expunge(stale)
    return model, module, run_name, handler, stale


def _row(factory, model):
    with factory() as s:
        row = s.get(model, "row")
        return row.status, row.error


def _take_over(factory, model, status):
    """Another worker claims the job (one more attempt) and leaves the row in `status`."""
    with factory() as s, s.begin():
        s.execute(update(Job).values(attempts=2))
        s.execute(update(model).values(status=status, error=None))


@pytest.mark.parametrize("status", ["done", "failed", "running"])
def test_a_stalled_worker_that_fails_leaves_the_row_to_the_new_owner(factory, case, monkeypatch, status):
    model, module, run_name, handler, stale = case

    def stalled(*_a, **_k):
        _take_over(factory, model, status)
        raise ConnectionError("x")

    monkeypatch.setattr(module, run_name, stalled)
    with factory() as s, pytest.raises(ConnectionError):
        handler(s, stale)
    assert _row(factory, model) == (status, None)


def test_a_worker_stalled_before_it_started_runs_nothing(factory, case, monkeypatch):
    model, module, run_name, handler, stale = case
    _take_over(factory, model, "running")
    monkeypatch.setattr(module, run_name, lambda *_a, **_k: pytest.fail("ran without owning the job"))
    with factory() as s, pytest.raises(JobLost):
        handler(s, stale)
    assert _row(factory, model) == ("running", None)


def test_the_owner_still_records_its_failure(factory, case, monkeypatch):
    model, module, run_name, handler, stale = case

    def broken(*_a, **_k):
        assert _row(factory, model) == ("running", None)
        raise ConnectionError("x")

    monkeypatch.setattr(module, run_name, broken)
    with factory() as s, pytest.raises(ConnectionError):
        handler(s, stale)
    assert _row(factory, model) == ("queued", "internal error: ConnectionError")
