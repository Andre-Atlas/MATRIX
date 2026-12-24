"""Job `drift.report` (D1 of the ciclo 11): read the two sources of a report, compare them and store the result.

Follows `judge.calibrate`: a finished report is skipped, a lost lease stops the work without touching the row, what
cannot be fixed by trying again fails at once with a message for the user, and any other error is recorded by its type
only and retried by the queue."""

from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from matrix_server.drift import engine
from matrix_server.drift.config import DriftConfig
from matrix_server.drift.sources import TRACE_TEXT_COLUMNS, SourceError, load
from matrix_server.storage import jobs
from matrix_server.storage.db import utcnow
from matrix_server.storage.models import DriftReport, Job
from matrix_server.storage.text import storable_text
from matrix_server.workers.artifact_handlers import get_artifact_store
from matrix_server.workers.context import JobLost, job_lost
from matrix_server.workers.online_handlers import get_span_store
from matrix_server.workers.runner import on_final_failure, register

log = logging.getLogger(__name__)

DRIFT_JOB = "drift.report"
MAX_RESULT_BYTES = 5 * 1024 * 1024  # contract G4
LEASE_EXPIRED_MESSAGE = "worker lease expired: the report took too long or its worker stopped"
FAILED_MESSAGE = "the report could not be finished; create it again"


def _check() -> None:
    if job_lost():
        raise JobLost


def _storable(value: Any) -> Any:
    """Column names, categories and patterns come from the data: no NUL and no lone surrogate reaches the database."""
    if isinstance(value, str):
        return storable_text(value)
    if isinstance(value, dict):
        return {storable_text(k): _storable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_storable(v) for v in value]
    return value


def run_config(session: Session, project_id: str, config: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """`(summary, result)` of a stored config (sources pinned by `sources.resolve`). Leaves no transaction open."""
    options = {k: v for k, v in config.items() if k not in ("reference", "current")}
    sources = config["reference"], config["current"]
    reference, current = (
        load(session, project_id, source, store=get_artifact_store, span_store=get_span_store,
             columns=options.get("columns"), check=_check)
        for source in sources
    )
    if any(s["type"] == "traces" for s in sources):
        # The input and the output of a trace are texts, however few of them are distinct.
        columns = options.get("columns")
        tests = options.get("tests") or {}
        texts = [c for c in TRACE_TEXT_COLUMNS if (columns is None or c in columns) and tests.get(c, "auto") == "auto"]
        options["text_columns"] = list(dict.fromkeys([*(options.get("text_columns") or []), *texts]))
    # The options were validated with the request; the pinned sources are not the request's.
    parsed = DriftConfig.model_construct(**{**_DEFAULTS, **options})
    summary, result = engine.compare(reference, current, parsed, check=_check)
    summary, result = _storable(summary), _storable(result)
    if len(json.dumps(result, allow_nan=False)) > MAX_RESULT_BYTES:
        raise SourceError(f"the report is larger than {MAX_RESULT_BYTES} bytes: choose fewer columns with `columns`")
    return summary, result


_DEFAULTS: dict[str, Any] = {
    name: f.get_default(call_default_factory=True)
    for name, f in DriftConfig.model_fields.items()
    if name not in ("reference", "current")
}


def _set_status(session: Session, job: Job, report_id: str, **values: Any) -> None:
    """Write the status in a transaction of its own, so it shows while the job runs and survives its rollback. Nothing is
    written once another worker has claimed the job (each claim adds an attempt) or finished the report: this worker may
    have lost its lease without knowing it yet."""
    still_ours = select(Job.id).where(Job.id == job.id, Job.attempts == job.attempts).exists()
    with Session(bind=session.get_bind(), expire_on_commit=False) as side, side.begin():
        side.execute(
            update(DriftReport)
            .where(DriftReport.id == report_id, DriftReport.project_id == job.project_id,
                   DriftReport.status != "done", still_ours)
            .values(**values)
        )


@register(DRIFT_JOB)
def run_drift_report(session: Session, job: Job) -> None:
    report_id = (job.payload or {}).get("report_id")
    found = session.execute(
        select(DriftReport.id, DriftReport.status, DriftReport.config).where(
            DriftReport.id == report_id, DriftReport.project_id == job.project_id
        )
    ).first()
    session.rollback()  # release the read before the side session writes (SQLite locking)
    if found is None:
        log.warning("job %s: drift report not found, nothing to do", job.id)
        return
    if found.status == "done":
        log.info("job %s: drift report %s already done", job.id, found.id)
        return
    _set_status(session, job, found.id, status="running", started_at=utcnow(), error=None)
    try:
        summary, result = run_config(session, job.project_id, found.config)
        _check()
        # The job row first, as `projects.delete_project` does; the runner updates it right after this.
        session.execute(select(Job.id).where(Job.id == job.id).with_for_update())
        session.execute(
            update(DriftReport)
            .where(DriftReport.id == found.id, DriftReport.project_id == job.project_id)
            .values(status="done", summary=summary, result=result, error=None, finished_at=utcnow())
        )
    except JobLost:
        session.rollback()
        log.warning("job %s: lease lost, drift report %s left to its current owner", job.id, found.id)
        raise
    except Exception as exc:
        session.rollback()
        if job_lost():
            raise JobLost from exc
        final = isinstance(exc, SourceError) or job.attempts >= job.max_attempts
        log.error("drift report %s failed (attempt %d): %s", found.id, job.attempts, type(exc).__name__)
        _set_status(
            session, job, found.id,
            status="failed" if final else "queued",
            error=storable_text(str(exc)[:1000]) if isinstance(exc, SourceError)
            else f"internal error: {type(exc).__name__}",
            finished_at=utcnow() if final else None,
        )
        raise


@on_final_failure(DRIFT_JOB)
def settle_failed_report(session_factory: sessionmaker[Session], job: Job) -> None:
    """The job failed for good: a report still `queued` or `running` becomes `failed`."""
    report_id = (job.payload or {}).get("report_id")
    if not isinstance(report_id, str):
        return
    with session_factory() as session, session.begin():
        session.execute(
            update(DriftReport)
            .where(DriftReport.id == report_id, DriftReport.project_id == job.project_id,
                   DriftReport.status.in_(("queued", "running")))
            .values(
                status="failed", finished_at=utcnow(),
                error=LEASE_EXPIRED_MESSAGE if (job.error or "").startswith(jobs.LEASE_EXPIRED_ERROR) else FAILED_MESSAGE,
            )
        )
