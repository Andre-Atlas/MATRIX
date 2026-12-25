"""Inspect AI Sandboxes API (ADR-010, ADR-015, T7).

Provides endpoints for creating, monitoring, inspecting transcripts, and cancelling
Inspect AI agent sandbox runs with strict multi-tenant isolation, RBAC, anti-NaN
validation, and hardened fail-closed Docker container execution policies.
"""

from __future__ import annotations

import base64
import math
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from matrix_server.api.artifacts import get_store
from matrix_server.api.ingest import run_hooks as run_ingest_hooks
from matrix_server.auth import Principal, Role, require
from matrix_server.sandboxes.inspect_engine import resolve_inspect_policy, validate_inspect_config
from matrix_server.sandboxes.runner import (
    NO_STEPS_ERROR,
    SandboxPolicyError,
    has_steps,
    is_fake_backend_allowed,
    is_test_env,
    run_sandbox_job,
    validate_sandbox_path,
    validate_sandbox_policy,
    validate_scorer_config,
)
from matrix_server.storage import jobs
from matrix_server.storage.db import as_utc, get_db, utcnow
from matrix_server.storage.models import (
    Dataset,
    DatasetCommit,
    SandboxRun,
    SandboxTaskTranscript,
)

router = APIRouter(prefix="/api/v1/sandboxes", tags=["sandboxes"])

DbSession = Annotated[Session, Depends(get_db)]
ViewerAuth = Annotated[Principal, Depends(require(Role.VIEWER))]
MemberAuth = Annotated[Principal, Depends(require(Role.MEMBER))]

DEFAULT_PAGE = 50
MAX_PAGE = 500


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _iso_utc(value: Any) -> str | None:
    dt = as_utc(value)
    return None if dt is None else dt.isoformat().replace("+00:00", "Z")


def _reject_non_finite(obj: Any) -> None:
    """Recursively reject NaN and Infinity in payloads."""
    if isinstance(obj, float):
        if not math.isfinite(obj):
            raise HTTPException(status_code=422, detail="body must not contain NaN or Infinity")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _reject_non_finite(k)
            _reject_non_finite(v)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            _reject_non_finite(item)


def _encode_cursor(created_at: datetime, row_id: str) -> str:
    raw = f"{_iso_utc(created_at)}|{row_id}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def _decode_cursor(cursor: str) -> tuple[datetime, str]:
    try:
        stamp, row_id = base64.urlsafe_b64decode(cursor.encode()).decode().split("|", 1)
        ts = datetime.fromisoformat(stamp)
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(status_code=400, detail="invalid cursor") from exc
    return ts, row_id


def _same_tz(db: Session, ts: datetime) -> datetime:
    return ts.replace(tzinfo=None) if db.get_bind().dialect.name == "sqlite" else ts


def _run_out(run: SandboxRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "project_id": run.project_id,
        "name": run.name,
        "runner_backend": run.runner_backend,
        "dataset_id": run.dataset_id,
        "dataset_commit_id": run.dataset_commit_id,
        "solver_config": run.solver_config,
        "scorer_config": run.scorer_config,
        "sandbox_policy": run.sandbox_policy,
        "status": run.status,
        "simulated": bool(run.simulated),
        "pass_rate": run.pass_rate,
        "total_tasks": run.total_tasks,
        "passed_tasks": run.passed_tasks,
        "total_tokens": run.total_tokens,
        "total_cost_usd": run.total_cost_usd,
        "job_id": run.job_id,
        "error": run.error,
        "engine_info": run.engine_info,
        "created_at": _iso_utc(run.created_at),
        "started_at": _iso_utc(run.started_at),
        "finished_at": _iso_utc(run.finished_at),
    }


def _trace_id_of(t: SandboxTaskTranscript) -> str | None:
    """The trace of this sample in the inspector (I1, AND-123); None when it was not recorded."""
    details = t.scorer_details if isinstance(t.scorer_details, dict) else {}
    trace_id = details.get("trace_id")
    return trace_id if isinstance(trace_id, str) else None


