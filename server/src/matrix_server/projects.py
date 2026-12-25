"""Project lifecycle helpers shared by the API and the worker (contract G0 section 1)."""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from matrix_server.storage import jobs
from matrix_server.storage.db import Base
from matrix_server.storage.models import DriftMonitor, Job, Project

PURGE_SPANS_JOB = "project.purge_spans"
DRIFT_JOBS = ("drift.report", "drift.tick")
# Kept after a project is deleted: the audit trail outlives the project.
_RETAINED_TABLES = {"audit_log"}


def delete_project(session: Session, project_id: str) -> None:
    """Delete every relational row of the project (every table with a `project_id` column, in
    reverse dependency order, so tables added by later modules are covered too) and schedule the
    `project.purge_spans` job, which removes what lives outside the relational store: the spans,
    the run metric points (`run_metrics`) and the artifact blobs (`workers.handlers`)."""
    # A drift run that is storing its result takes its job row, then its monitor, then the rest: the same order here, or
    # the two could deadlock. Only those jobs: the other handlers write their rows first and their job row last.
    drift_jobs = select(Job.id).where(Job.project_id == project_id, Job.kind.in_(DRIFT_JOBS))
    session.execute(drift_jobs.order_by(Job.id).with_for_update())
    monitors = select(DriftMonitor.id).where(DriftMonitor.project_id == project_id)
    session.execute(monitors.order_by(DriftMonitor.id).with_for_update())
    for table in reversed(Base.metadata.sorted_tables):
        if table.name in _RETAINED_TABLES or "project_id" not in table.c:
            continue
        session.execute(delete(table).where(table.c.project_id == project_id))
    session.execute(delete(Project.__table__).where(Project.__table__.c.id == project_id))
    jobs.enqueue(session, project_id, PURGE_SPANS_JOB, {"project_id": project_id}, max_attempts=10)
