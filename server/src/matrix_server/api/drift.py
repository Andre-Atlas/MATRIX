"""Drift report and monitor API (contract G4 §3, D1 and D2 of the ciclo 11).

`POST /drift/reports` checks the two sources, pins them and queues `drift.report`; the worker compares them. The list
carries the summary of each report, `GET /drift/reports/{id}` the whole result.

A monitor (`/drift/monitors`) runs a report by itself; only an admin changes one. `drift.monitors` has the schedule and
the state."""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session, defer

from matrix_server.api.datasets import iso_utc
from matrix_server.auth import Principal, Role, project_of, require
from matrix_server.drift import monitors
from matrix_server.drift.config import MAX_EVERY_MINUTES, MIN_EVERY_MINUTES, DriftConfig, Label, MonitorConfig
from matrix_server.drift.sources import SourceError, pin
from matrix_server.storage import jobs
from matrix_server.storage.db import get_db, utcnow
from matrix_server.storage.locks import DRIFT_MONITORS_LOCK_NS, LockTimeout, xact_lock
from matrix_server.storage.models import DriftMonitor, DriftMonitorEvent, DriftReport, Job
from matrix_server.workers.drift_handlers import DRIFT_JOB

DbSession = Annotated[Session, Depends(get_db)]
ProjectId = Annotated[str, Depends(project_of(Role.VIEWER))]  # reads
MemberAuth = Annotated[Principal, Depends(require(Role.MEMBER))]  # writes
AdminAuth = Annotated[Principal, Depends(require(Role.ADMIN))]  # configuration (sessions only)
EVENTS_SHOWN = 50

router = APIRouter(prefix="/api/v1/drift", tags=["drift"])


class DriftReportCreate(DriftConfig):
    name: Label | None = None


class MonitorCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Label | None = None
    config: MonitorConfig
    every_minutes: int = Field(ge=MIN_EVERY_MINUTES, le=MAX_EVERY_MINUTES)
    enabled: bool = True


class MonitorUpdate(BaseModel):
    """What is left out stays as it is. `config` is replaced whole."""

    model_config = ConfigDict(extra="forbid")

    name: Label | None = None
    config: MonitorConfig | None = None
    every_minutes: int | None = Field(default=None, ge=MIN_EVERY_MINUTES, le=MAX_EVERY_MINUTES)
    enabled: bool | None = None

    @model_validator(mode="after")
    def _something(self) -> MonitorUpdate:
        if not self.model_fields_set or any(getattr(self, f) is None for f in self.model_fields_set):
            raise ValueError("send at least one of name, config, every_minutes and enabled, none of them null")
        return self


def _parse[M: BaseModel](model: type[M], payload: dict[str, Any]) -> M:
    """A 422 never echoes the input. No field takes NaN or infinity, so there is nothing else to check."""
    try:
        return model.model_validate(payload)
    except ValidationError as exc:
        raise HTTPException(
            status_code=422, detail=exc.errors(include_input=False, include_context=False, include_url=False)
        ) from exc


def _label(source: dict[str, Any]) -> str:
    if source["type"] == "traces":
        return source["ref"] or "traces"
    return source["name"] if source["type"] == "golden_dataset" else source["ref"]


def _default_name(config: dict[str, Any]) -> str:
    return f"{_label(config['reference'])} → {_label(config['current'])}"[:200]


def pin_config(db: Session, project_id: str, body: DriftConfig) -> dict[str, Any]:
    """The config as stored, with both sources pinned. HTTP 404 or 422 when a source cannot be used."""
    try:
        config = pin(db, project_id, body, utcnow())
    except SourceError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from None
    config.pop("name", None)
    return config