def _transcript_summary_out(t: SandboxTaskTranscript) -> dict[str, Any]:
    return {
        "id": t.id,
        "sandbox_run_id": t.sandbox_run_id,
        "task_key": t.task_key,
        "status": t.status,
        "simulated": bool(t.simulated),
        "score": t.score,
        "trace_id": _trace_id_of(t),
        "duration_ms": t.duration_ms,
        "input_tokens": t.input_tokens,
        "output_tokens": t.output_tokens,
        "error": t.error,
        "created_at": _iso_utc(t.created_at),
    }


def _transcript_detail_out(t: SandboxTaskTranscript) -> dict[str, Any]:
    return {
        "id": t.id,
        "project_id": t.project_id,
        "sandbox_run_id": t.sandbox_run_id,
        "task_key": t.task_key,
        "status": t.status,
        "simulated": bool(t.simulated),
        "score": t.score,
        "scorer_details": t.scorer_details,
        "trace_id": _trace_id_of(t),
        "steps": t.steps,
        "verified_artifacts": t.verified_artifacts,
        "duration_ms": t.duration_ms,
        "input_tokens": t.input_tokens,
        "output_tokens": t.output_tokens,
        "error": t.error,
        "created_at": _iso_utc(t.created_at),
    }


# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------


class CreateSandboxRunIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    runner_backend: Literal["docker", "fake", "inspect"] = "docker"
    dataset_id: str | None = Field(default=None, max_length=32)
    dataset_commit_id: str | None = Field(default=None, max_length=32)
    solver_config: dict[str, Any] = Field(default_factory=dict)
    scorer_config: dict[str, Any] = Field(default_factory=dict)
    sandbox_policy: dict[str, Any] = Field(default_factory=dict)
    sync_exec: bool = False


MAX_TASKS_PER_REQUEST = 1000


def _validate_task_shapes(solver_config: dict[str, Any]) -> None:
    """Refuse a `solver_config` whose tasks the worker could not read. Before this, `"tasks": "abc"`
    or `[null]` was stored and every attempt of the job crashed on it, and `"initial_files": 5` was
    a 500 here."""

    def bad(message: str) -> HTTPException:
        return HTTPException(status_code=422, detail=message)

    def files(value: Any, label: str) -> None:
        if not isinstance(value, dict) or not all(isinstance(v, (str, bytes)) for v in value.values()):
            raise bad(f"{label} must be an object of file contents (strings)")

    if "initial_files" in solver_config:
        files(solver_config["initial_files"], "solver_config.initial_files")
    if "prompt" in solver_config and not isinstance(solver_config["prompt"], str):
        raise bad("solver_config.prompt must be a string")
    if "tasks" not in solver_config:
        return
    tasks = solver_config["tasks"]
    if not isinstance(tasks, list) or len(tasks) > MAX_TASKS_PER_REQUEST:
        raise bad(f"solver_config.tasks must be a list of at most {MAX_TASKS_PER_REQUEST} objects")
    for idx, task in enumerate(tasks):
        label = f"solver_config.tasks[{idx}]"
        if not isinstance(task, dict):
            raise bad(f"{label} must be an object")
        for key in ("task_key", "prompt"):
            if key in task and not isinstance(task[key], str):
                raise bad(f"{label}.{key} must be a string")
        if "initial_files" in task:
            files(task["initial_files"], f"{label}.initial_files")
        if "env" in task and (
            not isinstance(task["env"], dict) or not all(isinstance(v, str) for v in task["env"].values())
        ):
            raise bad(f"{label}.env must be an object of strings")


def _require_steps(solver_config: dict[str, Any], *, from_dataset: bool) -> None:
    """`docker` and `fake` call no model, so a run without steps has nothing to run (Z-05). Items of a
    dataset bring no steps: such a run needs the steps or the command in `solver_config`."""
    tasks = [] if from_dataset else solver_config.get("tasks") or []
    if all(has_steps(solver_config, task.get("steps")) for task in tasks or [{}]):
        return
    raise HTTPException(status_code=422, detail=NO_STEPS_ERROR)


