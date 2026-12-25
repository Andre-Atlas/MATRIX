"""Jobs `drift.report` (D1 of the ciclo 11), which reads the two sources of a report, compares them and stores the result,
and `drift.tick` (D2), which does the same for a monitor and then updates its state (`drift.monitors`).

Follows `judge.calibrate`: a finished report is skipped, a lost lease stops the work without touching the row, what
cannot be fixed by trying again fails at once with a message for the user, and any other error is recorded by its type
only and retried by the queue. A tick differs in one thing: a source that cannot be used fails its report, not the job,
because the monitor goes on."""

from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from matrix_server import audit
from matrix_server.drift import embedding, engine, monitors
from matrix_server.drift.config import DriftConfig, MonitorConfig
from matrix_server.drift.sources import TRACE_TEXT_COLUMNS, SourceError, load, pin
from matrix_server.egress.local_models import (
    aggregate_success_audit,
    get_local_model_settings,
    log_unrecorded_successes,
    resolve_local_model_base_url,
)
from matrix_server.storage import jobs
from matrix_server.storage.db import utcnow
from matrix_server.storage.models import DriftMonitor, DriftReport, Job
from matrix_server.storage.text import storable_text
from matrix_server.vectors.embeddings import embed_texts_ollama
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
    """`(summary, result)` of a stored config (sources pinned by `sources.resolve`). Leaves no transaction open. The
    embeddings are compared too when the config asks for it, which only a monitor's does."""
    options = {k: v for k, v in config.items() if k not in ("reference", "current")}
    with_embedding = options.pop("embedding", False)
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
    if with_embedding:
        _add_embedding(session, project_id, summary, result, reference, current, parsed.alpha)
    summary, result = _storable(summary), _storable(result)
    if len(json.dumps(result, allow_nan=False)) > MAX_RESULT_BYTES:
        raise SourceError(f"the report is larger than {MAX_RESULT_BYTES} bytes: choose fewer columns with `columns`")
    return summary, result


def _add_embedding(
    session: Session, project_id: str, summary: dict[str, Any], result: dict[str, Any], reference: Any, current: Any,
    alpha: float,
) -> None:
    """Embedding drift with the local model, with one audit row for all its calls (as `/vectors/drift` does)."""
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)
    settings = get_local_model_settings()
    configured = resolve_local_model_base_url(settings) is not None

    def embed(texts: list[str]) -> list[list[float]]:
        return embed_texts_ollama(texts, project_id=project_id, session_factory=factory, settings=settings)

    with aggregate_success_audit() as tally:
        try:
            embedding.add(summary, result, reference, current, alpha=alpha, embed=embed if configured else None,
                          model=settings.local_embed_model, check=_check)
        finally:
            if tally.requests:
                try:
                    with factory() as side, side.begin():
                        audit.record(side, action="vectors.embed", project_id=project_id, target="local-model", detail={
                            "purpose": "embedding", "local": True, "requests": tally.requests, "route": monitors.TICK_JOB})
                except Exception as exc:  # noqa: BLE001 - logged at ERROR by the helper; the report does not depend on it
                    log_unrecorded_successes(tally.requests, action="vectors.embed", project_id=project_id,
                                             route=monitors.TICK_JOB, error=exc)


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


# --- monitors -------------------------------------------------------------------------------------


def _open_report(session: Session, job: Job, monitor: Any, config: dict[str, Any]) -> None:
    """The report of this run, `running` while it lasts. It has the job's id, so a second attempt finds the first one's."""
    values = {"config": config, "status": "running", "error": None, "started_at": utcnow(), "finished_at": None}
    with Session(bind=session.get_bind(), expire_on_commit=False) as side, side.begin():
        ours = select(Job.id).where(Job.id == job.id, Job.status == "running", Job.attempts == job.attempts)
        if side.scalar(ours.with_for_update()) is None:  # settled or taken over while this worker was asleep
            raise JobLost
        # A monitor deleted meanwhile takes its reports with it: nothing to open.
        if side.scalar(select(DriftMonitor.id).where(DriftMonitor.id == monitor.id).with_for_update(read=True, key_share=True)) is None:
            return
        found = side.execute(update(DriftReport).where(DriftReport.id == job.id, DriftReport.status != "done").values(**values))
        if not found.rowcount:
            side.add(DriftReport(id=job.id, project_id=job.project_id, monitor_id=monitor.id, name=monitor.name,
                                 created_by=monitor.created_by, **values))


@register(monitors.TICK_JOB)
def run_monitor(session: Session, job: Job) -> None:
    monitor_id = (job.payload or {}).get("monitor_id")
    monitor = session.execute(
        select(DriftMonitor.id, DriftMonitor.name, DriftMonitor.config, DriftMonitor.enabled, DriftMonitor.job_id,
               DriftMonitor.created_by)
        .where(DriftMonitor.id == monitor_id, DriftMonitor.project_id == job.project_id)
    ).first()
    if monitor is None or not monitor.enabled or monitor.job_id != job.id:
        session.rollback()
        log.info("job %s: not the next run of an active drift monitor, nothing to do", job.id)
        return
    summary = result = error = None
    try:
        try:
            pinned = pin(session, job.project_id, MonitorConfig.model_validate(monitor.config), utcnow())
        finally:
            session.rollback()  # release the reads before the side session writes (SQLite locking)
        _open_report(session, job, monitor, pinned)
        summary, result = run_config(session, job.project_id, pinned)
        _check()
    except SourceError as exc:
        session.rollback()
        if job_lost():
            raise JobLost from exc
        error = storable_text(str(exc)[:1000])
        log.warning("drift monitor %s: a source cannot be used, no result this time", monitor.id)
        opened = session.scalar(select(DriftReport.id).where(DriftReport.id == job.id)) is not None
        session.rollback()
        if not opened:
            _open_report(session, job, monitor, monitor.config)
    except JobLost:
        session.rollback()
        log.warning("job %s: lease lost, drift monitor %s left to its current owner", job.id, monitor.id)
        raise
    except Exception as exc:
        session.rollback()
        if job_lost():
            raise JobLost from exc
        log.error("drift monitor %s: run failed (attempt %d): %s", monitor.id, job.attempts, type(exc).__name__)
        if job.attempts < job.max_attempts:  # the last one is settled by the hook below
            _set_status(session, job, job.id, status="queued", error=f"internal error: {type(exc).__name__}")
        raise
    monitors.finish_run(session, job, monitor.id, monitor.config, summary=summary, result=result, error=error)


@on_final_failure(monitors.TICK_JOB)
def settle_failed_run(session_factory: sessionmaker[Session], job: Job) -> None:
    """The run failed for good: its report says so, and the next one is queued."""
    monitor_id = (job.payload or {}).get("monitor_id")
    if not isinstance(monitor_id, str):
        return
    lease = (job.error or "").startswith(jobs.LEASE_EXPIRED_ERROR)
    with session_factory() as session, session.begin():
        monitors.finish_run(session, job, monitor_id, {}, error=(
            LEASE_EXPIRED_MESSAGE if lease else "the run could not be finished; the monitor tries again at its next time"))
