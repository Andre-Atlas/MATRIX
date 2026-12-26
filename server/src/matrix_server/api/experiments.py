"""Experiments API: prompt x model matrix over a dataset (spec section 4, Datasets e experimentos).

Regressions against the baseline are computed on read from the stored results (no extra column):
they always reflect the current baseline/experiment results. A metric whose baseline and current scores
come from different judges is not compared (`regressions_incomparable`, reason `judge_model` or
`simulated`); `POST /experiments/{id}/rejudge` scores an experiment's outputs again with the current
judge, as a new experiment (J1, ciclo 8), so a baseline can be brought to the judge used now.
"""

from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from matrix_server.api.datasets import get_dataset_or_404, iso_utc, parse_body
from matrix_server.auth import Role, project_of
from matrix_server.evals.metrics import build_metric
from matrix_server.evals.providers import get_provider
from matrix_server.evals.runner import (
    SUMMARY_META_KEY,
    find_incomparable,
    find_regressions,
    max_cells,
    with_provenance,
)
from matrix_server.prompts import PROMPT_TYPES, PromptValidationError, validate_template
from matrix_server.storage import jobs
from matrix_server.storage.db import get_db
from matrix_server.storage.models import (
    DatasetItem,
    Experiment,
    ExperimentResult,
    PromptLabel,
    PromptVersion,
)

DbSession = Annotated[Session, Depends(get_db)]
ProjectId = Annotated[str, Depends(project_of(Role.VIEWER))]  # reads
MemberProjectId = Annotated[str, Depends(project_of(Role.MEMBER))]  # writes

router = APIRouter(prefix="/api/v1", tags=["experiments"])

MAX_VARIANTS = 10
MAX_METRICS = 20
MAX_PARAMS_BYTES = 10_000
# Keys the caller must not override in the provider request payload.
RESERVED_PARAMS = frozenset({"model", "messages", "stream", "system"})


