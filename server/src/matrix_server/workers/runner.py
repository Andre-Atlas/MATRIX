"""Job worker: claims jobs from `storage.jobs` and dispatches them to registered handlers."""

from __future__ import annotations

import importlib
import logging
import threading
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any, Self

from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from matrix_server import metrics
from matrix_server.storage import jobs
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
    "matrix_server.workers.calibration_handlers",
    "matrix_server.workers.synthetic_handlers",
    "matrix_server.workers.drift_handlers",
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


# The job each slot of this process is running, by slot worker id: `run_forever` flags them lost when the
# shutdown grace runs out, so their handlers stop and clean up (a sandbox removes its container) before the
# jobs go back to the queue (Z1-L14 of the ciclo 4).
_ACTIVE: dict[str, JobContext] = {}
_ACTIVE_LOCK = threading.Lock()


def _flag_active_jobs(worker_ids: list[str]) -> int:
    """Set `lost` on the jobs these slots are running; returns how many were flagged."""
    with _ACTIVE_LOCK:
        contexts = [_ACTIVE[wid] for wid in worker_ids if wid in _ACTIVE]
    for ctx in contexts:
        ctx.lost.set()
    return len(contexts)


def busy_slots_by_lane() -> dict[str, int]:
    """Slots of this process running a job now, by lane (`metrics.WORKER_SLOTS_BUSY`, M1 of ciclo 7)."""
    with _ACTIVE_LOCK:
        ids = list(_ACTIVE)
    counts = {"general": 0, "system": 0}
    for wid in ids:
        counts["system" if wid.endswith("/system") else "general"] += 1
    return counts


@metrics.never_raise
def _count_job(kind: str, outcome: str, started: float | None = None) -> None:
    label = metrics.worker_kind_label(kind)
    metrics.WORKER_JOBS.inc(kind=label, outcome=outcome)
    if started is not None:
        metrics.WORKER_JOB_DURATION.observe(time.monotonic() - started, kind=label)


class _Heartbeat:
    """Renews the job lease every `lease_seconds / 3`, for `lease_seconds` each time (the lease this worker
    claimed with, F1); sets `ctx.lost` once the job is no longer ours."""

    def __init__(self, session_factory: sessionmaker[Session], ctx: JobContext, lease_seconds: float):
        self._factory = session_factory
        self._ctx = ctx
        self._lease_seconds = lease_seconds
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
                owned = jobs.heartbeat(
                    self._factory, self._ctx.job_id, self._ctx.worker_id, lease_seconds=self._lease_seconds
                )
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
            _count_job(job.kind, "failed")
            run_final_failure_hooks(session_factory, job)
        return True
    started = time.monotonic()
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
                    _count_job(job.kind, "done", started)
                else:
                    log.warning("job %s: lease lost before completion, discarding result", job.id)
                    session.rollback()
                    _count_job(job.kind, "lost", started)
            except Exception as exc:
                session.rollback()
                if isinstance(exc, JobLost) or ctx.lost.is_set():
                    log.warning("job %s: lease lost, result discarded", job.id)
                    _count_job(job.kind, "lost", started)
                    return True
                non_retryable = _is_non_retryable(exc)
                log.exception("job %s (%s) failed on attempt %d", job.id, job.kind, job.attempts)
                detail = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
                status = jobs.fail_status(
                    session_factory, job.id, detail, retry=not non_retryable, worker_id=worker_id
                )
                outcome = {"failed": "failed", "queued": "retry"}.get(str(status), "lost")
                _count_job(job.kind, outcome, started)
                if status == "failed":
                    job.error = jobs._truncate(detail)
                    run_final_failure_hooks(session_factory, job)
    finally:
        with _ACTIVE_LOCK:
            if _ACTIVE.get(worker_id) is ctx:
                del _ACTIVE[worker_id]
        session.close()
        current_job.reset(token)
    return True


# Short housekeeping jobs the system slot takes, so a long benchmark or sandbox never holds them
# back (audit P-7): the stale-run reaper, the artifact GC and webhook deliveries.
SYSTEM_JOB_KINDS: tuple[str, ...] = ("runs.reaper", "artifacts.gc", "webhooks.deliver", "webhooks.rule_deliver")


class _Wake:
    """Wakes the idle slots of this process when a job is queued. A slot reads `generation` before it looks at the
    queue, so a job queued between that look and the wait is not missed."""

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self.generation = 0

    def set(self) -> None:
        with self._changed:
            self.generation += 1
            self._changed.notify_all()

    def wait(self, seen: int, timeout: float) -> None:
        with self._changed:
            self._changed.wait_for(lambda: self.generation != seen, timeout)


