"""Drift monitors (D2 of the ciclo 11): when each one runs next, and what a finished run changes.

One `drift.tick` job per monitor is open at a time. `DriftMonitor.job_id` names it, and any other tick does nothing. The
next job is queued when a run ends, in the transaction that stores its result, `every_minutes` from then by the database's
clock: a computer that slept through ten runs does one when it wakes up. A run that dies for good queues the next one from
its final-failure hook, and `rearm_lost` (every minute, with `runs.reaper`) covers what that hook could not.

A drift alerts when it starts, not at each run. The state is kept per rule, since each has its own `min_share`: the newest
`DriftMonitorEvent` of the rule says whether it already fired. A run without a verdict (too little data, also in just the
column that drifted, a failure, or the local model down when the drift was in the embeddings) changes no state.

Locks: everything that changes a monitor takes `lock` first, then the job row, then the monitor's."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, exists, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from matrix_server import rules
from matrix_server.storage import jobs
from matrix_server.storage.db import as_utc, utcnow
from matrix_server.storage.locks import DRIFT_MONITOR_LOCK_NS, xact_lock
from matrix_server.storage.models import Alert, DriftMonitor, DriftMonitorEvent, DriftReport, Job, Rule

log = logging.getLogger(__name__)

TICK_JOB = "drift.tick"
TICK_ATTEMPTS = 3
MAX_MONITORS_PER_PROJECT = 50
REPORTS_KEPT = 200  # per monitor (two days at the shortest interval), and as many more that an alert links to
ALERTED_REPORT_RETENTION = timedelta(days=90)  # a report an alert links to is kept this long
STOPPED_MESSAGE = "the run was stopped before it ended"
DRIFT, NORMAL = "drift", "normal"
RECOVERED = "recovered"


def lock(session: Session, monitor_id: str) -> None:
    xact_lock(session, DRIFT_MONITOR_LOCK_NS, monitor_id)


# --- scheduling -----------------------------------------------------------------------------------


def _lock_job(session: Session, job_id: str | None) -> Job | None:
    if job_id is None:
        return None
    return session.scalars(
        select(Job).where(Job.id == job_id).with_for_update().execution_options(populate_existing=True)
    ).first()


def _close_report(session: Session, monitor: DriftMonitor) -> None:
    """The report of a run that will not go on (cancelled between two attempts, or whose worker died) stops waiting."""
    session.execute(
        update(DriftReport)
        .where(DriftReport.id == monitor.job_id, DriftReport.monitor_id == monitor.id,
               DriftReport.status.in_(("queued", "running")))
        .values(status="failed", error=STOPPED_MESSAGE, finished_at=utcnow())
        .execution_options(synchronize_session=False)
    )


def _enqueue(session: Session, monitor: DriftMonitor, delay: timedelta) -> None:
    _close_report(session, monitor)
    job = jobs.enqueue(session, monitor.project_id, TICK_JOB, {"monitor_id": monitor.id}, delay=delay,
                       max_attempts=TICK_ATTEMPTS)
    monitor.job_id = job.id


def reschedule(session: Session, monitor: DriftMonitor, delay: timedelta = timedelta(0)) -> None:
    """Move the next run to `delay` from now. A run in progress is left alone: it queues the next one when it ends, with
    the settings of that moment. The caller holds `lock`."""
    job = _lock_job(session, monitor.job_id)
    if job is not None and job.status == "running":
        return
    jobs.cancel_queued(job)
    _enqueue(session, monitor, delay)


def cancel(session: Session, monitor: DriftMonitor) -> None:
    """Drop the queued run. One in progress finds the monitor off or gone when it ends. The caller holds `lock`."""
    if jobs.cancel_queued(_lock_job(session, monitor.job_id)):
        _close_report(session, monitor)


def until_next(session: Session, monitor: DriftMonitor) -> timedelta:
    """How long until the monitor is due, from when its last run ended."""
    last = session.execute(
        select(DriftReport.finished_at, DriftReport.created_at).where(DriftReport.id == monitor.last_report_id)
    ).first()
    if last is None:
        return timedelta(0)
    due = as_utc(last.finished_at or last.created_at) + timedelta(minutes=monitor.every_minutes)
    return max(due - utcnow(), timedelta(0))


def rearm(session: Session, monitor_id: str, delay: timedelta | None = None) -> bool:
    """Queue a run of an enabled monitor that has none open. True if it did."""
    lock(session, monitor_id)
    monitor = session.get(DriftMonitor, monitor_id, populate_existing=True)
    if monitor is None or not monitor.enabled:
        return False
    job = _lock_job(session, monitor.job_id)
    if job is not None and job.status in jobs.OPEN_STATUSES:
        return False
    _enqueue(session, monitor, until_next(session, monitor) if delay is None else delay)
    return True


def rearm_lost(session_factory: sessionmaker[Session]) -> int:
    """Queue a run of each enabled monitor whose job ended without leaving the next one. Returns how many."""
    with session_factory() as session:
        lost = session.scalars(
            select(DriftMonitor.id)
            .outerjoin(Job, Job.id == DriftMonitor.job_id)
            .where(DriftMonitor.enabled.is_(True), or_(Job.id.is_(None), Job.status.not_in(jobs.OPEN_STATUSES)))
            .order_by(DriftMonitor.id)
        ).all()
    armed = 0
    for monitor_id in lost:
        with session_factory() as session, session.begin():
            armed += rearm(session, monitor_id)
    return armed


# --- the end of a run -----------------------------------------------------------------------------


def finish_run(
    session: Session, job: Job, monitor_id: str, config: dict[str, Any], *,
    summary: dict[str, Any] | None = None, result: dict[str, Any] | None = None, error: str | None = None,
) -> None:
    """Store the outcome of the run `job` (its report has the same id), update the state, fire the rules and queue the next
    run, in the caller's transaction. `config` is the monitor's config when the run started ({}: it did not get that far):
    the outcome of an older one says nothing about the monitor as it is now, which then runs at once."""
    lock(session, monitor_id)
    _lock_job(session, job.id)
    monitor = session.scalars(
        select(DriftMonitor).where(DriftMonitor.id == monitor_id, DriftMonitor.project_id == job.project_id)
        .with_for_update().execution_options(populate_existing=True)
    ).first()
    if monitor is None:
        log.info("job %s: drift monitor deleted during its run", job.id)
        return
    now = utcnow()
    stored = session.execute(
        update(DriftReport).where(DriftReport.id == job.id, DriftReport.monitor_id == monitor.id)
        .values(status="failed" if error else "done", summary=summary, result=result, error=error, finished_at=now)
    )
    if monitor.job_id != job.id:
        return
    if stored.rowcount:  # a run that died before it could open its report has none
        monitor.last_report_id = job.id
    if monitor.enabled:
        outdated = bool(config) and monitor.config != config
        if summary is not None and not outdated:
            _apply(session, monitor, job.id, summary, result or {}, now)
        _enqueue(session, monitor, timedelta(0) if outdated else timedelta(minutes=monitor.every_minutes))
    session.flush()
    prune_reports(session, monitor, now)


def _has_verdict(session: Session, monitor: DriftMonitor, summary: dict[str, Any], result: dict[str, Any]) -> bool:
    if summary.get("share") is None:
        return False
    if monitor.state != DRIFT:
        return True
    # A drift is not over because this run could not look at the column that had it: too few values in it now, or, when
    # it was seen in the embeddings, a local model that did not answer.
    before = session.scalar(select(DriftReport.summary).where(DriftReport.id == monitor.state_report_id)) or {}
    few = {c.get("name") for c in result.get("columns") or [] if c.get("verdict") == "insufficient_data"}
    unseen = few & set(before.get("drifted_columns") or [])
    if (summary.get("embedding") or {}).get("status") == "unavailable":
        unseen |= set((before.get("embedding") or {}).get("drifted_columns") or [])
    return not (unseen - set(summary.get("drifted_columns") or []))


def _apply(
    session: Session, monitor: DriftMonitor, report_id: str, summary: dict[str, Any], result: dict[str, Any], now: datetime
) -> None:
    if not _has_verdict(session, monitor, summary, result):
        return
    share = float(summary["share"])
    state = DRIFT if share > 0 else NORMAL
    changed = state != monitor.state
    if changed and (state == DRIFT or monitor.state is not None):  # the first normal run is not a recovery
        session.add(DriftMonitorEvent(
            project_id=monitor.project_id, monitor_id=monitor.id, rule_id=None, report_id=report_id, share=share,
            kind=DRIFT if state == DRIFT else RECOVERED, created_at=now,
        ))
    if changed:
        monitor.state, monitor.state_since = state, now
    monitor.state_report_id = report_id
    rules.evaluate_on_drift(session, monitor, report_id, summary, now)
    if state == NORMAL:  # also the alerts of rules deleted meanwhile
        session.execute(
            update(Alert).where(Alert.drift_monitor_id == monitor.id, Alert.resolved_at.is_(None))
            .values(resolved_at=now).execution_options(synchronize_session=False)
        )


def prune_reports(session: Session, monitor: DriftMonitor, now: datetime) -> None:
    """Keep the newest `REPORTS_KEPT` reports of the monitor, the one its state comes from and, for a while, as many of
    those an alert links to."""
    alerted = exists().where(Alert.drift_report_id == DriftReport.id)
    nth = (
        select(DriftReport.created_at).where(DriftReport.monitor_id == monitor.id)
        .order_by(DriftReport.created_at.desc()).offset(REPORTS_KEPT - 1).limit(1)
    )
    oldest_kept = session.scalar(nth)
    if oldest_kept is None:
        return
    alerted_from = now - ALERTED_REPORT_RETENTION
    if (oldest_alerted := as_utc(session.scalar(nth.where(alerted)))) is not None:
        alerted_from = max(alerted_from, oldest_alerted)
    session.execute(
        delete(DriftReport).where(
            DriftReport.monitor_id == monitor.id, DriftReport.created_at < oldest_kept,
            DriftReport.id.is_distinct_from(monitor.state_report_id),
            or_(~alerted, DriftReport.created_at < alerted_from),
        ).execution_options(synchronize_session=False)
    )


def disable_rules_of(session: Session, monitor: DriftMonitor) -> int:
    """Turn off the rules on a monitor that is going away: they could never fire again. Returns how many."""
    found = [
        r for r in session.scalars(select(Rule).where(Rule.project_id == monitor.project_id, Rule.enabled.is_(True)))
        if (rules.drift_condition(r) or {}).get("monitor_id") == monitor.id
    ]
    for rule in found:
        rule.enabled = False
    return len(found)
