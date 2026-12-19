"""Job worker: claims jobs from `storage.jobs` and dispatches them to registered handlers."""

from __future__ import annotations

import importlib
import logging
import threading
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Self

from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from matrix_server.storage import jobs
from matrix_server.storage.db import utcnow
from matrix_server.storage.models import Job
from matrix_server.workers import health as worker_health
from matrix_server.workers.context import JobContext, JobLost, current_job

log = logging.getLogger(__name__)

_NON_RETRYABLE_ERROR_NAMES = frozenset({"EngineUnavailable", "EgressError", "NonRetryableJobError"})


class NonRetryableJobError(RuntimeError):
    """Permanent job error: fail immediately without scheduling retries."""

    non_retryable = True


def _is_non_retryable(exc: Exception) -> bool:
    if bool(getattr(exc, "non_retryable", False)):
        return True
    return any(cls.__name__ in _NON_RETRYABLE_ERROR_NAMES for cls in type(exc).__mro__)

Handler = Callable[[Session, Job], None]
HANDLERS: dict[str, Handler] = {}

# Modules whose import registers handlers via `@register`; `run_worker` imports them at start-up.
HANDLER_MODULES: list[str] = [
    "matrix_server.workers.handlers",
    "matrix_server.workers.online_handlers",
    "matrix_server.workers.artifact_handlers",
    "matrix_server.workers.run_handlers",
    "matrix_server.workers.webhook_handlers",
    "matrix_server.workers.sweep_handlers",
    "matrix_server.workers.safety_handlers",
]


def load_handler_modules(modules: list[str] | None = None) -> None:
    for name in HANDLER_MODULES if modules is None else modules:
        importlib.import_module(name)


def register(kind: str) -> Callable[[Handler], Handler]:
    """Decorator: `@register("experiment.run") def handle(session, job): ...`."""

    def decorator(fn: Handler) -> Handler:
        if kind in HANDLERS and HANDLERS[kind] is not fn:
            raise ValueError(f"handler for job kind {kind!r} already registered")
        HANDLERS[kind] = fn
        return fn

    return decorator


# Hooks run once a job is failed for good (handler error on its last attempt, a non-retryable
# failure, or a lease that expired after the last attempt): `hook(session_factory, job)`, where `job`
# is a detached snapshot (kind, project_id, payload, attempts, error). Handlers register them to
# settle the state of the object the job was working on (e.g. mark an experiment `failed`).
FinalFailureHook = Callable[[sessionmaker[Session], Job], None]
FINAL_FAILURE_HOOKS: dict[str, list[FinalFailureHook]] = {}


def on_final_failure(kind: str) -> Callable[[FinalFailureHook], FinalFailureHook]:
    """Decorator: `@on_final_failure("experiment.run") def settle(session_factory, job): ...`."""

    def decorator(fn: FinalFailureHook) -> FinalFailureHook:
        hooks = FINAL_FAILURE_HOOKS.setdefault(kind, [])
        if fn not in hooks:
            hooks.append(fn)
        return fn

    return decorator


def run_final_failure_hooks(session_factory: sessionmaker[Session], job: Job) -> None:
    for hook in FINAL_FAILURE_HOOKS.get(job.kind, [])[:]:
        try:
            hook(session_factory, job)
        except Exception as exc:  # noqa: BLE001 - a hook must never stop the worker loop
            log.error("job %s: final-failure hook %s failed: %s", job.id,
                      getattr(hook, "__qualname__", repr(hook)), type(exc).__name__)


# JobContext of the job each slot (worker id) is running now, so a forced shutdown can tell the
# stragglers' handlers to stop before their jobs go back to the queue (review V1-ops-1).
_ACTIVE: dict[str, JobContext] = {}
_ACTIVE_LOCK = threading.Lock()


