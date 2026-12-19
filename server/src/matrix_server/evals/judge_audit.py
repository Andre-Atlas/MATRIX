"""Audit rows for LLM judge calls (J3, backlog E1 LOW 5).

The judge calls a model from inside a job (online eval, experiment, calibration), with no request and
no user behind it. Each unit of judge work writes one `audit_log` row (action `judge.calls`) with how
many model calls it made and how many failed, the provider and the model. One row per unit, not per
HTTP call: an experiment can make thousands of calls, and the per-call record (host, path, outcome)
already goes to the egress log (`egress.request local`, ADR-016). Nothing from the prompts or the
judge's answers goes into the row. The heuristic judge calls nothing and writes nothing.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

from matrix_server import audit
from matrix_server.evals.judge import LLMJudge

AUDIT_ACTION = "judge.calls"

log = logging.getLogger(__name__)


def judge_calls(deps: Any) -> tuple[int, int]:
    """(calls, failed_calls) made so far by the deps' LLM judge; (0, 0) without one."""
    judge = getattr(deps, "judge", None)
    if not isinstance(judge, LLMJudge):
        return 0, 0
    return judge.calls, judge.failed_calls


def audit_detail(deps: Any, *, job_kind: str) -> dict[str, Any] | None:
    """The audit row's detail, or None when no model was called."""
    judge = getattr(deps, "judge", None)
    calls, failed = judge_calls(deps)
    if not isinstance(judge, LLMJudge) or calls == 0:
        return None
    provider = getattr(judge.provider, "provider_name", None) or type(judge.provider).__name__
    return {"job_kind": job_kind, "provider": provider, "model": judge.model, "calls": calls,
            "failed_calls": failed}


def record_judge_calls(session: Session, project_id: str, deps: Any, *, job_kind: str, target: str) -> bool:
    """Add the `judge.calls` row to `session` (the caller commits). True when a row was added."""
    detail = audit_detail(deps, job_kind=job_kind)
    if detail is None:
        return False
    audit.record(session, action=AUDIT_ACTION, project_id=project_id, actor_kind="system", target=target,
                 detail=detail)
    return True


def record_judge_calls_aside(session: Session, project_id: str, deps: Any, *, job_kind: str,
                             target: str) -> bool:
    """Commit the `judge.calls` row in a side session on `session`'s engine, for a unit of judge work that
    failed after calling the model (its own transaction is rolled back, so the row would go with it).

    Call it after `session.rollback()` (SQLite locking). Never raises: the job's own error is the one to
    report, and a missing audit row is logged instead."""
    if audit_detail(deps, job_kind=job_kind) is None:
        return False
    try:
        with Session(bind=session.get_bind()) as side, side.begin():
            return record_judge_calls(side, project_id, deps, job_kind=job_kind, target=target)
    except Exception as exc:  # noqa: BLE001 - must not hide the job's failure
        log.error("judge audit row for %s not recorded: %s", target, type(exc).__name__)
        return False
