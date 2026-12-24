"""Synthetic golden dataset API (D1 of ciclo 10, AND-120).

`POST /api/v1/synthetic/jobs` reads and chunks the source, answers with the call estimate and queues
`synthetic.generate` (202). With `dry_run: true` it only answers the estimate (200) and queues nothing, so the cost on
the local model (about 0.4 requests per second for `qwen2.5:7b` on the Mac) is known before starting. The generator
is the local model (`ollama`, default `qwen2.5:7b`) or the deterministic `fake` (simulated, for tests): endpoints and
keys never come from the request (ADR-016, ADR-018), and a paid provider cannot be asked for.

Sources: `{type: "dataset_version", dataset_id, commit_id?}` (the head of the default branch when no commit is
given), `{type: "artifact", artifact_id}` (a ready text artifact of the project) or `{type: "texts", texts}`.
"""

from __future__ import annotations

import secrets
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from matrix_server.api.artifacts import get_store
from matrix_server.api.datasets import get_dataset_or_404, iso_utc, parse_body
from matrix_server.artifacts.models import Artifact
from matrix_server.auth import Principal, Role, project_of, require
from matrix_server.evals.providers import ProviderError
from matrix_server.storage import jobs
from matrix_server.storage.db import get_db
from matrix_server.storage.locks import SYNTHETIC_LOCK_NS, LockTimeout, xact_lock
from matrix_server.storage.models import Dataset, DatasetBranch, DatasetCommit, SyntheticJob
from matrix_server.synthetic import generator as gen
from matrix_server.synthetic.sources import (
    MAX_INLINE_CHARS,
    MAX_TEXT_CHARS,
    MAX_TEXTS,
    SourceError,
    check_generator,
    is_text_media,
    load_texts,
)
from matrix_server.workers.synthetic_handlers import SYNTHETIC_JOB

DbSession = Annotated[Session, Depends(get_db)]
ProjectId = Annotated[str, Depends(project_of(Role.VIEWER))]  # reads
MemberAuth = Annotated[Principal, Depends(require(Role.MEMBER))]  # writes

router = APIRouter(prefix="/api/v1/synthetic", tags=["synthetic"])

# Jobs queued or running at once per project: each one keeps the local model busy for minutes.
MAX_OPEN_SYNTHETIC_JOBS = 2
DEFAULT_LIST_LIMIT = 50
MAX_LIST_LIMIT = 200
MAX_SEED = 2**31 - 1

Evolution = Literal["simple", "reasoning", "multi_context", "conditional"]


class DatasetVersionSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["dataset_version"]
    dataset_id: str = Field(min_length=1, max_length=32)
    commit_id: str | None = Field(default=None, min_length=1, max_length=32)


class ArtifactSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["artifact"]
    artifact_id: str = Field(min_length=1, max_length=32)


class TextsSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["texts"]
    texts: list[Annotated[str, Field(max_length=MAX_TEXT_CHARS)]] = Field(min_length=1, max_length=MAX_TEXTS)

    @field_validator("texts")
    @classmethod
    def _bounded(cls, value: list[str]) -> list[str]:
        if sum(len(t) for t in value) > MAX_INLINE_CHARS:
            raise ValueError(f"texts too long (limit {MAX_INLINE_CHARS} characters in all)")
        return value


class GeneratorChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")  # no endpoint, key or option can ride along

    provider: Literal["ollama", "fake"]
    name: str | None = Field(default=None, min_length=1, max_length=200)


class SyntheticCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    source: Annotated[DatasetVersionSource | ArtifactSource | TextsSource, Field(discriminator="type")]
    num_samples: int = Field(default=gen.DEFAULT_NUM_SAMPLES, ge=1, le=gen.MAX_NUM_SAMPLES)
    evolutions: list[Evolution] = Field(default_factory=lambda: list(gen.EVOLUTIONS), min_length=1,
                                        max_length=len(gen.EVOLUTIONS))
    seed: int | None = Field(default=None, ge=0, le=MAX_SEED)
    chunk_chars: int = Field(default=gen.DEFAULT_CHUNK_CHARS, ge=gen.MIN_CHUNK_CHARS, le=gen.MAX_CHUNK_CHARS)
    max_chunks: int = Field(default=gen.DEFAULT_MAX_CHUNKS, ge=1, le=gen.MAX_CHUNKS)
    target_dataset_id: str | None = Field(default=None, min_length=1, max_length=32)
    output_name: str | None = Field(default=None, min_length=1, max_length=200)
    generator: GeneratorChoice | None = None
    dry_run: bool = False

    @field_validator("evolutions")
    @classmethod
    def _unique(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("evolutions must not repeat")
        return value


def _bad(message: str, status: int = 422) -> HTTPException:
    return HTTPException(status_code=status, detail=message)


def _resolve_commit(db: Session, project_id: str, dataset_id: str, commit_id: str | None) -> DatasetCommit:
    if commit_id is None:
        branch = db.scalars(
            select(DatasetBranch)
            .where(DatasetBranch.dataset_id == dataset_id, DatasetBranch.project_id == project_id,
                   DatasetBranch.head_commit_id.is_not(None))
            .order_by(DatasetBranch.is_default.desc(), (DatasetBranch.name == "main").desc(), DatasetBranch.name)
        ).first()
        if branch is None:
            raise _bad("the source dataset has no commit yet: commit its items first "
                       "(POST /api/v1/datasets/{dataset_id}/commits)")
        commit_id = branch.head_commit_id
    commit = db.scalars(select(DatasetCommit).where(
        DatasetCommit.id == commit_id, DatasetCommit.dataset_id == dataset_id,
        DatasetCommit.project_id == project_id)).first()
    if commit is None:
        raise _bad("commit not found in this dataset", 404)
    return commit


def _stored_source(db: Session, project_id: str, body: SyntheticCreate) -> dict[str, Any]:
    """The source as the job keeps it: pinned to a commit or an artifact's content hash."""
    src = body.source
    if isinstance(src, DatasetVersionSource):
        dataset = get_dataset_or_404(db, project_id, src.dataset_id)
        commit = _resolve_commit(db, project_id, dataset.id, src.commit_id)
        return {"type": "dataset_version", "dataset_id": dataset.id, "commit_id": commit.id,
                "tree_hash": commit.tree_hash}
    if isinstance(src, ArtifactSource):
        artifact = db.scalars(select(Artifact).where(
            Artifact.id == src.artifact_id, Artifact.project_id == project_id)).first()
        if artifact is None:
            raise _bad("artifact not found", 404)
        if artifact.status != "ready":
            raise _bad("the artifact is not ready (its upload is not complete)")
        if not is_text_media(artifact.media_type):
            raise _bad(f"the artifact is not text ({artifact.media_type}); upload a text, Markdown or JSON file")
        return {"type": "artifact", "artifact_id": artifact.id, "sha256": artifact.sha256, "name": artifact.name}
    return {"type": "texts", "texts": list(src.texts)}


def _public_source(source: dict[str, Any]) -> dict[str, Any]:
    """The source without the inline texts themselves (their count and size instead)."""
    if source.get("type") == "texts":
        texts = source.get("texts") or []
        return {"type": "texts", "text_count": len(texts), "chars": sum(len(str(t)) for t in texts)}
    return dict(source)


def _out(row: SyntheticJob, *, with_discards: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": row.id,
        "name": row.name,
        "status": row.status,
        "error": row.error,
        "source": _public_source(row.source or {}),
        "params": row.params,
        "generator_requested": row.generator,
        "generator_kind": row.generator_kind,
        "generator_model": row.generator_model,
        "embedder": row.embedder,
        "simulated": row.simulated,
        "target_dataset_id": row.target_dataset_id,
        "output": {"dataset_id": row.output_dataset_id, "commit_id": row.output_commit_id,
                   "name": row.output_name},
        "estimate": row.estimate,
        "summary": row.summary,
        "created_by": row.created_by,
        "created_at": iso_utc(row.created_at),
        "started_at": iso_utc(row.started_at),
        "finished_at": iso_utc(row.finished_at),
    }
    if with_discards:
        out["discards"] = row.discards or []
    return out


@router.post("/jobs", status_code=202)
def create_synthetic_job(
    request: Request, db: DbSession, principal: MemberAuth, payload: Annotated[dict[str, Any], Body()]
) -> Any:
    project_id = principal.project_id
    body = parse_body(SyntheticCreate, payload)
    try:
        provider, model = check_generator(body.generator.model_dump() if body.generator else None)
    except ProviderError as exc:
        raise _bad(f"generator not usable: {exc.message or exc}") from None
    target: Dataset | None = None
    if body.target_dataset_id is not None:
        if body.output_name is not None:
            raise _bad("give either target_dataset_id or output_name, not both")
        target = get_dataset_or_404(db, project_id, body.target_dataset_id)
    elif body.output_name is not None and db.scalars(select(Dataset.id).where(
            Dataset.project_id == project_id, Dataset.name == body.output_name)).first() is not None:
        raise _bad(f"a dataset named {body.output_name!r} already exists; use target_dataset_id to add to it", 409)
    source = _stored_source(db, project_id, body)
    try:
        texts = load_texts(db, project_id, source, get_store(request.app).open)
    except SourceError as exc:
        raise _bad(str(exc)) from None
    chunking = gen.chunk_texts(texts, chunk_chars=body.chunk_chars, max_chunks=body.max_chunks)
    if not chunking.chunks:
        raise _bad("the source has no text to generate from")
    if "multi_context" in body.evolutions and len(chunking.chunks) < 2:
        raise _bad("multi_context needs at least two chunks: give more text, a smaller chunk_chars, "
                   "or leave multi_context out")
    seed = body.seed if body.seed is not None else secrets.randbelow(MAX_SEED)
    estimate = gen.estimate(num_samples=body.num_samples, evolutions=body.evolutions,
                            chunk_count=len(chunking.chunks), chunk_chars=body.chunk_chars,
                            max_chunk_chars=max(len(c.text) for c in chunking.chunks))
    estimate["chunks_truncated"] = chunking.truncated
    params = {"num_samples": body.num_samples, "evolutions": list(body.evolutions), "seed": seed,
              "chunk_chars": body.chunk_chars, "max_chunks": body.max_chunks}
    generator_out = {"provider": provider, "name": model}
    if body.dry_run:
        return JSONResponse(status_code=200, content={
            "dry_run": True, "estimate": estimate, "params": params, "generator": generator_out,
            "simulated": provider == "fake", "source": _public_source(source),
        })
    # The count and the insert are one step per project, as for calibrations and scans.
    try:
        xact_lock(db, SYNTHETIC_LOCK_NS, project_id)
    except LockTimeout:
        raise HTTPException(status_code=503, detail="synthetic jobs are busy; retry") from None
    open_count = db.scalar(select(func.count(SyntheticJob.id)).where(
        SyntheticJob.project_id == project_id, SyntheticJob.status.in_(("queued", "running")))) or 0
    if open_count >= MAX_OPEN_SYNTHETIC_JOBS:
        return JSONResponse(
            status_code=429,
            content={"detail": {"code": "synthetic_quota_exceeded",
                                "message": f"{open_count} synthetic jobs already queued or running",
                                "limit": MAX_OPEN_SYNTHETIC_JOBS}},
            headers={"Retry-After": "60"},
        )
    row = SyntheticJob(
        project_id=project_id,
        name=body.name or f"synthetic {source['type']} ({body.num_samples} pairs)",
        status="queued",
        source=source,
        params=params,
        generator=body.generator.model_dump() if body.generator else None,
        generator_kind="fake" if provider == "fake" else "llm",
        generator_model=model,
        simulated=provider == "fake",
        target_dataset_id=target.id if target is not None else None,
        output_name=body.output_name,
        estimate=estimate,
        created_by=principal.actor_id,
    )
    db.add(row)
    db.flush()
    jobs.enqueue(db, project_id, SYNTHETIC_JOB,
                 {"synthetic_id": row.id, "max_items": request.app.state.settings.max_dataset_commit_items},
                 quota=request.app.state.settings.max_open_jobs_per_project)
    return {"id": row.id, "status": row.status, "estimate": estimate, "params": params,
            "generator": generator_out, "simulated": row.simulated}


@router.get("/jobs")
def list_synthetic_jobs(
    db: DbSession,
    project_id: ProjectId,
    limit: Annotated[int, Query(ge=1, le=MAX_LIST_LIMIT)] = DEFAULT_LIST_LIMIT,
    status: Annotated[Literal["queued", "running", "done", "failed"] | None, Query()] = None,
) -> dict[str, Any]:
    query = select(SyntheticJob).where(SyntheticJob.project_id == project_id)
    if status is not None:
        query = query.where(SyntheticJob.status == status)
    rows = db.scalars(query.order_by(SyntheticJob.created_at.desc(), SyntheticJob.id).limit(limit)).all()
    return {"items": [_out(r) for r in rows]}


@router.get("/jobs/{synthetic_id}")
def get_synthetic_job(synthetic_id: str, db: DbSession, project_id: ProjectId) -> dict[str, Any]:
    row = db.scalars(select(SyntheticJob).where(
        SyntheticJob.id == synthetic_id, SyntheticJob.project_id == project_id)).first()
    if row is None:
        raise HTTPException(status_code=404, detail="synthetic job not found")
    return _out(row, with_discards=True)
