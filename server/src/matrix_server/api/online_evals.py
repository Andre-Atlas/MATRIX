"""Online evaluations API (spec section 4, Anotação, regras e avaliação online).

The judge model is only `{provider, name}`: API keys and endpoints come from the server's
environment variables and are never accepted from clients nor persisted.
"""

from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, literal_column, select
from sqlalchemy.orm import Session

from matrix_server.auth import Role, project_of
from matrix_server.domain.spans import SpanKind
from matrix_server.evals import build_metric, get_provider
from matrix_server.online_evals import invalidate_cache
from matrix_server.storage.db import as_utc, get_db
from matrix_server.storage.models import OnlineEval, OnlineEvalNotEvaluated, Score

DbSession = Annotated[Session, Depends(get_db)]
ProjectId = Annotated[str, Depends(project_of(Role.VIEWER))]  # reads
AdminProjectId = Annotated[str, Depends(project_of(Role.ADMIN))]  # configuration (sessions only)

router = APIRouter(prefix="/api/v1", tags=["online-evals"])


class EvalFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: SpanKind | None = None
    name: str | None = Field(default=None, min_length=1, max_length=200)


class JudgeModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = Field(min_length=1, max_length=50)
    name: str = Field(min_length=1, max_length=200)


class OnlineEvalCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    metric: str = Field(min_length=1, max_length=100)
    params: dict[str, Any] = Field(default_factory=dict)
    sampling_rate: float = Field(ge=0, le=1, allow_inf_nan=False)
    filter: EvalFilter | None = None
    model: JudgeModel | None = None


def _parse(payload: Any) -> OnlineEvalCreate:
    """Validated by hand so a 422 never echoes the input (NaN would not serialize)."""
    try:
        body = OnlineEvalCreate.model_validate(payload)
    except ValidationError as exc:
        raise HTTPException(
            status_code=422, detail=exc.errors(include_input=False, include_context=False, include_url=False)
        ) from exc
    try:
        json.dumps(body.params, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="params must be finite JSON") from exc
    try:
        build_metric({"type": body.metric, "params": body.params})
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"invalid metric: {str(exc)[:300]}") from exc
    if body.model is not None:
        try:
            get_provider(body.model.provider)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"unknown provider {body.model.provider!r}") from exc
    return body


_PREFIX = "online:"  # online-eval score dedup keys: "online:{eval_id}:{trace_id}:{span_id}"


def _stats_by_eval(db: Session, project_id: str, evals: list[OnlineEval]) -> dict[str, dict[str, Any]]:
    """Counts of spans each eval scored and could not evaluate (rate None before any), for all `evals` in two
    grouped queries: one pass over the project's online scores, grouped by the eval id inside the dedup key,
    and one over `online_eval_not_evaluated` (database review: it was one LIKE scan of `scores` per eval).
    Eval ids are `new_id()` hex of a fixed length, so the id is a fixed-position substring of the key."""
    scored: dict[str, int] = {}
    simulated: dict[str, int] = {}
    lengths = {len(ev.id) for ev in evals}
    for length in lengths:  # one length in practice (32); a different one costs one more grouped query
        # Literal positions, not bind parameters: PostgreSQL would see `substr(k, $1, $2)` in SELECT and
        # `substr(k, $3, $4)` in GROUP BY as different expressions.
        eval_key = func.substr(
            Score.dedup_key, literal_column(str(len(_PREFIX) + 1)), literal_column(str(int(length)))
        )
        rows = db.execute(
            select(eval_key, Score.simulated, func.count(Score.id))
            .where(Score.project_id == project_id, Score.dedup_key.like(f"{_PREFIX}%"))
            .group_by(eval_key, Score.simulated)
        ).all()
        for eval_id, is_simulated, n in rows:
            scored[eval_id] = scored.get(eval_id, 0) + int(n)
            if is_simulated:
                simulated[eval_id] = simulated.get(eval_id, 0) + int(n)
    not_evaluated = dict(
        db.execute(
            select(OnlineEvalNotEvaluated.online_eval_id, func.count(OnlineEvalNotEvaluated.id))
            .where(OnlineEvalNotEvaluated.project_id == project_id)
            .group_by(OnlineEvalNotEvaluated.online_eval_id)
        ).all()
    ) if evals else {}
    out: dict[str, dict[str, Any]] = {}
    for ev in evals:
        n_scored, n_missed = scored.get(ev.id, 0), int(not_evaluated.get(ev.id, 0))
        total = n_scored + n_missed
        out[ev.id] = {
            "scored": n_scored,
            "scored_simulated": simulated.get(ev.id, 0),
            "not_evaluated": n_missed,
            "not_evaluated_rate": n_missed / total if total else None,
        }
    return out


def _out(ev: OnlineEval) -> dict[str, Any]:
    created = as_utc(ev.created_at)
    return {
        "id": ev.id,
        "name": ev.name,
        "metric": ev.metric,
        "params": ev.params or {},
        "sampling_rate": ev.sampling_rate,
        "filter": ev.filter or {},
        "model": ev.model,
        "enabled": ev.enabled,
        "created_at": created.isoformat().replace("+00:00", "Z") if created else None,
    }


@router.post("/online-evals", status_code=201)
def create_online_eval(
    db: DbSession, project_id: AdminProjectId, payload: Annotated[Any, Body()] = None
) -> dict[str, Any]:
    body = _parse(payload)
    duplicate = db.scalars(
        select(OnlineEval.id).where(OnlineEval.project_id == project_id, OnlineEval.name == body.name)
    ).first()
    if duplicate is not None:
        raise HTTPException(status_code=409, detail="an online eval with this name already exists")
    ev = OnlineEval(
        project_id=project_id,
        name=body.name,
        metric=body.metric,
        params=body.params,
        sampling_rate=body.sampling_rate,
        filter=body.filter.model_dump(mode="json", exclude_none=True) if body.filter else {},
        model=body.model.model_dump() if body.model else None,
        enabled=True,
    )
    db.add(ev)
    db.flush()
    out = _out(ev)
    db.commit()
    invalidate_cache(project_id)
    return out


@router.get("/online-evals")
def list_online_evals(db: DbSession, project_id: ProjectId) -> dict[str, Any]:
    rows = db.scalars(
        select(OnlineEval)
        .where(OnlineEval.project_id == project_id)
        .order_by(OnlineEval.created_at, OnlineEval.id)
    ).all()
    stats = _stats_by_eval(db, project_id, list(rows))
    return {"items": [{**_out(r), "stats": stats[r.id]} for r in rows]}


@router.delete("/online-evals/{online_eval_id}", status_code=204)
def delete_online_eval(online_eval_id: str, db: DbSession, project_id: AdminProjectId) -> Response:
    ev = db.scalars(
        select(OnlineEval).where(OnlineEval.id == online_eval_id, OnlineEval.project_id == project_id)
    ).first()
    if ev is None:
        raise HTTPException(status_code=404, detail="online eval not found")
    db.delete(ev)
    db.commit()
    invalidate_cache(project_id)
    return Response(status_code=204)
