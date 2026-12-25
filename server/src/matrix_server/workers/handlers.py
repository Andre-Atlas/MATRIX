"""Job handlers registered with the worker (listed in `runner.HANDLER_MODULES`)."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from matrix_server.benchmarks.runner import run_benchmark_job
from matrix_server.evals.judge_audit import record_judge_calls_aside
from matrix_server.evals.runner import ExperimentConfigError, run_experiment
from matrix_server.projects import PURGE_SPANS_JOB
from matrix_server.sandboxes.runner import run_sandbox_job
from matrix_server.storage import jobs
from matrix_server.storage.db import utcnow
from matrix_server.storage.models import BenchmarkRun, Experiment, Job, SandboxRun
from matrix_server.workers.context import JobLost
from matrix_server.workers.runner import NonRetryableJobError, on_final_failure, register

log = logging.getLogger(__name__)


def _side_session(session: Session) -> Session:
    """Short-lived session on the same engine, committed independently of the handler transaction."""
    return Session(bind=session.get_bind(), expire_on_commit=False)


def _set_status(session: Session, experiment_id: str, **values: object) -> None:
    with _side_session(session) as side, side.begin():
        exp = side.get(Experiment, experiment_id)
        if exp is not None:
            for key, value in values.items():
                setattr(exp, key, value)


def _safe_error(exc: Exception) -> str:
    if isinstance(exc, ExperimentConfigError):
        return str(exc)[:1000]
    return f"internal error: {type(exc).__name__}"


@register("experiment.run")
def run_experiment_job(session: Session, job: Job) -> None:
    """Run an experiment. Idempotent: results are upserted per (item, variant); a done experiment is
    skipped. Systemic errors are recorded on the experiment (sanitized) and re-raised so the queue
    retries; after the last attempt the experiment is marked `failed` (here, or by
    `settle_failed_experiment` when the lease expired). A lost lease stops the run without touching
    the experiment (the job is being run, or was settled, elsewhere)."""
    experiment_id = (job.payload or {}).get("experiment_id")
    found = session.execute(
        select(Experiment.id, Experiment.status).where(
            Experiment.id == experiment_id, Experiment.project_id == job.project_id
        )
    ).first()
    session.rollback()  # release the read before the side session writes (SQLite locking)
    if found is None:
        log.warning("job %s: experiment not found, nothing to do", job.id)
        return
    exp_id, status = found
    if status == "done":
        log.info("job %s: experiment %s already done", job.id, exp_id)
        return
    _set_status(session, exp_id, status="running", started_at=utcnow(), error=None)
    used: list[Any] = []
    try:
        exp = session.get(Experiment, exp_id, populate_existing=True)
        run_experiment(session, exp, on_deps=used.append)
        if exp.status == "failed":
            # Every cell failed: a recorded outcome, not a systemic error. The job succeeds (no retry).
            log.warning("experiment %s failed: %s", exp_id, exp.error)
    except JobLost:
        session.rollback()
        log.warning("job %s: lease lost, experiment %s left to its current owner", job.id, exp_id)
        raise
    except Exception as exc:
        session.rollback()
        final = job.attempts >= job.max_attempts
        log.error("experiment %s failed (attempt %d): %s", exp_id, job.attempts, type(exc).__name__)
        if used:  # the judge was called before the failure: its audit row survives the rollback (J3)
            record_judge_calls_aside(session, job.project_id, used[0], job_kind="experiment.run",
                                     target=f"experiment:{exp_id}")
        _set_status(
            session,
            exp_id,
            status="failed" if final else "queued",
            error=_safe_error(exc),
            finished_at=utcnow() if final else None,
        )
        raise


LEASE_EXPIRED_MESSAGE = "worker lease expired: the run took too long or its worker stopped"


@on_final_failure("experiment.run")
def settle_failed_experiment(session_factory: sessionmaker[Session], job: Job) -> None:
    """The job failed for good: an experiment still `queued`/`running` becomes `failed`. The error is
    sanitized: the handler's own message when it recorded one, else a fixed text (never the
    traceback stored on the job)."""
    experiment_id = (job.payload or {}).get("experiment_id")
    if not isinstance(experiment_id, str):
        return
    with session_factory() as session, session.begin():
        exp = session.scalars(
            select(Experiment).where(Experiment.id == experiment_id, Experiment.project_id == job.project_id)
        ).first()
        if exp is None or exp.status in ("done", "failed"):
            return
        exp.status = "failed"
        if job.error == jobs.LEASE_EXPIRED_ERROR:
            exp.error = LEASE_EXPIRED_MESSAGE
        elif not exp.error:
            exp.error = "internal error: job failed"
        exp.finished_at = utcnow()


@register(PURGE_SPANS_JOB)
def purge_project_spans(session: Session, job: Job) -> None:
    """Data of a deleted project kept outside the relational store (`DELETE /api/v1/projects/{id}`;
    its rows are already gone): spans, run metric points and artifact blobs. Each step is
    idempotent, so a retry after a partial failure redoes all of them."""
    from matrix_server.workers.artifact_handlers import get_artifact_store
    from matrix_server.workers.online_handlers import get_span_store
    from matrix_server.workers.run_handlers import get_metric_store

    get_span_store().delete_project(job.project_id)
    get_metric_store().delete_project(job.project_id)
    removed = get_artifact_store().delete_project(job.project_id)
    log.info("project %s purged (%d artifact objects)", job.project_id, removed)


@register("benchmark.run")
@register("mlops.evaluate")
def run_benchmark_worker_handler(session: Session, job: Job) -> None:
    benchmark_run_id = (job.payload or {}).get("benchmark_run_id")
    if not isinstance(benchmark_run_id, str) or not benchmark_run_id.strip():
        raise NonRetryableJobError("missing benchmark_run_id in job payload")

    row = session.execute(
        select(BenchmarkRun.status, BenchmarkRun.error).where(
            BenchmarkRun.id == benchmark_run_id,
            BenchmarkRun.project_id == job.project_id,
        )
    ).first()
    session.rollback()
    if row is None:
        raise NonRetryableJobError(f"benchmark run {benchmark_run_id!r} not found")
    pre_status, pre_error = row
    if pre_status == "failed":
        raise NonRetryableJobError(pre_error or f"benchmark run {benchmark_run_id} is already failed")

    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)
    run_benchmark_job(factory, benchmark_run_id, retry_transient=True)

    post = session.execute(
        select(BenchmarkRun.status, BenchmarkRun.error).where(
            BenchmarkRun.id == benchmark_run_id,
            BenchmarkRun.project_id == job.project_id,
        )
    ).first()
    session.rollback()
    if post is not None and post[0] == "failed":
        raise NonRetryableJobError(post[1] or f"benchmark run {benchmark_run_id} failed")


# AND-134: a run that needs `lm-eval` is its own job kind, registered only by a worker that has the package
# (`uv sync --extra engines`). The compose worker does not register it, so it never takes such a job and
# returns it simulated: the job waits in the queue for a worker that can run it.
def _lm_eval_installed() -> bool:
    from matrix_server.benchmarks.lm_eval_engine import lm_eval_version

    return lm_eval_version() is not None


if _lm_eval_installed():
    register("benchmark.run.lm_eval")(run_benchmark_worker_handler)
    register("mlops.evaluate.lm_eval")(run_benchmark_worker_handler)


@on_final_failure("benchmark.run")
@on_final_failure("mlops.evaluate")
@on_final_failure("benchmark.run.lm_eval")
@on_final_failure("mlops.evaluate.lm_eval")
def settle_failed_benchmark(session_factory: sessionmaker[Session], job: Job) -> None:
    benchmark_run_id = (job.payload or {}).get("benchmark_run_id")
    if not isinstance(benchmark_run_id, str):
        return
    with session_factory() as session, session.begin():
        run = session.scalars(
            select(BenchmarkRun).where(
                BenchmarkRun.id == benchmark_run_id, BenchmarkRun.project_id == job.project_id
            )
        ).first()
        if run is None or run.status in ("completed", "failed", "cancelled"):
            return
        run.status = "failed"
        if job.error == jobs.LEASE_EXPIRED_ERROR:
            run.error = LEASE_EXPIRED_MESSAGE
        elif not run.error:
            run.error = "internal error: job failed"
        run.finished_at = utcnow()


@register("sandbox.run")
def run_sandbox_worker_handler(session: Session, job: Job) -> None:
    sandbox_run_id = (job.payload or {}).get("sandbox_run_id")
    if not sandbox_run_id:
        log.warning("job %s: missing sandbox_run_id in payload", job.id)
        return
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)
    from matrix_server.config import get_settings
    from matrix_server.workers.online_handlers import get_span_store

    span_store = None
    try:
        span_store = get_span_store()  # the run's trace (I1): without a span store the run still completes
    except Exception as exc:  # noqa: BLE001
        log.error("sandbox run %s: no span store, the run will not be traced: %s", sandbox_run_id, type(exc).__name__)
    run_sandbox_job(
        factory,
        sandbox_run_id,
        span_store=span_store,
        max_attribute_chars=get_settings().max_attribute_chars,
    )


@on_final_failure("sandbox.run")
def settle_failed_sandbox(session_factory: sessionmaker[Session], job: Job) -> None:
    sandbox_run_id = (job.payload or {}).get("sandbox_run_id")
    if not isinstance(sandbox_run_id, str):
        return
    with session_factory() as session, session.begin():
        run = session.scalars(
            select(SandboxRun).where(
                SandboxRun.id == sandbox_run_id, SandboxRun.project_id == job.project_id
            )
        ).first()
        # `sandbox_unavailable` is already a terminal, more specific status: keep it.
        if run is None or run.status in ("completed", "failed", "cancelled", "sandbox_unavailable"):
            return
        run.status = "failed"
        if job.error == jobs.LEASE_EXPIRED_ERROR:
            run.error = LEASE_EXPIRED_MESSAGE
        elif not run.error:
            run.error = "internal error: sandbox job failed"
        run.finished_at = utcnow()