def _require_test_commands(solver_config: dict[str, Any], scorer_config: dict[str, Any] | None) -> None:
    """Inline tasks scored by `unit_test` must bring something to run (audit F-3)."""
    scorer = scorer_config or {}
    if scorer.get("name", "unit_test") != "unit_test":
        return
    if any(scorer.get(key) for key in ("command", "test_cmd", "test_script")):
        return
    for idx, task in enumerate(solver_config.get("tasks") or []):
        if not (task.get("test_cmd") or task.get("test_script")):
            raise HTTPException(
                status_code=422,
                detail=f"solver_config.tasks[{idx}] needs test_cmd or test_script for the unit_test scorer",
            )


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.post("/runs", status_code=201)
def create_sandbox_run(
    request: Request,
    payload: Annotated[dict[str, Any], Body()],
    db: DbSession,
    principal: MemberAuth,
) -> dict[str, Any]:
    """Create and enqueue an Inspect AI Sandbox run."""
    _reject_non_finite(payload)
    try:
        body = CreateSandboxRunIn.model_validate(payload)
    except ValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail=exc.errors(include_input=False, include_context=False, include_url=False),
        ) from exc

    if body.runner_backend == "fake" and not is_fake_backend_allowed():
        raise HTTPException(
            status_code=422,
            detail="runner_backend='fake' is only allowed when MATRIX_ENV is 'test' or 'dev'",
        )

    policy = dict(body.sandbox_policy or {})
    try:
        if body.runner_backend == "inspect":
            resolve_inspect_policy(policy)
            validate_inspect_config(body.solver_config, body.scorer_config)
        else:
            validate_sandbox_policy(policy)
            validate_scorer_config(body.scorer_config, backend=body.runner_backend)
    except SandboxPolicyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    _validate_task_shapes(body.solver_config)

    # Path traversal checks on initial files and task keys
    initial_files = body.solver_config.get("initial_files", {})
    for fpath in initial_files:
        try:
            validate_sandbox_path(fpath, "initial_file path")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    for t in body.solver_config.get("tasks", []):
        t_key = t.get("task_key", "")
        if t_key:
            try:
                validate_sandbox_path(t_key, "task_key")
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        for fpath in t.get("initial_files", {}):
            try:
                validate_sandbox_path(fpath, "task initial_file")
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

    if body.runner_backend != "inspect":
        _require_steps(body.solver_config, from_dataset=bool(body.dataset_id))
    if body.runner_backend == "docker" and not body.dataset_id:
        _require_test_commands(body.solver_config, body.scorer_config)

    # Anti-IDOR: Check dataset ownership if provided
    if body.dataset_id:
        ds = db.scalar(
            select(Dataset).where(
                Dataset.id == body.dataset_id,
                Dataset.project_id == principal.project_id,
            )
        )
        if ds is None:
            raise HTTPException(status_code=404, detail="dataset not found")
    if body.dataset_commit_id:
        commit_query = select(DatasetCommit.id).where(
            DatasetCommit.id == body.dataset_commit_id,
            DatasetCommit.project_id == principal.project_id,
        )
        if body.dataset_id:
            commit_query = commit_query.where(DatasetCommit.dataset_id == body.dataset_id)
        if db.scalar(commit_query) is None:
            raise HTTPException(status_code=404, detail="dataset commit not found")

    run = SandboxRun(
        project_id=principal.project_id,
        name=body.name,
        runner_backend=body.runner_backend,
        dataset_id=body.dataset_id,
        dataset_commit_id=body.dataset_commit_id,
        solver_config=body.solver_config,
        scorer_config=body.scorer_config,
        sandbox_policy=policy,
        status="queued",
        simulated=(body.runner_backend == "fake"),
    )
    db.add(run)
    db.flush()

    job = jobs.enqueue(
        session=db,
        project_id=principal.project_id,
        kind="sandbox.run",
        payload={"sandbox_run_id": run.id},
        quota=request.app.state.settings.max_open_jobs_per_project,
    )
    run.job_id = job.id
    db.commit()
    db.refresh(run)

    if body.sync_exec and is_test_env():
        run_sandbox_job(
            request.app.state.session_factory,
            run.id,
            get_store(request.app),
            span_store=getattr(request.app.state, "span_store", None),
            on_spans_written=run_ingest_hooks,
            max_attribute_chars=request.app.state.settings.max_attribute_chars,
        )
        db.refresh(run)

    return _run_out(run)


