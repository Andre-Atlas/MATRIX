"""Benchmarks API: foundational & multimodal evaluations (LM-Eval & VLMEvalKit)."""

from __future__ import annotations

import json
import math
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from matrix_server.auth import Principal, Role, require
from matrix_server.benchmarks.catalog import VALID_SUITES, list_catalog, validate_tasks
from matrix_server.benchmarks.lm_eval_engine import TEXT_FIXTURES, lm_eval_version
from matrix_server.benchmarks.local_engine import (
    DEFAULT_TEXT_LIMIT,
    DEFAULT_VISION_LIMIT,
    MAX_OUTPUT_TOKENS,
    MAX_REQUEST_TIMEOUT,
    MAX_RUN_SECONDS,
    MAX_SAMPLES,
    engine_status,
)
from matrix_server.benchmarks.runner import (
    LM_EVAL_WAIT_REASON,
    BenchmarkCredentialError,
    EngineUnavailable,
    benchmark_job_kind,
    default_backend,
    get_benchmark_engine,
    needs_lm_eval,
    run_benchmark_job,
    sanitize_runner_config,
    validate_runner_config,
)
from matrix_server.benchmarks.vision_engine import VISION_FIXTURES
from matrix_server.egress import EgressError
from matrix_server.mlops.serving import normalize_tag
from matrix_server.sandboxes.runner import is_test_env
from matrix_server.storage import jobs
from matrix_server.storage.db import as_utc, get_db, utcnow
from matrix_server.storage.models import (
    BenchmarkRun,
    BenchmarkTaskResult,
    Dataset,
    DatasetCommit,
    Job,
    ModelVersion,
)

DbSession = Annotated[Session, Depends(get_db)]
ViewerAuth = Annotated[Principal, Depends(require(Role.VIEWER))]
MemberAuth = Annotated[Principal, Depends(require(Role.MEMBER))]

router = APIRouter(prefix="/api/v1/benchmarks", tags=["benchmarks"])

VALID_BACKENDS: set[str] = {"local_sim", "http", "vllm", "lm_eval", "vlmeval"}
SIMULATING_BACKENDS = frozenset({"local_sim", "http", "vllm"})  # backends whose numbers are simulated by design
VALID_EVAL_MODES: set[str] = {"generate_until", "loglikelihood", "multimodal"}


def _iso_utc(value: Any) -> str | None:
    value = as_utc(value)
    return None if value is None else value.isoformat().replace("+00:00", "Z")


def _reject_non_finite(obj: Any) -> None:
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            raise HTTPException(status_code=422, detail="body must not contain NaN or Infinity")
    elif isinstance(obj, dict):
        for v in obj.values():
            _reject_non_finite(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            _reject_non_finite(v)


def parse_body(model: type[BaseModel], payload: Any) -> Any:
    """Validate body schema and reject NaN / Infinity without echoing sensitive input."""
    _reject_non_finite(payload)
    try:
        body = model.model_validate(payload)
    except ValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail=exc.errors(include_input=False, include_context=False, include_url=False),
        ) from exc
    dumped = body.model_dump(mode="python")
    _reject_non_finite(dumped)
    try:
        json.dumps(dumped, allow_nan=False)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="body must not contain NaN or Infinity") from exc
    return body


class BenchmarkRunCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    suite: str
    tasks: list[str] = Field(min_length=1)
    # None: the real engine for the tasks (`lm_eval`, or `vlmeval` for vision tasks). `local_sim` only on request.
    runner_backend: str | None = Field(default=None)
    runner_config: dict[str, Any] = Field(default_factory=dict)
    eval_mode: str = Field(default="generate_until")
    num_fewshot: int = Field(default=0, ge=0, le=100)
    target_model: str = Field(min_length=1, max_length=200)
    model_version_id: str | None = None
    dataset_id: str | None = None
    dataset_commit_id: str | None = None
    sync_exec: bool = False


