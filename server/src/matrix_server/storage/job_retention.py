"""Retention of the `jobs` table (audit P-9).

Every job leaves its row behind when it ends, and the `runs.reaper` alone adds one per minute. Finished
jobs past their retention are deleted here, a bounded batch per call; `runs.reaper` calls it every
minute, so the table stays at roughly a retention window of rows.

- `done` and `cancelled`: `DONE_RETENTION` (7 days). A cancelled job has no `finished_at`; its
  `created_at` counts.
- `failed`: `FAILED_RETENTION` (30 days), kept longer to diagnose them.
- `queued` and `running` are never touched.

The domain rows that point at a job (`safety_scans.job_id`, `benchmark_runs.job_id`) treat a missing job
as finished. The claim logic is in `storage.jobs`; this module only deletes.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.orm import Session

from matrix_server.storage.db import utcnow
from matrix_server.storage.models import Job

DONE_RETENTION = timedelta(days=7)
FAILED_RETENTION = timedelta(days=30)
PURGE_BATCH = 1000


def _expired(now: datetime):
    ended = func.coalesce(Job.finished_at, Job.created_at)
    done_cutoff, failed_cutoff = now - DONE_RETENTION, now - FAILED_RETENTION
    return or_(
        and_(Job.status.in_(("done", "cancelled")), ended < done_cutoff),
        and_(Job.status == "failed", ended < failed_cutoff),
    )


def purge_finished_jobs(session: Session, now: datetime | None = None, limit: int = PURGE_BATCH) -> int:
    """Delete up to `limit` finished jobs past their retention; returns how many. Idempotent and safe to
    run concurrently (a row deleted by another caller is simply not counted). The caller commits."""
    now = now or utcnow()
    ids = session.scalars(select(Job.id).where(_expired(now)).limit(limit)).all()
    if not ids:
        return 0
    result = session.execute(
        delete(Job).where(Job.id.in_(ids), _expired(now)).execution_options(synchronize_session=False)
    )
    return int(result.rowcount or 0)
