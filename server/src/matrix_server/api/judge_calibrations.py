"""Judge calibration API (ADR-019, contract `docs/atlas/2026-12-19-ciclo5/contracts/j1-calibracao-juiz.md`).

A calibration set is an ordinary dataset whose commit items carry `metadata.calibration` (the judged
answer and the human label per judge metric). `POST /judge/calibrations` pins one immutable version of
it (a commit) and queues `judge.calibrate`; the job stores the agreement per metric with its provenance.
The judge is the configured one, or `{provider, name}` with provider `ollama` or `fake` only: endpoints
and keys never come from the request (ADR-018), and a calibration cannot point at a paid provider the
operator did not configure.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from importlib import resources
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from matrix_server.api.datasets import get_dataset_or_404, iso_utc, parse_body
from matrix_server.auth import Principal, Role, project_of, require
from matrix_server.datasets.versioning import CommitItemLimitError, commit_changes
from matrix_server.evals.calibration import CALIBRATION_METRICS, parse_case
from matrix_server.storage import jobs
from matrix_server.storage.db import get_db
from matrix_server.storage.locks import CALIBRATION_LOCK_NS, LockTimeout, xact_lock
from matrix_server.storage.models import (
    Dataset,
    DatasetBranch,
    DatasetCommit,
    DatasetCommitItem,
    DatasetItem,
    JudgeCalibration,
)
from matrix_server.workers.calibration_handlers import CALIBRATE_JOB, load_cases

DbSession = Annotated[Session, Depends(get_db)]
ProjectId = Annotated[str, Depends(project_of(Role.VIEWER))]  # reads
MemberAuth = Annotated[Principal, Depends(require(Role.MEMBER))]  # writes

router = APIRouter(prefix="/api/v1/judge", tags=["judge"])

# Dozens of cases per metric is the intended size; the cap bounds one job's judge calls.
MAX_CALIBRATION_CASES = 500
# Calibrations queued or running at once per project: each is hundreds of judge calls.
MAX_OPEN_CALIBRATIONS = 2
DEFAULT_LIST_LIMIT = 50
MAX_LIST_LIMIT = 200
STARTER_SET_NAME = "judge-calibration-starter"
STARTER_RESOURCE = "calibration_starter.json"
# Written into every item's metadata when the starter set is created: the set is recognized by it, not by
# its name, which any member can also give to a dataset of their own (Z1 of cycle 5).
STARTER_MARK = "calibration_starter"

MetricType = Literal["faithfulness", "answer_relevancy", "context_precision", "g_eval",
                     "context_recall", "factual_correctness", "noise_sensitivity",
                     "agent_goal_accuracy", "knowledge_retention", "role_adherence", "conversation_completeness"]


class JudgeChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")  # no endpoint, key or option can ride along

    provider: Literal["ollama", "fake"]
    name: str | None = Field(default=None, min_length=1, max_length=200)


class CalibrationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    dataset_id: str = Field(min_length=1, max_length=32)
    commit_id: str | None = Field(default=None, min_length=1, max_length=32)
    metrics: list[MetricType] | None = Field(default=None, min_length=1, max_length=len(CALIBRATION_METRICS))
    judge: JudgeChoice | None = None


def _bad(message: str, status: int = 422) -> HTTPException:
    return HTTPException(status_code=status, detail=message)


def _resolve_commit(db: Session, project_id: str, dataset_id: str, commit_id: str | None) -> DatasetCommit:
    """The pinned set version: the given commit of this dataset, else the head of its default branch."""
    if commit_id is None:
        branch = db.scalars(
            select(DatasetBranch)
            .where(DatasetBranch.dataset_id == dataset_id, DatasetBranch.project_id == project_id,
                   DatasetBranch.head_commit_id.is_not(None))
            .order_by(DatasetBranch.is_default.desc(), (DatasetBranch.name == "main").desc(), DatasetBranch.name)
        ).first()
        if branch is None:
            raise _bad("the calibration set has no commit yet: commit its items first "
                       "(POST /api/v1/datasets/{dataset_id}/commits)")
        commit_id = branch.head_commit_id
    commit = db.scalars(
        select(DatasetCommit).where(
            DatasetCommit.id == commit_id, DatasetCommit.dataset_id == dataset_id,
            DatasetCommit.project_id == project_id,
        )
    ).first()
    if commit is None:
        raise _bad("commit not found in this dataset", 404)
    return commit


def _unreviewed_for(db: Session, cals: Sequence[JudgeCalibration]) -> dict[str, list[str]]:
    """Per run id, the metrics whose starter labels still wait for review. Only a run over the starter set
    (items carrying `STARTER_MARK`) has any; a member's own set has none, whatever its name. Runs over the same
    version share one read, and the starter document is read once."""
    starter: dict[tuple[str, str], bool] = {}
    for key in {(c.project_id, c.commit_id) for c in cals if c.commit_id is not None}:
        metas = db.scalars(select(DatasetCommitItem.metadata_).where(
            DatasetCommitItem.commit_id == key[1], DatasetCommitItem.project_id == key[0]).limit(1000)).all()
        starter[key] = any(isinstance(m, dict) and isinstance(m.get(STARTER_MARK), dict) for m in metas)
    waiting = _unreviewed(_starter_document()) if any(starter.values()) else []
    return {c.id: [m for m in waiting if m in (c.metric_types or [])] if starter.get((c.project_id, c.commit_id or ""))
            else [] for c in cals}


def _out(cal: JudgeCalibration, *, with_cases: bool = False, unreviewed: list[str] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "unreviewed_metrics": unreviewed or [],
        "id": cal.id,
        "name": cal.name,
        "status": cal.status,
        "error": cal.error,
        "set": {
            "dataset_id": cal.dataset_id,
            "commit_id": cal.commit_id,
            "tree_hash": cal.set_tree_hash,
            "draft": cal.set_draft,
            "case_count": cal.case_count,
        },
        "metrics": cal.metric_types,
        "judge_requested": cal.judge,
        "judge_kind": cal.judge_kind,
        "judge_model": cal.judge_model,
        "prompt_hash": cal.prompt_hash,
        "simulated": cal.simulated,
        "summary": cal.summary,
        "created_by": cal.created_by,
        "created_at": iso_utc(cal.created_at),
        "started_at": iso_utc(cal.started_at),
        "finished_at": iso_utc(cal.finished_at),
    }
    if with_cases:
        out["cases"] = cal.cases or []
    return out


@router.post("/calibrations", status_code=201)
def create_calibration(
    request: Request, db: DbSession, principal: MemberAuth, payload: Annotated[dict[str, Any], Body()]
) -> dict[str, Any]:
    project_id = principal.project_id
    body = parse_body(CalibrationCreate, payload)
    dataset = get_dataset_or_404(db, project_id, body.dataset_id)
    commit = _resolve_commit(db, project_id, dataset.id, body.commit_id)
    item_count = db.scalar(select(func.count(DatasetCommitItem.id)).where(
        DatasetCommitItem.commit_id == commit.id, DatasetCommitItem.project_id == project_id)) or 0
    if item_count > MAX_CALIBRATION_CASES:
        raise _bad(f"calibration set too large: {item_count} items (limit {MAX_CALIBRATION_CASES})")
    cases = load_cases(db, project_id, commit.id)
    if not cases:
        raise _bad("no labeled case in this set version: items need metadata.calibration "
                   "with an output and labels")
    present = [m for m in CALIBRATION_METRICS if any(m in c.labels for c in cases)]
    metric_types = [m for m in CALIBRATION_METRICS if m in set(body.metrics)] if body.metrics else present
    missing = [m for m in metric_types if m not in present]
    if missing:
        raise _bad(f"no human label in this set version for: {', '.join(missing)}")
    # The count and the insert (committed with the request) are one step per project, as for the job and
    # safety scan quotas: two concurrent requests cannot both see one free slot (Z1 of cycle 5).
    try:
        xact_lock(db, CALIBRATION_LOCK_NS, project_id)
    except LockTimeout:
        raise HTTPException(status_code=503, detail="calibrations are busy; retry") from None
    open_count = db.scalar(select(func.count(JudgeCalibration.id)).where(
        JudgeCalibration.project_id == project_id, JudgeCalibration.status.in_(("queued", "running")))) or 0
    if open_count >= MAX_OPEN_CALIBRATIONS:
        return JSONResponse(  # type: ignore[return-value]
            status_code=429,
            content={"detail": {"code": "calibration_quota_exceeded",
                                "message": f"{open_count} calibrations already queued or running",
                                "limit": MAX_OPEN_CALIBRATIONS}},
            headers={"Retry-After": "60"},
        )
    cal = JudgeCalibration(
        project_id=project_id,
        name=body.name or f"{dataset.name} @ {commit.id[:8]}",
        dataset_id=dataset.id,
        commit_id=commit.id,
        set_tree_hash=commit.tree_hash,
        set_draft=any(c.draft for c in cases),
        case_count=len(cases),
        metric_types=metric_types,
        judge=body.judge.model_dump() if body.judge else None,
        status="queued",
        created_by=principal.actor_id,
    )
    db.add(cal)
    db.flush()
    jobs.enqueue(db, project_id, CALIBRATE_JOB, {"calibration_id": cal.id},
                 quota=request.app.state.settings.max_open_jobs_per_project)
    return {"id": cal.id, "status": cal.status}


@router.get("/calibrations")
def list_calibrations(
    db: DbSession,
    project_id: ProjectId,
    limit: Annotated[int, Query(ge=1, le=MAX_LIST_LIMIT)] = DEFAULT_LIST_LIMIT,
    dataset_id: Annotated[str | None, Query(max_length=32)] = None,
) -> dict[str, Any]:
    query = select(JudgeCalibration).where(JudgeCalibration.project_id == project_id)
    if dataset_id is not None:
        query = query.where(JudgeCalibration.dataset_id == dataset_id)
    rows = db.scalars(
        query.order_by(JudgeCalibration.created_at.desc(), JudgeCalibration.id).limit(limit)
    ).all()
    unreviewed = _unreviewed_for(db, rows)
    return {"items": [_out(c, unreviewed=unreviewed[c.id]) for c in rows]}


@router.get("/calibrations/{calibration_id}")
def get_calibration(calibration_id: str, db: DbSession, project_id: ProjectId) -> dict[str, Any]:
    cal = db.scalars(select(JudgeCalibration).where(
        JudgeCalibration.id == calibration_id, JudgeCalibration.project_id == project_id)).first()
    if cal is None:
        raise HTTPException(status_code=404, detail="calibration not found")
    return _out(cal, with_cases=True, unreviewed=_unreviewed_for(db, [cal])[cal.id])


def _starter_document() -> dict[str, Any]:
    text = resources.files("matrix_server.evals").joinpath(STARTER_RESOURCE).read_text(encoding="utf-8")
    return json.loads(text)


def _starter_state(db: Session, project_id: str, commit: DatasetCommit | None) -> tuple[bool, bool]:
    """(starter, draft) of an existing dataset named like the starter set, at `commit`.

    `starter`: some item of the version carries `STARTER_MARK` (written at creation). `draft` always comes
    from the cases (`metadata.calibration.draft`), never from the name: a member's own dataset with that
    name, or a starter set whose labels were reviewed, is not shown as draft; a starter set created before
    the mark existed still is, through its cases."""
    if commit is None:
        return False, False
    metas = db.scalars(select(DatasetCommitItem.metadata_).where(
        DatasetCommitItem.commit_id == commit.id, DatasetCommitItem.project_id == project_id)).all()
    starter = any(isinstance(m, dict) and isinstance(m.get(STARTER_MARK), dict) for m in metas)
    draft = any(c.draft for c in load_cases(db, project_id, commit.id))
    return starter, draft


def _unreviewed(doc: dict[str, Any]) -> list[str]:
    """Metrics whose starter labels were written by Claude and not reviewed yet (versions 3 and 4: the RAG
    and the conversation metrics)."""
    raw = doc.get("unreviewed_metrics")
    return [m for m in raw if isinstance(m, str) and m in CALIBRATION_METRICS] if isinstance(raw, list) else []


@router.post("/calibration-sets/starter", status_code=201)
def create_starter_set(request: Request, db: DbSession, principal: MemberAuth) -> Any:
    """The starter set (labels written by Claude and reviewed by André in version 2; ADR-019 §5) as a dataset
    with one commit, every item marked with `STARTER_MARK`. Idempotent by name: when the project already has a
    dataset with that name, its current version is returned (200) with `starter` (the mark is there) and
    `draft` computed from its cases."""
    project_id = principal.project_id
    doc = _starter_document()
    existing = db.scalars(
        select(Dataset).where(Dataset.project_id == project_id, Dataset.name == STARTER_SET_NAME)).first()
    if existing is not None:
        try:
            commit = _resolve_commit(db, project_id, existing.id, None)
        except HTTPException:
            commit = None
        starter, draft = _starter_state(db, project_id, commit)
        body = {"dataset_id": existing.id, "commit_id": commit.id if commit else None,
                "case_count": commit.item_count if commit else 0, "draft": draft, "starter": starter,
                "created": False}
        return JSONResponse(status_code=200, content=body)
    # `draft` comes from the cases, as for an existing set (`_starter_state`), never from a constant.
    draft = any((parsed := parse_case(case)) is not None and parsed.draft for case in doc["cases"])
    dataset = Dataset(project_id=project_id, name=STARTER_SET_NAME, description=doc["description"])
    db.add(dataset)
    db.flush()
    for case in doc["cases"]:
        db.add(DatasetItem(
            dataset_id=dataset.id,
            project_id=project_id,
            input=case["input"],
            expected_output=case.get("expected_output"),
            context=case.get("context") or [],
            conversation=case.get("conversation"),
            metadata_={"item_key": case["item_key"], **case["metadata"],
                       STARTER_MARK: {"name": STARTER_SET_NAME, "version": doc["version"]}},
        ))
    db.flush()
    try:
        commit = commit_changes(
            session=db, project_id=project_id, dataset_id=dataset.id, branch_name="main",
            message=(f"Conjunto inicial de calibração do juiz v{doc['version']}"
                     + (" (rascunho, rótulos do Claude)" if draft else " (rótulos revisados)")
                     + (f"; a revisar: {', '.join(unreviewed)}" if (unreviewed := _unreviewed(doc)) else "")),
            snapshot_from_working_tree=True, author=principal.actor_id,
            max_items=request.app.state.settings.max_dataset_commit_items,
        )
    except CommitItemLimitError as exc:
        raise _bad(str(exc)) from exc
    return {"dataset_id": dataset.id, "commit_id": commit.id, "case_count": commit.item_count,
            "draft": draft, "starter": True, "created": True}