_LISTEN_RETRY_SECONDS = 5.0
_LISTEN_STOP_CHECK_SECONDS = 1.0


def _listen_loop(engine: Engine, wake: _Wake, stop_event: threading.Event) -> None:
    """Wake the slots on each `NOTIFY` of `jobs.enqueue`, on a connection of its own (outside the pool). While the
    connection is down the slots find jobs at their next poll, as without this thread."""
    while not stop_event.is_set():
        try:
            pooled = engine.raw_connection()
            connection: Any = pooled.driver_connection
            pooled.detach()
            try:
                connection.rollback()
                connection.autocommit = True
                connection.execute(f"LISTEN {jobs.NOTIFY_CHANNEL}")
                wake.set()  # a job queued while nobody listened
                while not stop_event.is_set():
                    for _ in connection.notifies(timeout=_LISTEN_STOP_CHECK_SECONDS):
                        wake.set()
                        if stop_event.is_set():
                            break
            finally:
                pooled.close()
        except Exception as exc:  # noqa: BLE001 - the poll still finds the jobs
            log.warning("worker: not listening for new jobs (%s); polling until it reconnects", type(exc).__name__)
            stop_event.wait(_LISTEN_RETRY_SECONDS)


def _slot_loop(
    session_factory: sessionmaker[Session],
    worker_id: str,
    kinds: list[str] | None,
    poll_interval: float,
    stop_event: threading.Event,
    lease_seconds: float,
    died: list[BaseException] | None = None,
    wake: _Wake | None = None,
) -> None:
    try:
        while not stop_event.is_set():
            seen = wake.generation if wake else 0
            try:
                worked = run_once(session_factory, worker_id, lease_seconds=lease_seconds, kinds=kinds)
            except Exception:
                log.exception("worker %s: error while polling the job queue", worker_id)
                worked = False
            if not worked:
                if wake is None:
                    stop_event.wait(poll_interval)
                elif not stop_event.is_set():
                    wake.wait(seen, poll_interval)  # `run_forever` also wakes the slots when asked to stop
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


RELEASED_AFTER_LAST_ATTEMPT_ERROR = "worker shut down during the last attempt"


def _release_worker_jobs(
    session_factory: sessionmaker[Session], worker_ids: list[str], busy_ids: frozenset[str] = frozenset()
) -> tuple[int, list[Job]]:
    """Hand back the jobs these slots still hold, for another worker to take at once instead of
    waiting for the lease to expire (P-8). Returns how many went back to the queue and the jobs failed.

    The attempt counts (Z1-L14): a job that always outlives the shutdown grace would otherwise go back to
    the queue forever. One released after its last attempt is failed instead, and the caller runs its
    final-failure hooks. Any job of a slot in `busy_ids` (its handler has not returned, or the slot is still
    inside `claim`) is left `running`, whatever its attempt (R1 of ciclo 7, F1-L1): queued again, another
    worker could start it while this process still runs it, and failed, its object would be settled while
    the handler may still write. It goes back to the queue, or fails on its last attempt, through lease
    expiry once this process is gone (`claim`, with the same hooks)."""
    failed: list[Job] = []
    with session_factory() as session, session.begin():
        rows = session.scalars(
            select(Job)
            .where(Job.status == "running", Job.locked_by.in_(worker_ids))
            .order_by(Job.id)
            .with_for_update()
        ).all()
        now = jobs.db_now(session)
        kept = 0
        for job in rows:
            if job.locked_by in busy_ids:
                kept += 1
                continue
            job.lease_expires_at = None
            if job.attempts >= job.max_attempts:
                job.status = "failed"
                job.error = RELEASED_AFTER_LAST_ATTEMPT_ERROR
                job.finished_at = now
                failed.append(job)
                continue
            job.status = "queued"
            job.locked_by = None
            job.locked_at = None
            job.run_after = now
    return len(rows) - len(failed) - kept, failed


