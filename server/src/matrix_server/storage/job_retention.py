"""Retention of the `jobs` table (audit P-9).

Every job leaves its row behind when it ends, and the `runs.reaper` alone adds one per minute. Finished
jobs past their retention are deleted here; `runs.reaper` calls `purge_until_empty` every minute, which deletes
bounded batches until none is left (D1: it used to stop at one batch of 1000), at most `MAX_PURGE_BATCHES`
per call, so the table stays at roughly a retention window of rows.

- `done` and `cancelled`: `DONE_RETENTION` (7 days). A cancelled job has no `finished_at`; its
  `created_at` counts.
- `failed`: `FAILED_RETENTION` (30 days), kept longer to diagnose them.
- `queued` and `running` are never touched.

The search uses the partial indexes `ix_jobs_finished_purge` (`status, finished_at, created_at`) and
`ix_jobs_unfinished_purge` (`status, created_at` where `finished_at IS NULL`), over finished jobs (revision
0013): per status, "`finished_at` before the cutoff" and "no `finished_at`, `created_at` before
it", each ordered by that column, so each is a range scan that stops at the batch size (oldest first). One
`coalesce(...)` or an `OR` of the branches is served by no index, and PostgreSQL estimates the `finished_at` range
over every status (failed jobs are kept longer), which made it pick a full scan of `jobs`.

The domain rows that point at a job (`safety_scans.job_id`, `benchmark_runs.job_id`) treat a missing job
as finished. The claim logic is in `storage.jobs`; this module only deletes.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import and_, delete, or_, select
from sqlalchemy.orm import Session

from matrix_server.storage.db import utcnow
from matrix_server.storage.models import Job

DONE_RETENTION = timedelta(days=7)
FAILED_RETENTION = timedelta(days=30)
PURGE_BATCH = 1000
MAX_PURGE_BATCHES = 50  # at most 50 thousand rows a minute: a backlog drains over a few calls


def _ended_before(statuses: tuple[str, ...], cutoff: datetime):
    """`coalesce(finished_at, created_at) < cutoff`, written so `ix_jobs_finished_purge` serves it."""
    return and_(
        Job.status.in_(statuses),
        or_(Job.finished_at < cutoff, and_(Job.finished_at.is_(None), Job.created_at < cutoff)),
    )


def _expired(now: datetime):
    return or_(
        _ended_before(("done", "cancelled"), now - DONE_RETENTION),
        _ended_before(("failed",), now - FAILED_RETENTION),
    )


def _expired_branches(now: datetime):
    """The index-friendly pieces of `_expired`, each with the column it is ordered by."""
    for statuses, retention in ((("done", "cancelled"), DONE_RETENTION), (("failed",), FAILED_RETENTION)):
        cutoff = now - retention
        for status in statuses:
            yield and_(Job.status == status, Job.finished_at < cutoff), Job.finished_at
            yield and_(Job.status == status, Job.finished_at.is_(None), Job.created_at < cutoff), Job.created_at


def purge_finished_jobs(session: Session, now: datetime | None = None, limit: int = PURGE_BATCH) -> int:
    """Delete up to `limit` finished jobs past their retention; returns how many. Idempotent and safe to
    run concurrently (a row deleted by another caller is simply not counted). The caller commits."""
    now = now or utcnow()
    ids: list[str] = []
    for condition, order in _expired_branches(now):
        if len(ids) >= limit:
            break
        ids.extend(session.scalars(select(Job.id).where(condition).order_by(order).limit(limit - len(ids))).all())
    if not ids:
        return 0
    result = session.execute(
        delete(Job).where(Job.id.in_(ids), _expired(now)).execution_options(synchronize_session=False)
    )
    return int(result.rowcount or 0)


def purge_until_empty(
    session: Session,
    now: datetime | None = None,
    limit: int = PURGE_BATCH,
    max_batches: int = MAX_PURGE_BATCHES,
) -> int:
    """`purge_finished_jobs` in a loop until a batch comes back short (nothing left past its retention) or
    `max_batches` ran; returns how many were deleted. Same transaction, committed by the caller: finished jobs
    are never updated again, so holding their row locks until then blocks nobody."""
    now = now or utcnow()
    total = 0
    for _ in range(max_batches):
        deleted = purge_finished_jobs(session, now, limit)
        total += deleted
        if deleted < limit:
            break
    return total