def _task_result_out(tr: BenchmarkTaskResult, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "id": tr.id,
        "project_id": tr.project_id,
        "benchmark_run_id": tr.benchmark_run_id,
        "task_name": tr.task_name,
        "modality": tr.modality,
        "eval_mode": tr.eval_mode,
        "num_fewshot": tr.num_fewshot,
        "sample_count": tr.sample_count,
        "primary_metric": tr.primary_metric,
        "primary_score": tr.primary_score,
        "simulated": bool(tr.simulated),
        "metrics": tr.metrics,
        "latency_ms_p50": tr.latency_ms_p50,
        "latency_ms_p95": tr.latency_ms_p95,
        # engine, version, model, fixture, limits, `simulated_reason` (set by the engine; null for old runs)
        "details": details,
        "created_at": _iso_utc(tr.created_at),
    }


def _run_out(run: BenchmarkRun, task_results: list[BenchmarkTaskResult] | None = None) -> dict[str, Any]:
    summary = run.summary_metrics if isinstance(run.summary_metrics, dict) else {}
    details = summary.get("task_details") if isinstance(summary.get("task_details"), dict) else {}
    data: dict[str, Any] = {
        "id": run.id,
        "project_id": run.project_id,
        "name": run.name,
        "suite": run.suite,
        "tasks": list(run.tasks),
        "runner_backend": run.runner_backend,
        # why a queued run is not moving: it needs a worker with `lm-eval`, which the compose worker lacks (AND-134)
        "waiting_reason": LM_EVAL_WAIT_REASON
        if run.status == "queued" and needs_lm_eval(run.runner_backend, run.tasks)
        else None,
        "runner_config": sanitize_runner_config(run.runner_config),
        "eval_mode": run.eval_mode,
        "num_fewshot": run.num_fewshot,
        "target_model": run.target_model,
        "model_version_id": run.model_version_id,
        "dataset_id": run.dataset_id,
        "dataset_commit_id": run.dataset_commit_id,
        "status": run.status,
        # A real-engine run that has no numbers yet (queued, running, failed, cancelled) has nothing to label: its
        # `simulated` column is only the pessimistic default until the numbers exist (AND-134).
        "simulated": bool(run.simulated)
        if run.status == "completed" or run.runner_backend in SIMULATING_BACKENDS
        else False,
        # why `simulated` is true (null when the real engine produced every number)
        "simulated_reason": summary.get("simulated_reason"),
        # tasks_total, tasks_done, current_task, task_samples_done/total, updated_at (null before it starts)
        "progress": summary.get("progress"),
        # `task_details`, `progress` and `simulated_reason` are served as their own fields
        "summary_metrics": {
            k: v for k, v in summary.items() if k not in ("task_details", "progress", "simulated_reason")
        },
        "job_id": run.job_id,
        "error": run.error,
        "created_at": _iso_utc(run.created_at),
        "started_at": _iso_utc(run.started_at),
        "finished_at": _iso_utc(run.finished_at),
    }
    if task_results is not None:
        data["task_results"] = [_task_result_out(tr, details.get(tr.task_name)) for tr in task_results]
    return data


# --- Routes -----------------------------------------------------------------


@router.get("/catalog")
def get_catalog(
    principal: ViewerAuth,
    suite: str | None = Query(default=None),
) -> dict[str, Any]:
    """Retrieve catalog of supported benchmark tasks (filtered optionally by suite)."""
    if suite is not None and suite not in VALID_SUITES:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid suite '{suite}'. Must be one of: {sorted(VALID_SUITES)}",
        )
    return {"tasks": list_catalog(suite)}


@router.get("/engines")
def get_engines(principal: ViewerAuth) -> dict[str, Any]:
    """Which backends can run for real right now (for the engine badge): the optional `lm-eval`
    package, the local model server and the approved models. Nothing here reaches the public network."""
    del principal
    text = engine_status(vision=False)
    version = lm_eval_version()
    if version is None and text["available"]:
        text = {**text, "available": False, "reason": "lm-eval is not installed (uv sync --extra engines)"}
    vision = engine_status(vision=True)
    return {
        "engines": {
            "lm_eval": {
                **text,
                "package": "lm-eval",
                "package_version": version,
                "tasks": sorted(t for t in TEXT_FIXTURES),
                "eval_modes": ["generate_until"],
            },
            "vlmeval": {
                **vision,
                "package": None,
                "package_version": None,
                "adapter": "ollama-vision-adapter",
                "tasks": sorted(t for t in VISION_FIXTURES),
                "eval_modes": ["multimodal"],
            },
        },
        "limits": {
            "max_samples": MAX_SAMPLES,
            "max_tokens": MAX_OUTPUT_TOKENS,
            "max_request_timeout_seconds": MAX_REQUEST_TIMEOUT,
            "max_run_seconds": MAX_RUN_SECONDS,
            "default_text_limit": DEFAULT_TEXT_LIMIT,
            "default_vision_limit": DEFAULT_VISION_LIMIT,
        },
    }


