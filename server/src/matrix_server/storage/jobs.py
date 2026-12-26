"""Job queue on the relational store (ADR-003).

PostgreSQL claims with `SELECT ... FOR UPDATE SKIP LOCKED`; SQLite (tests/dev) with a conditional
`UPDATE ... WHERE status = <observed>` whose rowcount tells whether this worker won the race.
The lease belongs to the worker that holds the job (F1, Z1-M3): the claim writes `lease_expires_at =
now + lease_seconds` with the claimer's own lease, and every `heartbeat` pushes it forward by the same
amount (the runner renews it every `lease_seconds / 3`). Other workers compare only `lease_expires_at`
with `now`, never their own lease setting, so workers with different `MATRIX_WORKER_LEASE_SECONDS` do
not take healthy jobs from each other. A `running` job whose lease expired is claimed again; once it has
used all its attempts it is marked `failed` instead. A job claimed before revision 0015 has no
`lease_expires_at` and keeps the old rule (`locked_at` against the claimer's lease) until its holder
renews it. Delivery is at-least-once: handlers must be idempotent.

Clock (R1 of ciclo 7, F1-L2): on PostgreSQL every lease time (`locked_at`, `lease_expires_at`, the `now` a
claim compares them with, the retry's `run_after`, a new job's `run_after`, with or without a `delay`) comes from
the database's clock, so workers on hosts whose clocks disagree still agree on when a lease ends. Since R2 of
ciclo 8 (R1-L3) it is `statement_timestamp()` written into the statements themselves (`_now`), not a separate
`SELECT` before each `enqueue`, `claim`, `heartbeat` and `fail_status`. SQLite is one file on one host: its own
clock.

Fairness (audit S-2): a claim does not take the oldest job of the whole queue. Among the projects that
have runnable work it picks the one with the fewest `running` jobs, then the one served least recently
(`max(locked_at)`, never-served first), and takes that project's oldest runnable job. A project that
queued hundreds of jobs therefore alternates with the others instead of making them wait for all of
its jobs, with one worker slot or many. `enqueue(..., quota=N)` refuses (`JobQuotaExceeded`) a job
when the project already has N open (`queued` or `running`) jobs of the `QUOTA_KINDS`; routes
answer 429.

Wake-up: on PostgreSQL `enqueue` also sends `NOTIFY matrix_jobs` when the job can run now. PostgreSQL delivers it when
the caller's transaction commits (never for one rolled back), and a worker that listens claims at once instead of
at its next poll. It is only a hint: jobs with a delay, retries and a lost notification wait for the poll, as before.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import DateTime, and_, func, or_, select, text, update
from sqlalchemy.orm import Session, object_session, sessionmaker
from sqlalchemy.sql.elements import ColumnElement

from matrix_server.storage.db import utcnow
from matrix_server.storage.models import Job

MAX_ERROR_CHARS = 2000
_SQLITE_CANDIDATES = 10
# Projects tried per claim, in fairness order (the next ones are used when every runnable job of the
# first is taken by a concurrent worker).
_FAIR_PROJECTS = 5
_QUOTA_LOCK_NS = 0x6D78_6A71  # "mxjq": pg_advisory_xact_lock(ns, hashtext(project_id))
NOTIFY_CHANNEL = "matrix_jobs"
OPEN_STATUSES = ("queued", "running")
# Kinds a user starts from a route (benchmark, model evaluation, sandbox, experiment, safety scan, drift report): only
# these count against the per-project quota. Follow-up and system jobs (online-eval scoring, webhook
# deliveries, purges, the reaper, the runs of a drift monitor) never do, so their backlog cannot lock a project out (review H1).
QUOTA_KINDS: frozenset[str] = frozenset(
    {"benchmark.run", "mlops.evaluate", "sandbox.run", "experiment.run", "safety.scan", "judge.calibrate",
     "synthetic.generate", "drift.report", "benchmark.run.lm_eval", "mlops.evaluate.lm_eval"}
)


class JobQuotaExceeded(Exception):
    """The project already has `limit` open jobs; the caller should answer 429."""

    def __init__(self, project_id: str, open_jobs: int, limit: int) -> None:
        super().__init__(f"project has {open_jobs} open jobs (limit {limit}); wait for some to finish")
        self.project_id = project_id
        self.open_jobs = open_jobs
        self.limit = limit


def db_now(session: Session) -> datetime:
    """Now by the database's clock on PostgreSQL (`statement_timestamp()`, one cheap query), else this host's.
    Called inside the caller's transaction (F1-L2, R1 of ciclo 7)."""
    if session.get_bind().dialect.name == "postgresql":
        value = session.scalar(select(func.statement_timestamp()))
        if isinstance(value, datetime):
            return value.astimezone(UTC) if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return utcnow()


