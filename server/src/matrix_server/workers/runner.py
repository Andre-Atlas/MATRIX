"""Job worker: claims jobs from `storage.jobs` and dispatches them to registered handlers."""

from __future__ import annotations

import importlib
import logging
import threading
import traceback
from collections.abc import Callable
from typing import Self

from sqlalchemy.orm import Session, sessionmaker

from matrix_server.storage import jobs
from matrix_server.storage.models import Job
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


def run_forever(
    session_factory: sessionmaker[Session],
    poll_interval: float = 1.0,
    stop_event: threading.Event | None = None,
    worker_id: str = "worker",
    slots: int = 1,
    system_slot: bool = False,
    kinds: list[str] | None = None,
    lease_seconds: float = 300,
) -> None:
    """Loop until `stop_event` is set; each slot sleeps `poll_interval` when it finds no job.

    `slots` general slots run jobs at once (of `kinds`, if given), each in its own thread with its own
    worker id (`<worker_id>/<n>`), so every claim, heartbeat and completion is checked against the
    slot that holds the lease: a job is never run by two slots, here or in another process.
    `system_slot` adds one slot that only takes `SYSTEM_JOB_KINDS` (audit P-7). On stop, each slot
    finishes its current job and the call returns once all have. A slot that dies on a
    `BaseException` stops the others, and the call raises."""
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
    if len(lanes) == 1:
        _slot_loop(session_factory, lanes[0][0], lanes[0][1], poll_interval, stop_event, lease_seconds)
    else:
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
        for t in threads:
            t.join()
    if died:
        raise RuntimeError(f"worker {worker_id}: {len(died)} slot(s) died") from died[0]
    log.info("worker %s stopped", worker_id)