@router.post("/runs", status_code=status.HTTP_201_CREATED)
def create_run(
    request: Request,
    raw_body: Annotated[Any, Body()],
    db: DbSession,
    principal: MemberAuth,
    sync_exec: bool | None = Query(default=None),
) -> Response:
    """Create a new benchmark run and dispatch for execution."""
    body = parse_body(BenchmarkRunCreate, raw_body)
    is_sync = body.sync_exec if sync_exec is None else sync_exec
    if body.runner_backend is None:
        body.runner_backend = default_backend(body.tasks)  # the real engine unless a simulator is asked for

    if body.suite not in VALID_SUITES:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid benchmark suite '{body.suite}'. Must be one of: {sorted(VALID_SUITES)}",
        )

    if body.runner_backend not in VALID_BACKENDS:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid runner_backend '{body.runner_backend}'. Must be one of: {sorted(VALID_BACKENDS)}",
        )

    if body.eval_mode not in VALID_EVAL_MODES:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid eval_mode '{body.eval_mode}'. Must be one of: {sorted(VALID_EVAL_MODES)}",
        )

    try:
        validate_tasks(body.suite, body.tasks)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Secret hygiene & URL syntax/IP pre-check (egress_client enforces allowlist/DNS/pinning at runtime)
    try:
        validate_runner_config(body.runner_config, backend=body.runner_backend)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    # AND-134 for the two backends without a scorer: they call an endpoint and score the hash of its answer, so the
    # number is made up. Only a caller who asks for a simulation gets it (Z1, ciclo 9).
    if body.runner_backend in ("http", "vllm") and body.runner_config.get("allow_simulation") is not True:
        raise HTTPException(
            status_code=422,
            detail=(
                f"runner_backend '{body.runner_backend}' has no dataset scorer: its scores would be simulated. Use the "
                "real engine (omit runner_backend), or pass runner_config.allow_simulation: true for the labelled simulation"
            ),
        )

    # Anti-IDOR validation on tenant resources
    if body.model_version_id is not None:
        mv = db.scalars(
            select(ModelVersion).where(
                ModelVersion.id == body.model_version_id,
                ModelVersion.project_id == principal.project_id,
            )
        ).first()
        if mv is None:
            raise HTTPException(status_code=404, detail="model version not found")
        if mv.serving_model and normalize_tag(body.target_model.removeprefix("ollama/")) != normalize_tag(mv.serving_model):
            raise HTTPException(  # the score of one model would show up as this version's in the leaderboard
                status_code=422,
                detail=f"this model version is served as '{mv.serving_model}': target_model must be the same model",
            )

    if body.dataset_id is not None:
        ds = db.scalars(
            select(Dataset).where(
                Dataset.id == body.dataset_id,
                Dataset.project_id == principal.project_id,
            )
        ).first()
        if ds is None:
            raise HTTPException(status_code=404, detail="dataset not found")

    if body.dataset_commit_id is not None:
        dc = db.scalars(
            select(DatasetCommit).where(
                DatasetCommit.id == body.dataset_commit_id,
                DatasetCommit.project_id == principal.project_id,
            )
        ).first()
        if dc is None:
            raise HTTPException(status_code=404, detail="dataset commit not found")

    run = BenchmarkRun(
        project_id=principal.project_id,
        name=body.name,
        suite=body.suite,
        tasks=body.tasks,
        runner_backend=body.runner_backend,
        runner_config=sanitize_runner_config(body.runner_config),
        eval_mode=body.eval_mode,
        num_fewshot=body.num_fewshot,
        target_model=body.target_model,
        model_version_id=body.model_version_id,
        dataset_id=body.dataset_id,
        dataset_commit_id=body.dataset_commit_id,
        status="queued",
        simulated=get_benchmark_engine(body.runner_backend).simulated,
        summary_metrics={},
    )
    db.add(run)
    db.flush()

    if is_sync and is_test_env():
        db.commit()
        try:
            run_benchmark_job(request.app.state.session_factory, run.id)
        except (EngineUnavailable, EgressError, BenchmarkCredentialError, RuntimeError, ValueError):
            # run_benchmark_job already persisted failed status and sanitized error
            pass
        db.expire_all()
        run = db.get(BenchmarkRun, run.id)  # type: ignore[assignment]
        task_results = db.scalars(
            select(BenchmarkTaskResult)
            .where(BenchmarkTaskResult.benchmark_run_id == run.id)
            .order_by(BenchmarkTaskResult.task_name)
        ).all()
        return Response(
            content=json.dumps(_run_out(run, list(task_results))),
            status_code=201,
            media_type="application/json",
        )

    job = jobs.enqueue(
        db,
        principal.project_id,
        benchmark_job_kind("benchmark.run", run.runner_backend, run.tasks),
        {"benchmark_run_id": run.id},
        quota=request.app.state.settings.max_open_jobs_per_project,
    )
    run.job_id = job.id
    db.commit()
    db.refresh(run)

    return Response(
        content=json.dumps(_run_out(run, [])),
        status_code=201,
        media_type="application/json",
    )