def _out(report: DriftReport, *, with_result: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": report.id,
        "monitor_id": report.monitor_id,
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
    body = _parse(DriftReportCreate, payload)
    config = pin_config(db, principal.project_id, body)
    report = DriftReport(
        project_id=principal.project_id,
        name=body.name or _default_name(config),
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
    monitor_id: Annotated[str | None, Query(max_length=32, pattern=r"^[^\x00]+$")] = None,
) -> dict[str, Any]:
    """Newest first, without the result of each report: the ones people asked for, or the runs of `monitor_id`."""
    wanted = (DriftReport.project_id == project_id,
              DriftReport.monitor_id == monitor_id if monitor_id is not None else DriftReport.monitor_id.is_(None))
    total = db.scalar(select(func.count()).select_from(DriftReport).where(*wanted)) or 0
    rows = db.scalars(
        select(DriftReport)
        .where(*wanted)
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


# --- monitors -------------------------------------------------------------------------------------


def _monitor_out(monitor: DriftMonitor, job: Any, last: Any) -> dict[str, Any]:
    status = job.status if job is not None else None
    return {
        "id": monitor.id,
        "name": monitor.name,
        "config": monitor.config,
        "every_minutes": monitor.every_minutes,
        "enabled": monitor.enabled,
        "state": monitor.state,
        "state_since": iso_utc(monitor.state_since),
        "running": status == "running",
        "next_run_at": iso_utc(job.run_after) if monitor.enabled and status == "queued" else None,
        "last_report": None if last is None else {
            "id": last.id, "status": last.status, "error": last.error, "summary": last.summary,
            "created_at": iso_utc(last.created_at), "finished_at": iso_utc(last.finished_at),
        },
        "created_by": monitor.created_by,
        "created_at": iso_utc(monitor.created_at),
        "updated_at": iso_utc(monitor.updated_at),
    }


def _monitors(db: Session, project_id: str, monitor_id: str | None = None) -> list[dict[str, Any]]:
    """Monitors with their next run and the report of the last one that ended. Newest first."""
    query = (
        select(DriftMonitor, Job.status, Job.run_after)
        .outerjoin(Job, Job.id == DriftMonitor.job_id)
        .where(DriftMonitor.project_id == project_id)
        .order_by(DriftMonitor.created_at.desc(), DriftMonitor.id)
    )
    if monitor_id is not None:
        query = query.where(DriftMonitor.id == monitor_id)
    rows = db.execute(query).all()
    ids = [r.DriftMonitor.last_report_id for r in rows if r.DriftMonitor.last_report_id is not None]
    reports = {
        r.id: r for r in db.execute(
            select(DriftReport.id, DriftReport.status, DriftReport.error, DriftReport.summary, DriftReport.created_at,
                   DriftReport.finished_at).where(DriftReport.id.in_(ids), DriftReport.project_id == project_id)
        )
    } if ids else {}
    return [
        _monitor_out(r.DriftMonitor, None if r.status is None else r, reports.get(r.DriftMonitor.last_report_id))
        for r in rows
    ]


def _one_monitor(db: Session, project_id: str, monitor_id: str) -> dict[str, Any]:
    found = _monitors(db, project_id, monitor_id) if "\x00" not in monitor_id else []
    if not found:
        raise HTTPException(status_code=404, detail="drift monitor not found")
    return found[0]


def _locked_monitor(db: Session, project_id: str, monitor_id: str) -> DriftMonitor:
    """The monitor, held until the request ends. HTTP 503 when a run is storing its result for too long (SQLite)."""
    _one_monitor(db, project_id, monitor_id)
    try:
        monitors.lock(db, monitor_id)
    except LockTimeout as exc:
        raise HTTPException(status_code=503, detail=str(exc), headers={"Retry-After": "1"}) from exc
    monitor = db.get(DriftMonitor, monitor_id, populate_existing=True)
    if monitor is None:
        raise HTTPException(status_code=404, detail="drift monitor not found")
    return monitor


@router.post("/monitors", status_code=201)
def create_monitor(
    db: DbSession, principal: AdminAuth, payload: Annotated[dict[str, Any], Body()]
) -> dict[str, Any]:
    body = _parse(MonitorCreate, payload)
    project_id = principal.project_id
    pinned = pin_config(db, project_id, body.config)  # the sources must exist now; each run pins them again
    try:
        xact_lock(db, DRIFT_MONITORS_LOCK_NS, project_id)
    except LockTimeout as exc:
        raise HTTPException(status_code=503, detail=str(exc), headers={"Retry-After": "1"}) from exc
    total = db.scalar(select(func.count()).select_from(DriftMonitor).where(DriftMonitor.project_id == project_id)) or 0
    if total >= monitors.MAX_MONITORS_PER_PROJECT:
        raise HTTPException(status_code=409, detail=f"the project has {total} drift monitors "
                                                    f"(limit {monitors.MAX_MONITORS_PER_PROJECT}): delete one first")
    monitor = DriftMonitor(
        project_id=project_id, name=body.name or _default_name(pinned), config=body.config.stored(),
        every_minutes=body.every_minutes, enabled=body.enabled, created_by=principal.actor_id,
    )
    db.add(monitor)
    db.flush()
    if monitor.enabled:
        monitors.reschedule(db, monitor)
    db.flush()
    return _one_monitor(db, project_id, monitor.id)


@router.get("/monitors")
def list_monitors(db: DbSession, project_id: ProjectId) -> dict[str, Any]:
    return {"items": _monitors(db, project_id)}


@router.get("/monitors/{monitor_id}")
def get_monitor(monitor_id: str, db: DbSession, project_id: ProjectId) -> dict[str, Any]:
    out = _one_monitor(db, project_id, monitor_id)
    events = db.scalars(
        select(DriftMonitorEvent)
        .where(DriftMonitorEvent.monitor_id == monitor_id, DriftMonitorEvent.project_id == project_id)
        .order_by(DriftMonitorEvent.created_at.desc(), DriftMonitorEvent.id).limit(EVENTS_SHOWN)
    )
    return out | {"events": [
        {"id": e.id, "kind": e.kind, "rule_id": e.rule_id, "report_id": e.report_id, "share": e.share,
         "created_at": iso_utc(e.created_at)} for e in events
    ]}


@router.patch("/monitors/{monitor_id}")
def update_monitor(
    monitor_id: str, db: DbSession, principal: AdminAuth, payload: Annotated[dict[str, Any], Body()]
) -> dict[str, Any]:
    """A new config or turning the monitor on runs it now; a new interval counts from the last run."""
    body = _parse(MonitorUpdate, payload)
    if body.config is not None:
        pin_config(db, principal.project_id, body.config)
    monitor = _locked_monitor(db, principal.project_id, monitor_id)
    config = body.config.stored() if body.config is not None else monitor.config
    run_now = config != monitor.config or (body.enabled is True and not monitor.enabled)
    new_interval = body.every_minutes is not None and body.every_minutes != monitor.every_minutes
    monitor.name = body.name or monitor.name
    monitor.config = config
    monitor.every_minutes = body.every_minutes or monitor.every_minutes
    was_enabled, monitor.enabled = monitor.enabled, monitor.enabled if body.enabled is None else body.enabled
    # The job row is taken before the monitor's: nothing is flushed until then.
    with db.no_autoflush:
        if not monitor.enabled:
            if was_enabled:
                monitors.cancel(db, monitor)
        elif run_now or new_interval:
            monitors.reschedule(db, monitor, timedelta(0) if run_now else monitors.until_next(db, monitor))
    monitor.updated_at = utcnow()
    db.flush()
    return _one_monitor(db, principal.project_id, monitor_id)


@router.delete("/monitors/{monitor_id}", status_code=204)
def delete_monitor(monitor_id: str, db: DbSession, principal: AdminAuth) -> Response:
    """Its reports go with it; its alerts stay, and the rules on it are turned off."""
    monitor = _locked_monitor(db, principal.project_id, monitor_id)
    monitors.cancel(db, monitor)
    db.execute(select(DriftMonitor.id).where(DriftMonitor.id == monitor_id).with_for_update())
    monitors.disable_rules_of(db, monitor)
    db.delete(monitor)
    db.flush()
    return Response(status_code=204)
