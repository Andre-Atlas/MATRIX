"""Job `judge.calibrate` (ADR-019): run the configured judge over a calibration set version.

The handler follows `experiment.run`: idempotent (a done calibration is skipped), systemic errors are
recorded sanitized and re-raised so the queue retries, a lost lease stops the run without touching the
row, and after the last attempt the calibration is `failed` (here, or by `settle_failed_calibration`).
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from matrix_server.evals.budget import JudgeCancelled, judge_budget
from matrix_server.evals.calibration import (
    CalibrationCase,
    calibrate,
    embedder_identity,
    judge_prompt_hash,
    parse_case,
    summarize,
)
from matrix_server.evals.judge_audit import record_judge_calls, record_judge_calls_aside
from matrix_server.evals.providers import OpenAIEmbedder, get_provider
from matrix_server.evals.runner import (
    ExperimentConfigError,
    judge_cell_timeout,
    judge_job_timeout,
    judge_kind,
    judge_model,
    judge_provenance,
    resolve_judge_deps,
)
from matrix_server.storage import jobs
from matrix_server.storage.db import utcnow
from matrix_server.storage.models import DatasetCommitItem, Job, JudgeCalibration
from matrix_server.workers.context import JobLost, lost_event
from matrix_server.workers.runner import on_final_failure, register

log = logging.getLogger(__name__)

CALIBRATE_JOB = "judge.calibrate"
LEASE_EXPIRED_MESSAGE = "worker lease expired: the calibration took too long or its worker stopped"


class CalibrationConfigError(ValueError):
    """A calibration that cannot run as configured; the message is safe to show. Retrying cannot help,
    so the job fails at once (`non_retryable`, read by the worker runner)."""

    non_retryable = True


def load_cases(session: Session, project_id: str, commit_id: str) -> list[CalibrationCase]:
    """The labeled cases of one set version, ordered by item key (stable across runs)."""
    items = session.scalars(
        select(DatasetCommitItem)
        .where(DatasetCommitItem.commit_id == commit_id, DatasetCommitItem.project_id == project_id)
        .order_by(DatasetCommitItem.item_key)
    ).all()
    cases = []
    for it in items:
        case = parse_case({
            "item_key": it.item_key,
            "input": it.input,
            "expected_output": it.expected_output,
            "context": it.context,
            "metadata": it.metadata_,
            "conversation": it.conversation,
        })
        if case is not None and case.labels:
            cases.append(case)
    return cases


def build_judge(requested: dict[str, Any] | None):
    """The requested judge (`{provider, name}`, only `ollama` or `fake`, checked by the API) or, without
    one, the configured judge (the same resolution as experiments and online evals, ADR-018)."""
    if requested:
        provider, model = str(requested.get("provider") or ""), str(requested.get("name") or "")
    else:
        provider = os.environ.get("MATRIX_JUDGE_PROVIDER", "")
        model = os.environ.get("MATRIX_JUDGE_MODEL", "")
    return resolve_judge_deps(provider, model, provider_factory=get_provider, openai_embedder=OpenAIEmbedder)


def _embedder_name(deps: Any) -> str | None:
    """`Type:model`, with the model the embedder really asks for (`OllamaEmbedder()` resolves
    `MATRIX_LOCAL_EMBED_MODEL`), or the bare type when it has no model (the hashing embedder)."""
    identity = embedder_identity(getattr(deps, "embedder", None))
    if identity is None:
        return None
    return f"{identity['type']}:{identity['model']}" if identity["model"] else identity["type"]


def _served_judge_model(deps: Any) -> str | None:
    """The judge model as the server named it in its answers, else the requested name (`judge_model`).
    Several names (the server switched models mid-run) are all kept, sorted."""
    served = sorted(getattr(getattr(deps, "judge", None), "served_models", None) or ())
    if judge_kind(deps) == "llm" and served:
        return ", ".join(served)[:200]
    return judge_model(deps)


def run_calibration(session: Session, cal: JudgeCalibration,
                    on_deps: Callable[[Any], None] | None = None) -> None:
    """Compute and store the calibration in `session` (no commit). `on_deps` gets the judge deps as soon
    as they are built, so a caller can audit the judge's calls when the run fails afterwards."""
    cases = load_cases(session, cal.project_id, cal.commit_id)
    metric_types = list(cal.metric_types or [])
    if not any(m in c.labels for c in cases for m in metric_types):
        raise CalibrationConfigError("the calibration set version has no human label for the requested metrics")
    deps = build_judge(cal.judge)
    if on_deps is not None:
        on_deps(deps)
    lost = lost_event()
    deadline = time.monotonic() + judge_job_timeout()
    cell_timeout = judge_cell_timeout()
    try:
        rows = calibrate(
            cases,
            metric_types,
            deps,
            budget=lambda: judge_budget(cell_timeout, deadline=deadline, cancel=lost),
            lost=lambda: lost is not None and lost.is_set(),
        )
    except JudgeCancelled:
        raise JobLost from None
    record_judge_calls(session, cal.project_id, deps, job_kind=CALIBRATE_JOB, target=f"judge_calibration:{cal.id}")
    summary: dict[str, Any] = summarize(rows, metric_types)
    simulated_any = False
    for metric_type in metric_types:
        simulated = bool(judge_provenance(deps, metric_type)["simulated"])
        summary[metric_type]["simulated"] = simulated
        simulated_any = simulated_any or simulated
    summary["_meta"] = {
        "cases": len(cases),
        "pairs_total": len(rows),
        "draft_cases": sum(c.draft for c in cases),
        "invalid_labels": sum(len(c.invalid_labels) for c in cases),
        "embedder": _embedder_name(deps),
    }
    cal.summary = summary
    cal.cases = [r.to_dict() for r in rows]
    cal.case_count = len(cases)
    cal.judge_kind = judge_kind(deps)
    cal.judge_model = _served_judge_model(deps)
    cal.prompt_hash = judge_prompt_hash(deps.judge, deps.embedder, metric_types)
    cal.simulated = simulated_any
    errored = [r for r in rows if r.error]
    if rows and len(errored) == len(rows):
        # Every judge call failed (judge down, model not approved): a recorded outcome, not a retry loop.
        cal.status = "failed"
        cal.error = f"all {len(rows)} judge calls failed: {errored[0].reason[:200]}"
    else:
        cal.status = "done"
        cal.error = None
    cal.finished_at = utcnow()
    session.flush()