@router.get("/runs")
def list_sandbox_runs(
    db: DbSession,
    principal: ViewerAuth,
    status: str | None = None,
    dataset_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = DEFAULT_PAGE,
    cursor: str | None = None,
) -> dict[str, Any]:
    """List sandbox runs with keyset cursor pagination."""
    stmt = select(SandboxRun).where(SandboxRun.project_id == principal.project_id)
    if status is not None:
        stmt = stmt.where(SandboxRun.status == status)
    if dataset_id is not None:
        stmt = stmt.where(SandboxRun.dataset_id == dataset_id)

    if cursor is not None:
        ts, row_id = _decode_cursor(cursor)
        ts = _same_tz(db, ts)
        stmt = stmt.where(
            or_(
                SandboxRun.created_at < ts,
                and_(SandboxRun.created_at == ts, SandboxRun.id < row_id),
            )
        )

    rows = list(
        db.scalars(
            stmt.order_by(SandboxRun.created_at.desc(), SandboxRun.id.desc()).limit(limit + 1)
        )
    )

    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        next_cursor = _encode_cursor(rows[-1].created_at, rows[-1].id)

    return {"items": [_run_out(r) for r in rows], "next_cursor": next_cursor}


@router.get("/runs/{run_id}")
def get_sandbox_run(
    run_id: str,
    db: DbSession,
    principal: ViewerAuth,
) -> dict[str, Any]:
    """Get detailed information about a sandbox run."""
    run = db.scalar(
        select(SandboxRun).where(
            SandboxRun.id == run_id,
            SandboxRun.project_id == principal.project_id,
        )
    )
    if run is None:
        raise HTTPException(status_code=404, detail="sandbox run not found")
    return _run_out(run)


@router.get("/runs/{run_id}/transcripts")
def list_run_transcripts(
    run_id: str,
    db: DbSession,
    principal: ViewerAuth,
    status: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = DEFAULT_PAGE,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[dict[str, Any]]:
    """List summary transcripts for tasks in a sandbox run."""
    run = db.scalar(
        select(SandboxRun.id).where(
            SandboxRun.id == run_id,
            SandboxRun.project_id == principal.project_id,
        )
    )
    if run is None:
        raise HTTPException(status_code=404, detail="sandbox run not found")

    stmt = select(SandboxTaskTranscript).where(
        SandboxTaskTranscript.sandbox_run_id == run_id,
        SandboxTaskTranscript.project_id == principal.project_id,
    )
    if status is not None:
        stmt = stmt.where(SandboxTaskTranscript.status == status)

    rows = db.scalars(
        stmt.order_by(SandboxTaskTranscript.created_at.asc(), SandboxTaskTranscript.task_key.asc())
        .offset(offset)
        .limit(limit)
    ).all()

    return [_transcript_summary_out(t) for t in rows]


@router.get("/runs/{run_id}/transcripts/{task_key:path}")
def get_run_transcript_detail(
    run_id: str,
    task_key: str,
    db: DbSession,
    principal: ViewerAuth,
) -> dict[str, Any]:
    """Get full transcript details including steps and verified artifacts for a task."""
    try:
        clean_key = validate_sandbox_path(task_key, "task_key")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    run = db.scalar(
        select(SandboxRun.id).where(
            SandboxRun.id == run_id,
            SandboxRun.project_id == principal.project_id,
        )
    )
    if run is None:
        raise HTTPException(status_code=404, detail="sandbox run not found")

    transcript = db.scalar(
        select(SandboxTaskTranscript).where(
            SandboxTaskTranscript.sandbox_run_id == run_id,
            SandboxTaskTranscript.task_key == clean_key,
            SandboxTaskTranscript.project_id == principal.project_id,
        )
    )
    if transcript is None:
        raise HTTPException(status_code=404, detail="transcript not found")

    return _transcript_detail_out(transcript)


@router.post("/runs/{run_id}/cancel")
def cancel_sandbox_run(
    run_id: str,
    db: DbSession,
    principal: MemberAuth,
) -> dict[str, Any]:
    """Cancel an ongoing or queued sandbox run."""
    run = db.scalar(
        select(SandboxRun).where(
            SandboxRun.id == run_id,
            SandboxRun.project_id == principal.project_id,
        )
    )
    if run is None:
        raise HTTPException(status_code=404, detail="sandbox run not found")

    if run.status in ("completed", "failed", "cancelled", "sandbox_unavailable"):
        return _run_out(run)

    run.status = "cancelled"
    run.finished_at = utcnow()
    db.commit()
    db.refresh(run)
    return _run_out(run)