class _Heartbeat:
    """Renews the job lease every `lease_seconds / 3`; sets `ctx.lost` once the job is no longer ours."""

    def __init__(self, session_factory: sessionmaker[Session], ctx: JobContext, lease_seconds: float):
        self._factory = session_factory
        self._ctx = ctx
        self._interval = max(lease_seconds / 3, 0.01)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name=f"heartbeat-{ctx.job_id}", daemon=True)

    def __enter__(self) -> Self:
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        self._thread.join()

    def _loop(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                owned = jobs.heartbeat(self._factory, self._ctx.job_id, self._ctx.worker_id)
            except Exception as exc:  # noqa: BLE001 - transient DB error: retry on the next tick
                log.warning("job %s: lease renewal failed: %s", self._ctx.job_id, type(exc).__name__)
                continue
            if not owned:
                log.warning("job %s: lease lost (reclaimed or failed elsewhere)", self._ctx.job_id)
                self._ctx.lost.set()
                return


def run_once(
    session_factory: sessionmaker[Session],
    worker_id: str,
    lease_seconds: float = 300,
    kinds: list[str] | None = None,
) -> bool:
    """Process at most one job (of `kinds`, if given). Returns True if a job was claimed.

    The handler runs in its own transaction, which also marks the job done, so its writes and the
    status change commit together. Handler errors roll back and schedule a retry; unknown kinds fail
    without retry. A heartbeat thread renews the lease every `lease_seconds / 3`; if the job is lost
    meanwhile, the result is rolled back and the job is left to its new owner. Final failures run
    the `on_final_failure` hooks of the job kind.
    """
    job = jobs.claim(
        session_factory,
        worker_id,
        kinds=kinds,
        lease_seconds=lease_seconds,
        on_expired=lambda expired: run_final_failure_hooks(session_factory, expired),
    )
    if job is None:
        return False
    handler = HANDLERS.get(job.kind)
    if handler is None:
        log.error("job %s: no handler for kind %r", job.id, job.kind)
        error = f"no handler for job kind {job.kind!r}"
        if jobs.fail(session_factory, job.id, error, retry=False, worker_id=worker_id):
            job.error = error
            run_final_failure_hooks(session_factory, job)
        return True
    ctx = JobContext(job_id=job.id, worker_id=worker_id)
    token = current_job.set(ctx)
    with _ACTIVE_LOCK:
        _ACTIVE[worker_id] = ctx
    session = session_factory()
    try:
        with _Heartbeat(session_factory, ctx, lease_seconds):
            try:
                handler(session, job)
                if ctx.lost.is_set():
                    raise JobLost
                done = jobs.mark_done(session, job.id, worker_id)
                if done:
                    session.commit()
                else:
                    log.warning("job %s: lease lost before completion, discarding result", job.id)
                    session.rollback()
            except Exception as exc:
                session.rollback()
                if isinstance(exc, JobLost) or ctx.lost.is_set():
                    log.warning("job %s: lease lost, result discarded", job.id)
                    return True
                non_retryable = _is_non_retryable(exc)
                log.exception("job %s (%s) failed on attempt %d", job.id, job.kind, job.attempts)
                detail = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
                status = jobs.fail_status(
                    session_factory, job.id, detail, retry=not non_retryable, worker_id=worker_id
                )
                if status == "failed":
                    job.error = jobs._truncate(detail)
                    run_final_failure_hooks(session_factory, job)
    finally:
        session.close()
        current_job.reset(token)
        with _ACTIVE_LOCK:
            if _ACTIVE.get(worker_id) is ctx:
                del _ACTIVE[worker_id]
    return True


# Short housekeeping jobs the system slot takes, so a long benchmark or sandbox never holds them
# back (audit P-7): the stale-run reaper, the artifact GC and webhook deliveries.
SYSTEM_JOB_KINDS: tuple[str, ...] = ("runs.reaper", "artifacts.gc", "webhooks.deliver")


def _slot_loop(
    session_factory: sessionmaker[Session],
    worker_id: str,
    kinds: list[str] | None,
    poll_interval: float,
    stop_event: threading.Event,
    lease_seconds: float,
    died: list[BaseException] | None = None,
) -> None:
    try:
        while not stop_event.is_set():
            try:
                worked = run_once(session_factory, worker_id, lease_seconds=lease_seconds, kinds=kinds)
            except Exception:
                log.exception("worker %s: error while polling the job queue", worker_id)
                worked = False
            if not worked:
                stop_event.wait(poll_interval)
    except BaseException as exc:
        # Not an ordinary job error (those are caught above): a slot that dies must not leave the
        # worker running with fewer slots in silence. Stop them all; the process exits non-zero.
        log.critical("worker %s: slot died (%s); stopping the worker", worker_id, type(exc).__name__, exc_info=True)
        stop_event.set()
        if died is None:
            raise
        died.append(exc)


def _database_answers(session_factory: sessionmaker[Session]) -> bool:
    try:
        with session_factory() as session:
            session.execute(text("SELECT 1"))
        return True
    except Exception:  # noqa: BLE001 - any failure means "not healthy"
        return False


def _liveness_loop(
    session_factory: sessionmaker[Session],
    path: Path,
    interval: float,
    stop_event: threading.Event,
    slot_threads: list[threading.Thread],
) -> None:
    """Touch the liveness file while every slot thread is alive and the database answers (P-5)."""
    while not stop_event.is_set():
        if all(t.is_alive() for t in slot_threads) and _database_answers(session_factory):
            try:
                worker_health.touch(path)
            except OSError as exc:
                log.warning("worker liveness file not writable: %s", type(exc).__name__)
        stop_event.wait(interval)


def _mark_running_jobs_lost(worker_ids: list[str]) -> None:
    """Set `lost` on the jobs these slots are running: handlers polling `job_lost()` (and the pending
    cells of a thread pool) stop, and nothing they produce is committed."""
    with _ACTIVE_LOCK:
        for wid in worker_ids:
            ctx = _ACTIVE.get(wid)
            if ctx is not None:
                ctx.lost.set()


def _release_worker_jobs(session_factory: sessionmaker[Session], worker_ids: list[str]) -> int:
    """Hand back the jobs these slots still hold, for another worker to take at once instead of
    waiting for the lease to expire (P-8). The forced release does not spend an attempt."""
    with session_factory() as session, session.begin():
        rows = session.scalars(
            select(Job).where(Job.status == "running", Job.locked_by.in_(worker_ids)).with_for_update()
        ).all()
        for job in rows:
            job.status = "queued"
            job.locked_by = None
            job.locked_at = None
            job.run_after = utcnow()
            job.attempts = max(job.attempts - 1, 0)
        return len(rows)


def run_forever(
    session_factory: sessionmaker[Session],
    poll_interval: float = 1.0,
    stop_event: threading.Event | None = None,
    worker_id: str = "worker",
    slots: int = 1,
    system_slot: bool = False,
    kinds: list[str] | None = None,
    lease_seconds: float = 300,
    health_file: Path | str | None = None,
    health_interval: float = 5.0,
    shutdown_grace: float | None = None,
) -> int:
    """Loop until `stop_event` is set; each slot sleeps `poll_interval` when it finds no job.

    `slots` general slots run jobs at once (of `kinds`, if given), each in its own thread with its own
    worker id (`<worker_id>/<n>`), so every claim, heartbeat and completion is checked against the
    slot that holds the lease: a job is never run by two slots, here or in another process.
    `system_slot` adds one slot that only takes `SYSTEM_JOB_KINDS` (audit P-7). On stop, each slot
    finishes its current job and the call returns once all have; with `shutdown_grace` it waits at most
    that long, then marks the jobs still running lost, releases them to the queue and returns the
    number of slots still busy (audit P-8: the compose `stop_grace_period` must be longer, or the
    orchestrator SIGKILLs first). The caller must then end the process at once (`cli._finish_worker`):
    a straggler handler, or the executor threads it started, must not keep working on a job that
    another worker may already hold. Returns 0 after a clean stop. `health_file` is touched
    every `health_interval` seconds while the slots and the database are alive (audit P-5). A slot that
    dies on a `BaseException` stops the others, and the call raises."""
    stop_event = stop_event or threading.Event()
    lanes: list[tuple[str, list[str] | None]] = [
        (worker_id if slots == 1 and not system_slot else f"{worker_id}/{i}", kinds) for i in range(slots)
    ]
    if system_slot:
        lanes.append((f"{worker_id}/system", list(SYSTEM_JOB_KINDS)))
    log.info(
        "worker %s started: %d slot(s)%s, kinds: %s",
        worker_id,
        slots,
        " + system slot" if system_slot else "",
        ", ".join(kinds or sorted(HANDLERS)) or "none",
    )
    died: list[BaseException] = []
    threads = [
        threading.Thread(
            target=_slot_loop,
            args=(session_factory, wid, lane_kinds, poll_interval, stop_event, lease_seconds, died),
            name=f"worker-slot-{wid}",
            daemon=True,
        )
        for wid, lane_kinds in lanes
    ]
    for t in threads:
        t.start()
    if health_file is not None:
        threading.Thread(
            target=_liveness_loop,
            args=(session_factory, Path(health_file), health_interval, stop_event, threads),
            name="worker-liveness",
            daemon=True,
        ).start()
    deadline: float | None = None
    for t in threads:
        while t.is_alive():
            t.join(0.2)
            if deadline is None and stop_event.is_set() and shutdown_grace is not None:
                deadline = time.monotonic() + shutdown_grace
            if deadline is not None and time.monotonic() >= deadline:
                break
        if deadline is not None and time.monotonic() >= deadline:
            break
    stragglers = [t for t in threads if t.is_alive()]
    if stragglers:
        _mark_running_jobs_lost([wid for wid, _ in lanes])
        released = _release_worker_jobs(session_factory, [wid for wid, _ in lanes])
        log.warning(
            "worker %s: %d slot(s) still busy after %.0fs; released %d job(s) to the queue",
            worker_id, len(stragglers), shutdown_grace or 0, released,
        )
    if died:
        raise RuntimeError(f"worker {worker_id}: {len(died)} slot(s) died") from died[0]
    log.info("worker %s stopped", worker_id)
    return len(stragglers)