Now = datetime | ColumnElement[datetime]


def _now(session: Session) -> Now:
    """The database's clock inside the statement on PostgreSQL (`statement_timestamp()`, no query of its own),
    this host's on SQLite (R2 of ciclo 8, R1-L3). Use it in SQL expressions and values, never in Python."""
    if session.get_bind().dialect.name == "postgresql":
        return func.statement_timestamp(type_=DateTime(timezone=True))
    return utcnow()


def cancel_queued(job: Job | None) -> bool:
    """Cancel a job that has not started (`queued`): `cancelled`, with no lease or holder left on it (F1 of
    ciclo 6, R1 of ciclo 7). A running job is left alone: its handler sees the cancellation and ends it.

    The change is one conditional `UPDATE ... WHERE status = 'queued'` in the caller's transaction, not the
    loaded object's status (Z1 of ciclo 7, R1-L1): a worker that claimed the job after the caller read it used
    to see it turned `cancelled` while running, with its lease and holder left on the row."""
    if job is None or job.status != "queued":
        return False
    session = object_session(job)
    if session is None:
        raise ValueError("cancel_queued needs a job loaded in a session")
    result = session.execute(
        update(Job)
        .where(Job.id == job.id, Job.status == "queued")
        .values(status="cancelled", lease_expires_at=None, locked_by=None, locked_at=None)
        .execution_options(synchronize_session=False)
    )
    session.expire(job)
    return result.rowcount == 1


def _truncate(error: str | None) -> str | None:
    return None if error is None else error[:MAX_ERROR_CHARS]


def enqueue(
    session: Session,
    project_id: str,
    kind: str,
    payload: dict[str, Any],
    run_after: datetime | None = None,
    max_attempts: int = 3,
    quota: int | None = None,
    delay: timedelta | None = None,
) -> Job:
    """Add a job in the caller's transaction (it becomes visible to workers on commit).

    It is runnable at `run_after` when given, else `delay` from now by the database's clock (the clock claims
    compare it with; the reaper and the artifact GC schedule their successors this way, R1-L2), else now.

    With `quota`, raise `JobQuotaExceeded` when the project already has that many open jobs of the
    `QUOTA_KINDS` (`open_job_count`). On
    PostgreSQL a transaction-scoped advisory lock per project serializes the count and the insert,
    so concurrent requests cannot overshoot it; on SQLite (single process, tests/dev) the count is
    best effort."""
    if quota is not None:
        if session.get_bind().dialect.name == "postgresql":
            session.execute(
                text("SELECT pg_advisory_xact_lock(:ns, hashtext(:k))"), {"ns": _QUOTA_LOCK_NS, "k": project_id}
            )
        open_jobs = open_job_count(session, project_id)
        if open_jobs >= quota:
            raise JobQuotaExceeded(project_id, open_jobs, quota)
    job = Job(
        project_id=project_id,
        kind=kind,
        payload=payload,
        status="queued",
        attempts=0,
        max_attempts=max_attempts,
        run_after=run_after if run_after is not None else _due(session, delay),  # the claims' clock (F1-L2)
    )
    session.add(job)
    session.flush()
    if run_after is None and not delay and session.get_bind().dialect.name == "postgresql":
        session.execute(text(f"NOTIFY {NOTIFY_CHANNEL}"))  # sent on commit; several in one transaction are one
    return job


def _due(session: Session, delay: timedelta | None) -> Now:
    now = _now(session)
    return now + delay if delay else now


def open_job_count(session: Session, project_id: str, kinds: frozenset[str] = QUOTA_KINDS) -> int:
    """Jobs of the project, of `kinds` (default: the `QUOTA_KINDS`), that are `queued` or `running`."""
    return int(
        session.scalar(
            select(func.count())
            .select_from(Job)
            .where(Job.project_id == project_id, Job.status.in_(OPEN_STATUSES), Job.kind.in_(kinds))
        )
        or 0
    )


def _lease_expired(now: Now, lease_seconds: float):
    """The lease of a `running` job has ended: `lease_expires_at` passed, written by its holder.

    The current code always writes `lease_expires_at` after `locked_at` (claim and heartbeat set both). A lease
    that is missing (a job claimed before revision 0015) or not after `locked_at` (left over from an earlier
    claim, then claimed or renewed by a worker still on the 0014 code, which only writes `locked_at`) is not the
    holder's: for those jobs the old rule (`locked_at` against this caller's lease) still holds, so mixed
    versions during a deploy do not take each other's healthy jobs."""
    cutoff = now - timedelta(seconds=lease_seconds)
    own_lease = Job.lease_expires_at > Job.locked_at
    return or_(
        and_(own_lease, Job.lease_expires_at < now),
        and_(or_(Job.lease_expires_at.is_(None), Job.lease_expires_at <= Job.locked_at), Job.locked_at < cutoff),
    )