def _remove_straggler_containers() -> int:
    """Force-remove the sandbox containers this process started and still holds (R1 of ciclo 7, F1-L1): a
    handler that did not return in `release_wait` would otherwise leave its container running after the
    process exits (the `docker` client runs in its own session). Only this process's containers, never
    another worker's."""
    try:
        from matrix_server.sandboxes.runner import remove_live_containers
    except Exception:  # noqa: BLE001 - a worker without the sandbox module has no container to remove
        return 0
    try:
        return remove_live_containers()
    except Exception as exc:  # noqa: BLE001 - shutting down; leave a trace and go on
        log.warning("could not remove the sandbox containers of the stopped jobs: %s", type(exc).__name__)
        return 0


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
    release_wait: float = 5.0,
) -> None:
    """Loop until `stop_event` is set; each slot sleeps `poll_interval` when it finds no job, or less: on
    PostgreSQL a newly queued job wakes the slots at once (`_listen_loop`).

    `slots` general slots run jobs at once (of `kinds`, if given), each in its own thread with its own
    worker id (`<worker_id>/<n>`), so every claim, heartbeat and completion is checked against the
    slot that holds the lease: a job is never run by two slots, here or in another process.
    `system_slot` adds one slot that only takes `SYSTEM_JOB_KINDS` (audit P-7). On stop, each slot
    finishes its current job and the call returns once all have; with `shutdown_grace` it waits at most
    that long, then flags the jobs still running as lost (their handlers stop and clean up, e.g. a sandbox
    removes its container; Z1-L14), waits up to `release_wait` more for the slots to return, and releases
    the jobs of the slots that returned to the queue, spending the attempt (a job on its last attempt is failed).
    The jobs of slots that did not return stay `running` until their lease ends, and the sandbox containers this
    process still holds are removed (R1 of ciclo 7, F1-L1). The compose
    `stop_grace_period` must be longer than both together, or the orchestrator SIGKILLs first (audit P-8). `health_file` is touched
    every `health_interval` seconds while the slots and the database are alive (audit P-5). A slot that
    dies on a `BaseException` stops the others, and the call raises."""
    stop_event = stop_event or threading.Event()
    if kinds is None and HANDLERS:
        # A worker takes only what it can execute (AND-134): a kind it has no handler for (for example a
        # benchmark that needs `lm-eval`, which this worker does not have) stays queued for one that does,
        # instead of being claimed and failed as "no handler".
        kinds = sorted(HANDLERS)
    lanes: list[tuple[str, list[str] | None]] = [
        (worker_id if slots == 1 and not system_slot else f"{worker_id}/{i}", kinds) for i in range(slots)
    ]
    if system_slot:
        lanes.append((f"{worker_id}/system", list(SYSTEM_JOB_KINDS)))
    metrics.WORKER_SLOTS.set(slots, lane="general")
    metrics.WORKER_SLOTS.set(1 if system_slot else 0, lane="system")
    log.info(
        "worker %s started: %d slot(s)%s, kinds: %s",
        worker_id,
        slots,
        " + system slot" if system_slot else "",
        ", ".join(kinds or sorted(HANDLERS)) or "none",
    )
    with session_factory() as session:
        engine = session.get_bind().engine
    wake = _Wake() if engine.dialect.name == "postgresql" else None
    died: list[BaseException] = []
    threads = [
        threading.Thread(
            target=_slot_loop,
            args=(session_factory, wid, lane_kinds, poll_interval, stop_event, lease_seconds, died, wake),
            name=f"worker-slot-{wid}",
            daemon=True,
        )
        for wid, lane_kinds in lanes
    ]
    for t in threads:
        t.start()
    if wake is not None:
        threading.Thread(
            target=_listen_loop, args=(engine, wake, stop_event), name="worker-listen", daemon=True
        ).start()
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
            if wake is not None and stop_event.is_set():
                wake.set()
            if deadline is None and stop_event.is_set() and shutdown_grace is not None:
                deadline = time.monotonic() + shutdown_grace
            if deadline is not None and time.monotonic() >= deadline:
                break
        if deadline is not None and time.monotonic() >= deadline:
            break
    busy = [t for t in threads if t.is_alive()]
    if busy:
        worker_ids = [wid for wid, _ in lanes]
        flagged = _flag_active_jobs(worker_ids)
        wait_until = time.monotonic() + max(release_wait, 0)
        for t in busy:
            t.join(max(wait_until - time.monotonic(), 0))
        stragglers = [t for t in busy if t.is_alive()]
        straggler_ids = frozenset(wid for (wid, _), t in zip(lanes, threads, strict=True) if t in stragglers)
        released, failed = _release_worker_jobs(session_factory, worker_ids, straggler_ids)
        removed = _remove_straggler_containers() if stragglers else 0
        log.warning(
            "worker %s: %d slot(s) still busy after %.0fs; stopped %d job(s) (%d slot(s) did not return in "
            "%.0fs, their jobs stay running until the lease ends; %d sandbox container(s) removed); released %d "
            "to the queue, failed %d on their last attempt",
            worker_id, len(busy), shutdown_grace or 0, flagged, len(stragglers), release_wait, removed, released,
            len(failed),
        )
        for job in failed:
            run_final_failure_hooks(session_factory, job)
    if died:
        raise RuntimeError(f"worker {worker_id}: {len(died)} slot(s) died") from died[0]
    log.info("worker %s stopped", worker_id)
