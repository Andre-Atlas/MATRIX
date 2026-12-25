"""Status writes of a long job on its domain row (calibration, experiment, synthetic data set, drift report).

A handler commits `running`, `queued` or `failed` beside its own transaction, so the status shows while the job runs
and survives its rollback. That write needs a guard of its own: a worker that stalled past its lease (the computer
slept, the database was away) may fail without knowing yet that another one claimed the job and finished it, and
would put `queued` or `failed` over a finished result (AND-133, AND-129).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from matrix_server.storage.models import Job


def set_status(session: Session, job: Job, model: Any, row_id: str, **values: Any) -> bool:
    """Write `values` on the row in a transaction of its own. Nothing is written once another worker has claimed the
    job (each claim adds an attempt) or the row is `done`; returns whether it was."""
    still_ours = select(Job.id).where(Job.id == job.id, Job.attempts == job.attempts).exists()
    with Session(bind=session.get_bind(), expire_on_commit=False) as side, side.begin():
        written = side.execute(
            update(model)
            .where(model.id == row_id, model.project_id == job.project_id, model.status != "done", still_ours)
            .values(**values)
        )
        return bool(written.rowcount)