class ExperimentRejudge(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    # Omitted: the rejudged experiment's own baseline. Null: no baseline.
    baseline_experiment_id: str | None = Field(default=None, max_length=32)


class ExperimentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    dataset_id: str = Field(min_length=1, max_length=32)
    baseline_experiment_id: str | None = Field(default=None, max_length=32)
    variants: list[dict[str, Any]] = Field(min_length=1, max_length=MAX_VARIANTS)
    metrics: list[dict[str, Any]] = Field(min_length=1, max_length=MAX_METRICS)


def _bad(message: str) -> HTTPException:
    return HTTPException(status_code=422, detail=message)


def _validate_prompt(db: Session, project_id: str, i: int, prompt: Any) -> dict[str, Any]:
    if not isinstance(prompt, dict):
        raise _bad(f"variants[{i}].prompt must be an object")
    if "template" in prompt:
        if set(prompt) - {"template", "type"}:
            raise _bad(f"variants[{i}].prompt: inline prompts take only 'template' and 'type'")
        ptype = prompt.get("type", "text")
        if ptype not in PROMPT_TYPES:
            raise _bad(f"variants[{i}].prompt.type must be 'text' or 'chat'")
        try:
            validate_template(ptype, prompt["template"])
        except PromptValidationError as exc:
            raise _bad(f"variants[{i}].prompt: {exc}") from exc
        return {"template": prompt["template"], "type": ptype}
    name, version = prompt.get("name"), prompt.get("version")
    if not isinstance(name, str) or not name or set(prompt) - {"name", "version"}:
        raise _bad(f"variants[{i}].prompt must be {{name, version}} or {{template, type}}")
    if isinstance(version, str):  # a label (e.g. "production") is pinned to its current version
        version = db.scalar(
            select(PromptLabel.version).where(
                PromptLabel.project_id == project_id, PromptLabel.name == name, PromptLabel.label == version
            )
        )
    if not isinstance(version, int) or isinstance(version, bool):
        raise _bad(f"variants[{i}].prompt: version of prompt {name!r} not found")
    exists = db.scalar(
        select(PromptVersion.id).where(
            PromptVersion.project_id == project_id, PromptVersion.name == name, PromptVersion.version == version
        )
    )
    if exists is None:
        raise _bad(f"variants[{i}].prompt: prompt {name!r} version {version} not found")
    return {"name": name, "version": version}


def _validate_model(i: int, model: Any) -> dict[str, Any]:
    if not isinstance(model, dict) or set(model) - {"provider", "name", "params"}:
        raise _bad(f"variants[{i}].model must be {{provider, name, params?}}")
    provider, name, params = model.get("provider"), model.get("name"), model.get("params")
    if not isinstance(provider, str) or not provider.strip():
        raise _bad(f"variants[{i}].model.provider is required")
    try:
        get_provider(provider)
    except ValueError as exc:
        raise _bad(f"variants[{i}].model: {exc}") from exc
    if not isinstance(name, str) or not name.strip() or len(name) > 200:
        raise _bad(f"variants[{i}].model.name must be a non-empty string")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise _bad(f"variants[{i}].model.params must be an object")
    reserved = sorted(set(params) & RESERVED_PARAMS)
    if reserved:
        raise _bad(f"variants[{i}].model.params must not set {reserved}")
    if len(json.dumps(params, allow_nan=False)) > MAX_PARAMS_BYTES:
        raise _bad(f"variants[{i}].model.params is too large")
    return {"provider": provider.strip().lower(), "name": name, "params": params}


def _validate_variants(db: Session, project_id: str, variants: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out, labels = [], set()
    for i, v in enumerate(variants):
        if set(v) - {"label", "prompt", "model"}:
            raise _bad(f"variants[{i}] takes only label, prompt and model")
        label = v.get("label")
        if not isinstance(label, str) or not label.strip() or len(label) > 100:
            raise _bad(f"variants[{i}].label must be a non-empty string of at most 100 characters")
        if label in labels:
            raise _bad(f"duplicate variant label {label!r}")
        labels.add(label)
        out.append(
            {
                "label": label,
                "prompt": _validate_prompt(db, project_id, i, v.get("prompt")),
                "model": _validate_model(i, v.get("model")),
            }
        )
    return out


def _validate_metrics(metrics: list[dict[str, Any]]) -> list[dict[str, Any]]:
    names = set()
    for i, spec in enumerate(metrics):
        try:
            metric = build_metric(spec)
        except ValueError as exc:
            raise _bad(f"metrics[{i}]: {exc}") from exc
        if metric.name in names:
            raise _bad(f"duplicate metric name {metric.name!r}")
        names.add(metric.name)
    return metrics


def validate_experiment_prompt(db: Session, project_id: str, prompt: Any) -> dict[str, Any]:
    """One experiment prompt (`{template, type}` or `{name, version}`), for callers outside this API (A1)."""
    try:
        return _validate_prompt(db, project_id, 0, prompt)
    except HTTPException as exc:
        raise _bad(str(exc.detail).replace("variants[0].prompt", "prompt")) from exc


def validate_experiment_metrics(metrics: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Experiment metric specs, for callers outside this API (A1)."""
    if not metrics or len(metrics) > MAX_METRICS:
        raise _bad(f"metrics must hold 1 to {MAX_METRICS} metric specs")
    return _validate_metrics(metrics)


def _provenance(summary: dict[str, Any] | None) -> dict[str, Any]:
    """Experiment-level `{judge_kind, judge_model, simulated}`; None until it ran. Experiments run
    before E2 only stored `_meta.judge`."""
    meta = (summary or {}).get(SUMMARY_META_KEY)
    if not meta:
        return {"judge_kind": None, "judge_model": None, "simulated": None}
    if "judge_kind" not in meta:
        kind = meta.get("judge")
        return {"judge_kind": kind, "judge_model": None, "simulated": kind == "heuristic"}
    return {key: meta.get(key) for key in ("judge_kind", "judge_model", "simulated")}


def _experiment_out(exp: Experiment) -> dict[str, Any]:
    return {
        "id": exp.id,
        "name": exp.name,
        "dataset_id": exp.dataset_id,
        "baseline_experiment_id": exp.baseline_experiment_id,
        "rejudged_from_experiment_id": exp.rejudged_from_experiment_id,
        "variants": exp.variants,
        "metrics": exp.metrics,
        "status": exp.status,
        "error": exp.error,
        "summary": exp.summary,
        **_provenance(exp.summary),
        "created_at": iso_utc(exp.created_at),
        "started_at": iso_utc(exp.started_at),
        "finished_at": iso_utc(exp.finished_at),
    }


def _result_out(r: ExperimentResult) -> dict[str, Any]:
    out = {
        "item_id": r.item_id,
        "variant": r.variant,
        "output": r.output,
        "latency_ms": r.latency_ms,
        "cost_usd": r.cost_usd,
        "input_tokens": r.input_tokens,
        "output_tokens": r.output_tokens,
        "error": r.error,
        "scores": with_provenance(r.scores),
    }
    if r.tool_calls:  # only when the variant asked to call a tool (N2)
        out["tool_calls"] = r.tool_calls
    return out


def _results(db: Session, experiment_id: str) -> list[ExperimentResult]:
    return list(
        db.scalars(
            select(ExperimentResult)
            .where(ExperimentResult.experiment_id == experiment_id)
            .order_by(ExperimentResult.variant, ExperimentResult.created_at, ExperimentResult.item_id)
        ).all()
    )


@router.post("/experiments", status_code=201)
def create_experiment(
    request: Request, db: DbSession, project_id: MemberProjectId, payload: Annotated[dict[str, Any], Body()]
) -> dict[str, Any]:
    body = parse_body(ExperimentCreate, payload)
    dataset = get_dataset_or_404(db, project_id, body.dataset_id)
    item_count = db.scalar(select(func.count(DatasetItem.id)).where(DatasetItem.dataset_id == dataset.id))
    if not item_count:
        raise _bad("dataset has no items")
    if item_count * len(body.variants) > max_cells():
        raise _bad(
            f"experiment too large: {item_count} items x {len(body.variants)} variants exceeds "
            f"{max_cells()} cells (MATRIX_MAX_EXPERIMENT_CELLS)"
        )
    variants = _validate_variants(db, project_id, body.variants)
    metrics = _validate_metrics(body.metrics)
    if body.baseline_experiment_id is not None:
        _check_baseline(db, project_id, body.baseline_experiment_id, dataset.id)
    exp = Experiment(
        project_id=project_id,
        name=body.name,
        dataset_id=dataset.id,
        baseline_experiment_id=body.baseline_experiment_id,
        variants=variants,
        metrics=metrics,
        status="queued",
    )
    db.add(exp)
    db.flush()
    jobs.enqueue(
        db,
        project_id,
        "experiment.run",
        {"experiment_id": exp.id},
        quota=request.app.state.settings.max_open_jobs_per_project,
    )
    return {"id": exp.id, "status": exp.status}


@router.post("/experiments/{experiment_id}/rejudge", status_code=201)
def rejudge_experiment(
    experiment_id: str,
    request: Request,
    db: DbSession,
    project_id: MemberProjectId,
    payload: Annotated[dict[str, Any] | None, Body()] = None,
) -> dict[str, Any]:
    """Score a finished experiment's stored outputs again with the current judge, as a new experiment.

    The new experiment copies the variants and metrics, points at the source in
    `rejudged_from_experiment_id`, and its run calls no variant (same outputs, latency and cost); its
    provenance names the judge configured now. The source experiment is left as it was."""
    body = parse_body(ExperimentRejudge, payload or {})
    source = db.scalars(
        select(Experiment).where(Experiment.id == experiment_id, Experiment.project_id == project_id)
    ).first()
    if source is None:
        raise HTTPException(status_code=404, detail="experiment not found")
    if source.status != "done":
        raise _bad("only a finished experiment can be rejudged")
    cells = db.scalar(select(func.count(ExperimentResult.item_id)).where(ExperimentResult.experiment_id == source.id))
    if not cells:
        raise _bad("experiment has no results to rejudge")
    if cells > max_cells():
        raise _bad(f"experiment too large: {cells} cells exceeds {max_cells()} (MATRIX_MAX_EXPERIMENT_CELLS)")
    if "baseline_experiment_id" in body.model_fields_set:
        baseline_id = body.baseline_experiment_id
    else:
        baseline_id = source.baseline_experiment_id
    if baseline_id is not None:
        _check_baseline(db, project_id, baseline_id, source.dataset_id)
    name = body.name or f"{source.name} (rejudged)"[:200]
    exp = Experiment(
        project_id=project_id,
        name=name,
        dataset_id=source.dataset_id,
        baseline_experiment_id=baseline_id,
        rejudged_from_experiment_id=source.id,
        variants=source.variants,
        metrics=source.metrics,
        status="queued",
    )
    db.add(exp)
    db.flush()
    jobs.enqueue(
        db,
        project_id,
        "experiment.run",
        {"experiment_id": exp.id},
        quota=request.app.state.settings.max_open_jobs_per_project,
    )
    return {"id": exp.id, "status": exp.status, "rejudged_from_experiment_id": source.id}


def _check_baseline(db: Session, project_id: str, baseline_id: str, dataset_id: str) -> None:
    baseline = db.scalars(
        select(Experiment).where(Experiment.id == baseline_id, Experiment.project_id == project_id)
    ).first()
    if baseline is None:
        raise _bad("baseline experiment not found")
    if baseline.status != "done" or baseline.dataset_id != dataset_id:
        raise _bad("baseline must be a finished experiment on the same dataset")


@router.get("/experiments")
def list_experiments(
    db: DbSession,
    project_id: ProjectId,
    prompt: Annotated[str | None, Query(max_length=200)] = None,
) -> dict[str, Any]:
    """The project's experiments, newest first. `prompt` keeps those with a variant that runs a version of that
    registered prompt (an inline template has no name, so it never matches)."""
    rows = db.scalars(
        select(Experiment)
        .where(Experiment.project_id == project_id)
        .order_by(Experiment.created_at.desc(), Experiment.id)
    ).all()
    if prompt is not None:
        rows = [e for e in rows if any((v.get("prompt") or {}).get("name") == prompt for v in e.variants or [])]
    return {
        "items": [
            {
                "id": e.id,
                "name": e.name,
                "dataset_id": e.dataset_id,
                "status": e.status,
                "created_at": iso_utc(e.created_at),
                "finished_at": iso_utc(e.finished_at),
                "rejudged_from_experiment_id": e.rejudged_from_experiment_id,
                "summary": e.summary,
                **_provenance(e.summary),
            }
            for e in rows
        ]
    }


@router.get("/experiments/{experiment_id}")
def get_experiment(experiment_id: str, db: DbSession, project_id: ProjectId) -> dict[str, Any]:
    exp = db.scalars(
        select(Experiment).where(Experiment.id == experiment_id, Experiment.project_id == project_id)
    ).first()
    if exp is None:
        raise HTTPException(status_code=404, detail="experiment not found")
    results = _results(db, exp.id)
    regressions: list[dict[str, Any]] = []
    incomparable: list[dict[str, Any]] = []
    if exp.baseline_experiment_id and exp.status == "done":
        baseline = _results(db, exp.baseline_experiment_id)
        regressions = find_regressions(baseline, results)
        incomparable = find_incomparable(baseline, results)
    return {
        "experiment": _experiment_out(exp),
        "results": [_result_out(r) for r in results],
        "summary": exp.summary or {},
        "regressions": regressions,
        "regressions_incomparable": incomparable,
    }