def _side_session(session: Session) -> Session:
    return Session(bind=session.get_bind(), expire_on_commit=False)


def _set_status(session: Session, calibration_id: str, **values: object) -> None:
    with _side_session(session) as side, side.begin():
        cal = side.get(JudgeCalibration, calibration_id)
        if cal is not None:
            for key, value in values.items():
                setattr(cal, key, value)


def _safe_error(exc: Exception) -> str:
    if isinstance(exc, (CalibrationConfigError, ExperimentConfigError)):
        return str(exc)[:1000]
    return f"internal error: {type(exc).__name__}"


@register(CALIBRATE_JOB)
def run_judge_calibration(session: Session, job: Job) -> None:
    calibration_id = (job.payload or {}).get("calibration_id")
    found = session.execute(
        select(JudgeCalibration.id, JudgeCalibration.status).where(
            JudgeCalibration.id == calibration_id, JudgeCalibration.project_id == job.project_id
        )
    ).first()
    session.rollback()  # release the read before the side session writes (SQLite locking)
    if found is None:
        log.warning("job %s: judge calibration not found, nothing to do", job.id)
        return
    cal_id, status = found
    if status == "done":
        log.info("job %s: judge calibration %s already done", job.id, cal_id)
        return
    _set_status(session, cal_id, status="running", started_at=utcnow(), error=None)
    used: list[Any] = []
    try:
        cal = session.get(JudgeCalibration, cal_id, populate_existing=True)
        run_calibration(session, cal, on_deps=used.append)
    except JobLost:
        session.rollback()
        log.warning("job %s: lease lost, judge calibration %s left to its current owner", job.id, cal_id)
        raise
    except Exception as exc:
        session.rollback()
        # A configuration error (no labeled case left, judge not configurable) will not fix itself.
        permanent = isinstance(exc, (CalibrationConfigError, ExperimentConfigError))
        final = permanent or job.attempts >= job.max_attempts
        log.error("judge calibration %s failed (attempt %d): %s", cal_id, job.attempts, type(exc).__name__)
        if used:  # the judge was called before the failure: its audit row survives the rollback (J3)
            record_judge_calls_aside(session, job.project_id, used[0], job_kind=CALIBRATE_JOB,
                                     target=f"judge_calibration:{cal_id}")
        _set_status(
            session,
            cal_id,
            status="failed" if final else "queued",
            error=_safe_error(exc),
            finished_at=utcnow() if final else None,
        )
        if permanent and not isinstance(exc, CalibrationConfigError):
            raise CalibrationConfigError(str(exc)[:1000]) from exc
        raise


@on_final_failure(CALIBRATE_JOB)
def settle_failed_calibration(session_factory: sessionmaker[Session], job: Job) -> None:
    """The job failed for good: a calibration still `queued`/`running` becomes `failed`."""
    calibration_id = (job.payload or {}).get("calibration_id")
    if not isinstance(calibration_id, str):
        return
    with session_factory() as session, session.begin():
        cal = session.scalars(
            select(JudgeCalibration).where(
                JudgeCalibration.id == calibration_id, JudgeCalibration.project_id == job.project_id
            )
        ).first()
        if cal is None or cal.status in ("done", "failed"):
            return
        cal.status = "failed"
        if job.error == jobs.LEASE_EXPIRED_ERROR:
            cal.error = LEASE_EXPIRED_MESSAGE
        elif not cal.error:
            cal.error = "internal error: job failed"
        cal.finished_at = utcnow()