def _claimable_branches(now: Now, lease_seconds: float, kinds: list[str] | None):
    """The two kinds of claimable job: queued and due, or running with an expired lease and attempts left."""
    branches = (
        and_(Job.status == "queued", Job.run_after <= now),
        and_(Job.status == "running", _lease_expired(now, lease_seconds), Job.attempts < Job.max_attempts),
    )
    if kinds:
        return tuple(and_(branch, Job.kind.in_(kinds)) for branch in branches)
    return branches


def _claimable(now: Now, lease_seconds: float, kinds: list[str] | None):
    return or_(*_claimable_branches(now, lease_seconds, kinds))


LEASE_EXPIRED_ERROR = "lease expired after last attempt"


def _expire_exhausted(session: Session, now: Now, lease_seconds: float) -> list[Job]:
    """Fail `running` jobs whose lease expired after their last attempt; returns those this call
    failed (each one is flipped by a conditional UPDATE, so concurrent workers never both report it)."""
    exhausted = and_(
        Job.status == "running", _lease_expired(now, lease_seconds), Job.attempts >= Job.max_attempts
    )
    ids = session.scalars(select(Job.id).where(exhausted).limit(100)).all()
    expired: list[Job] = []
    for job_id in ids:
        result = session.execute(
            update(Job)
            .where(Job.id == job_id, exhausted)
            .values(status="failed", error=LEASE_EXPIRED_ERROR, finished_at=now, lease_expires_at=None)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount == 1:
            job = session.get(Job, job_id, populate_existing=True)
            if job is not None:
                expired.append(job)
    return expired


def claim(
    session_factory: sessionmaker[Session],
    worker_id: str,
    kinds: list[str] | None = None,
    lease_seconds: float = 300,
    on_expired: Callable[[Job], None] | None = None,
) -> Job | None:
    """Atomically take a runnable job (or an expired lease) and mark it `running`: the oldest one of
    the fairest project (see the module docstring). The lease ends `lease_seconds` from now; `heartbeat`
    must renew it with the same length.

    `on_expired` is called (outside any transaction) for each job this call failed because its
    lease expired after the last attempt."""
    with session_factory() as session:
        with session.begin():
            now = _now(session)  # on PostgreSQL each statement reads the database's clock itself (R1-L3)
            expired = _expire_exhausted(session, now, lease_seconds)
        for job in expired:
            if on_expired is not None:
                on_expired(job)
        if session.get_bind().dialect.name == "postgresql":
            return _claim_postgres(session, worker_id, now, lease_seconds, kinds)
        return _claim_conditional(session, worker_id, now, lease_seconds, kinds)


def heartbeat(session_factory: sessionmaker[Session], job_id: str, worker_id: str, *, lease_seconds: float) -> bool:
    """Renew the lease of a running job until `lease_seconds` from now (the holder's own lease, the same
    length it claimed with); False when the job is no longer ours (reclaimed, failed, or done), in which
    case the caller must stop working on it. `locked_at` moves to now too, as before revision 0015, so a
    worker still on the 0014 code (which reads only `locked_at`) sees the job as healthy during a deploy."""
    with session_factory() as session, session.begin():
        now = _now(session)
        result = session.execute(
            update(Job)
            .where(Job.id == job_id, Job.status == "running", Job.locked_by == worker_id)
            .values(locked_at=now, lease_expires_at=now + timedelta(seconds=lease_seconds))
            .execution_options(synchronize_session=False)
        )
        return result.rowcount == 1


def _fair_projects(session: Session, now: Now, lease_seconds: float, kinds: list[str] | None) -> list[str]:
    """Projects with runnable work, fairest first: fewest `running` jobs, then least recently served
    (`max(locked_at)`; never served first), then oldest runnable job (S-2). Read-only, no locks."""
    heads = (
        select(Job.project_id.label("project_id"), func.min(Job.created_at).label("oldest"))
        .where(_claimable(now, lease_seconds, kinds))
        .group_by(Job.project_id)
        .subquery()
    )
    other = Job.__table__.alias("other")
    running = (
        select(func.count())
        .select_from(other)
        .where(other.c.status == "running", other.c.project_id == heads.c.project_id)
        .scalar_subquery()
    )
    served = select(func.max(other.c.locked_at)).where(other.c.project_id == heads.c.project_id).scalar_subquery()
    rows = session.execute(
        select(heads.c.project_id)
        .order_by(running.asc(), served.asc().nulls_first(), heads.c.oldest.asc(), heads.c.project_id)
        .limit(_FAIR_PROJECTS)
    ).scalars()
    return list(rows)


def _claim_postgres(
    session: Session, worker_id: str, now: Now, lease_seconds: float, kinds: list[str] | None
) -> Job | None:
    with session.begin():
        projects = _fair_projects(session, now, lease_seconds, kinds)
    for project_id in projects:
        with session.begin():
            # One query per branch (R-9, D1): the queued one is a range scan of `ix_jobs_queued_project_created`
            # that stops at the first row; an `OR` of the two made PostgreSQL sort the project's whole queue.
            # The oldest candidate wins; the other stays locked only until this short transaction commits.
            candidates = [
                session.scalars(
                    select(Job)
                    .where(branch, Job.project_id == project_id)
                    .order_by(Job.created_at)
                    .limit(1)
                    .with_for_update(skip_locked=True)
                ).first()
                for branch in _claimable_branches(now, lease_seconds, kinds)
            ]
            found = [c for c in candidates if c is not None]
            if not found:
                continue
            chosen = min(found, key=lambda c: (c.created_at, c.id))
            # One UPDATE ... RETURNING: the lease times come from the database's clock and are read back with the
            # row, so the returned job holds them without another query (R1-L3).
            job = session.scalars(
                update(Job)
                .where(Job.id == chosen.id)
                .values(
                    status="running",
                    locked_by=worker_id,
                    locked_at=now,
                    lease_expires_at=now + timedelta(seconds=lease_seconds),
                    attempts=Job.attempts + 1,
                )
                .returning(Job),
                execution_options={"populate_existing": True},
            ).one()
        return job
    return None


def _claim_conditional(
    session: Session, worker_id: str, now: Now, lease_seconds: float, kinds: list[str] | None
) -> Job | None:
    projects = _fair_projects(session, now, lease_seconds, kinds)
    session.rollback()
    for project_id in projects:
        candidates = session.scalars(
            select(Job.id)
            .where(_claimable(now, lease_seconds, kinds), Job.project_id == project_id)
            .order_by(Job.created_at)
            .limit(_SQLITE_CANDIDATES)
        ).all()
        session.rollback()
        for job_id in candidates:
            with session.begin():
                result = session.execute(
                    update(Job)
                    .where(Job.id == job_id, _claimable(now, lease_seconds, kinds))
                    .values(
                        status="running",
                        locked_by=worker_id,
                        locked_at=now,
                        lease_expires_at=now + timedelta(seconds=lease_seconds),
                        attempts=Job.attempts + 1,
                    )
                    .execution_options(synchronize_session=False)
                )
                if result.rowcount != 1:
                    continue
            return session.get(Job, job_id, populate_existing=True)
    return None


def mark_done(session: Session, job_id: str, worker_id: str | None = None) -> bool:
    """Mark a running job done in the caller's transaction; False if it is no longer ours."""
    cond = [Job.id == job_id, Job.status == "running"]
    if worker_id is not None:
        cond.append(Job.locked_by == worker_id)
    result = session.execute(
        update(Job)
        .where(*cond)
        .values(status="done", finished_at=_now(session), error=None, lease_expires_at=None)
        .execution_options(synchronize_session=False)
    )
    return result.rowcount == 1


def complete(session_factory: sessionmaker[Session], job_id: str, worker_id: str | None = None) -> bool:
    with session_factory() as session, session.begin():
        return mark_done(session, job_id, worker_id)


def fail(
    session_factory: sessionmaker[Session],
    job_id: str,
    error: str,
    retry: bool = True,
    worker_id: str | None = None,
) -> bool:
    """Record a failure: back to `queued` after `2**attempts` seconds while attempts remain,
    otherwise (or with `retry=False`) `failed`. False if the job is no longer ours."""
    return fail_status(session_factory, job_id, error, retry=retry, worker_id=worker_id) is not None


def fail_status(
    session_factory: sessionmaker[Session],
    job_id: str,
    error: str,
    retry: bool = True,
    worker_id: str | None = None,
) -> str | None:
    """Like `fail`, returning the new status (`queued` or `failed`), or None if not ours."""
    with session_factory() as session, session.begin():
        job = session.scalars(
            select(Job).where(Job.id == job_id).with_for_update()
        ).first()
        if job is None or job.status != "running":
            return None
        if worker_id is not None and job.locked_by != worker_id:
            return None
        now = _now(session)
        job.error = _truncate(error)
        if retry and job.attempts < job.max_attempts:
            job.status = "queued"
            job.run_after = now + timedelta(seconds=2**job.attempts)
            job.locked_by = None
            job.locked_at = None
        else:
            job.status = "failed"
            job.finished_at = now
        job.lease_expires_at = None
        return job.status