@router.get("/runs")
def list_runs(
    db: DbSession,
    principal: ViewerAuth,
    suite: str | None = Query(default=None),
    status: str | None = Query(default=None),
    model_version_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    """List benchmark runs in the current project with optional filtering."""
    query = select(BenchmarkRun).where(BenchmarkRun.project_id == principal.project_id)
    if suite is not None:
        query = query.where(BenchmarkRun.suite == suite)
    if status is not None:
        query = query.where(BenchmarkRun.status == status)
    if model_version_id is not None:
        query = query.where(BenchmarkRun.model_version_id == model_version_id)

    query = query.order_by(BenchmarkRun.created_at.desc()).limit(limit)
    runs = db.scalars(query).all()
    return {"runs": [_run_out(r) for r in runs]}


@router.get("/runs/{run_id}")
def get_run(
    run_id: str,
    db: DbSession,
    principal: ViewerAuth,
) -> dict[str, Any]:
    """Get benchmark run details including per-task results."""
    run = db.scalars(
        select(BenchmarkRun).where(
            BenchmarkRun.id == run_id,
            BenchmarkRun.project_id == principal.project_id,
        )
    ).first()
    if run is None:
        raise HTTPException(status_code=404, detail="benchmark run not found")

    task_results = db.scalars(
        select(BenchmarkTaskResult)
        .where(BenchmarkTaskResult.benchmark_run_id == run.id)
        .order_by(BenchmarkTaskResult.task_name)
    ).all()

    return _run_out(run, list(task_results))


@router.post("/runs/{run_id}/cancel")
def cancel_run(
    run_id: str,
    db: DbSession,
    principal: MemberAuth,
) -> dict[str, Any]:
    """Cancel a queued or running benchmark run."""
    run = db.scalars(
        select(BenchmarkRun).where(
            BenchmarkRun.id == run_id,
            BenchmarkRun.project_id == principal.project_id,
        )
    ).first()
    if run is None:
        raise HTTPException(status_code=404, detail="benchmark run not found")

    if run.status in ("completed", "failed", "cancelled"):
        task_results = db.scalars(
            select(BenchmarkTaskResult)
            .where(BenchmarkTaskResult.benchmark_run_id == run.id)
            .order_by(BenchmarkTaskResult.task_name)
        ).all()
        return _run_out(run, list(task_results))

    run.status = "cancelled"
    run.finished_at = utcnow()

    if run.job_id is not None:
        job = db.get(Job, run.job_id)
        jobs.cancel_queued(job)

    db.commit()
    db.refresh(run)

    task_results = db.scalars(
        select(BenchmarkTaskResult)
        .where(BenchmarkTaskResult.benchmark_run_id == run.id)
        .order_by(BenchmarkTaskResult.task_name)
    ).all()

    return _run_out(run, list(task_results))
