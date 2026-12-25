"""Rules API (spec section 4, Anotação, regras e avaliação online)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from matrix_server.api.annotations import _page
from matrix_server.auth import Role, project_of
from matrix_server.rules import RuleError, validate_rule
from matrix_server.storage.db import as_utc, get_db
from matrix_server.storage.models import Rule, RuleWebhookDelivery

DbSession = Annotated[Session, Depends(get_db)]
ProjectId = Annotated[str, Depends(project_of(Role.VIEWER))]  # reads
AdminProjectId = Annotated[str, Depends(project_of(Role.ADMIN))]  # configuration (sessions only)

router = APIRouter(prefix="/api/v1", tags=["rules"])


def rule_out(rule: Rule) -> dict[str, Any]:
    return {
        "id": rule.id,
        "name": rule.name,
        "enabled": rule.enabled,
        "condition": rule.condition,
        "actions": rule.actions,
        "dataset_id": rule.dataset_id,
        "webhook": rule.webhook,  # names of environment variables, never secrets
        "created_at": as_utc(rule.created_at),
    }


@router.post("/rules", status_code=201)
def create_rule(
    db: DbSession, project_id: AdminProjectId, payload: Annotated[dict[str, Any], Body()]
) -> dict[str, Any]:
    try:
        data = validate_rule(db, project_id, payload)
    except RuleError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    rule = Rule(project_id=project_id, **data)
    db.add(rule)
    db.flush()
    return rule_out(rule)


@router.get("/rules")
def list_rules(db: DbSession, project_id: ProjectId) -> dict[str, Any]:
    rows = db.scalars(select(Rule).where(Rule.project_id == project_id).order_by(Rule.created_at, Rule.id))
    return {"items": [rule_out(r) for r in rows]}


@router.delete("/rules/{rule_id}", status_code=204)
def delete_rule(rule_id: str, db: DbSession, project_id: AdminProjectId) -> Response:
    rule = db.scalars(select(Rule).where(Rule.id == rule_id, Rule.project_id == project_id)).first()
    if rule is None:
        raise HTTPException(status_code=404, detail="rule not found")
    db.delete(rule)
    return Response(status_code=204)


def delivery_out(row: RuleWebhookDelivery) -> dict[str, Any]:
    return {
        "id": row.id,
        "rule_id": row.rule_id,
        "trace_id": row.trace_id,  # None on a drift rule, which has `drift_report_id` instead
        "drift_report_id": row.drift_report_id,
        "reason": row.reason,
        "status": row.status,
        "attempts": row.attempts,
        "attempt_log": row.attempt_log or [],
        "last_status_code": row.last_status_code,
        "last_error": row.last_error,
        "created_at": as_utc(row.created_at),
        "last_attempt_at": as_utc(row.last_attempt_at),
        "delivered_at": as_utc(row.delivered_at),
    }


@router.get("/rules/{rule_id}/deliveries")
def list_rule_deliveries(
    rule_id: str,
    db: DbSession,
    project_id: ProjectId,
    status: Literal["queued", "delivered", "failed", "skipped"] | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    """Webhook deliveries of the rule, newest first, each with every attempt (U1, ciclo 10)."""
    if db.scalars(select(Rule.id).where(Rule.id == rule_id, Rule.project_id == project_id)).first() is None:
        raise HTTPException(status_code=404, detail="rule not found")
    conditions = [RuleWebhookDelivery.rule_id == rule_id, RuleWebhookDelivery.project_id == project_id]
    if status is not None:
        conditions.append(RuleWebhookDelivery.status == status)
    rows, next_cursor = _page(db, RuleWebhookDelivery, conditions, limit, cursor)
    return {"items": [delivery_out(r) for r in rows], "next_cursor": next_cursor}
