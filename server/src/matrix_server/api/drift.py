"""Drift report API (contract G4 §3, D1 of the ciclo 11).

`POST /drift/reports` checks the two sources, pins them and queues `drift.report`; the worker compares them. The list
carries the summary of each report, `GET /drift/reports/{id}` the whole result."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from pydantic import Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session, defer

from matrix_server.api.datasets import iso_utc
from matrix_server.auth import Principal, Role, project_of, require
from matrix_server.drift.config import DriftConfig
from matrix_server.drift.sources import SourceError, resolve
from matrix_server.storage import jobs
from matrix_server.storage.db import get_db, utcnow
from matrix_server.storage.models import DriftReport
from matrix_server.workers.drift_handlers import DRIFT_JOB

DbSession = Annotated[Session, Depends(get_db)]
ProjectId = Annotated[str, Depends(project_of(Role.VIEWER))]  # reads
MemberAuth = Annotated[Principal, Depends(require(Role.MEMBER))]  # writes

router = APIRouter(prefix="/api/v1/drift", tags=["drift"])


class DriftReportCreate(DriftConfig):
    name: str | None = Field(default=None, min_length=1, max_length=200)


def _parse(payload: dict[str, Any]) -> DriftReportCreate:
    """A 422 never echoes the input. No field takes NaN or infinity, so there is nothing else to check."""
    try:
        return DriftReportCreate.model_validate(payload)
    except ValidationError as exc:
        raise HTTPException(
            status_code=422, detail=exc.errors(include_input=False, include_context=False, include_url=False)
        ) from exc


def _label(source: dict[str, Any]) -> str:
    if source["type"] == "traces":
        return source["ref"] or "traces"
    return source["name"] if source["type"] == "golden_dataset" else source["ref"]


def pin_config(db: Session, project_id: str, body: DriftConfig) -> dict[str, Any]:
    """The config as stored, with both sources pinned. HTTP 404 or 422 when a source cannot be used."""
    now = utcnow()
    config = body.stored()
    config.pop("name", None)
    for side in ("reference", "current"):
        try:
            config[side] = resolve(db, project_id, getattr(body, side), now)
        except SourceError as exc:
            raise HTTPException(status_code=exc.status, detail=f"{side}: {exc}") from None
    return config


def _out(report: DriftReport, *, with_result: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": report.id,
        "name": report.name,
        "status": report.status,
        "error": report.error,
        "config": report.config,
        "summary": report.summary,
        "created_by": report.created_by,
        "created_at": iso_utc(report.created_at),
        "started_at": iso_utc(report.started_at),
        "finished_at": iso_utc(report.finished_at),
    }
    if with_result:
        result = report.result or {}
        out |= {key: result.get(key) for key in ("columns", "text", "quality", "warnings")}
    return out


@router.post("/reports", status_code=202)
def create_report(
    request: Request, db: DbSession, principal: MemberAuth, payload: Annotated[dict[str, Any], Body()]
) -> dict[str, Any]:
    body = _parse(payload)
    config = pin_config(db, principal.project_id, body)
    report = DriftReport(
        project_id=principal.project_id,
        name=body.name or f"{_label(config['reference'])} → {_label(config['current'])}"[:200],
        config=config,
        status="queued",
        created_by=principal.actor_id,
    )
    db.add(report)
    db.flush()
    jobs.enqueue(db, principal.project_id, DRIFT_JOB, {"report_id": report.id},
                 quota=request.app.state.settings.max_open_jobs_per_project)
    return {"id": report.id, "status": report.status}


@router.get("/reports")
def list_reports(
    db: DbSession,
    project_id: ProjectId,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> dict[str, Any]:
    """Newest first, without the result of each report."""
    total = db.scalar(select(func.count(DriftReport.id)).where(DriftReport.project_id == project_id)) or 0
    rows = db.scalars(
        select(DriftReport)
        .where(DriftReport.project_id == project_id)
        .options(defer(DriftReport.result, raiseload=True))
        .order_by(DriftReport.created_at.desc(), DriftReport.id)
        .limit(limit)
        .offset(offset)
    ).all()
    return {"items": [_out(r) for r in rows], "total": total, "limit": limit, "offset": offset}


@router.get("/reports/{report_id}")
def get_report(report_id: str, db: DbSession, project_id: ProjectId) -> dict[str, Any]:
    report = db.scalars(
        select(DriftReport).where(DriftReport.id == report_id, DriftReport.project_id == project_id)
    ).first() if "\x00" not in report_id else None
    if report is None:
        raise HTTPException(status_code=404, detail="drift report not found")
    return _out(report, with_result=True)
