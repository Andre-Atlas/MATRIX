"""Worker handler for `online_eval.score` jobs: judge one sampled span and record a Score.

Judge selection: the online eval's `model` ({provider, name}) when set, else the environment
(`MATRIX_JUDGE_PROVIDER`, `MATRIX_JUDGE_MODEL`). With no provider the default is the local Ollama
judge when a local model endpoint is configured, else `fake` (ADR-018). Provider `fake` uses the
offline heuristic judge. API keys are read from environment variables by the providers and never stored.
A span the judge cannot score (unusable output, time budget, judge failing to the last attempt) gets
an `OnlineEvalNotEvaluated` record, never a `Score`. Every score says who judged it (`judge_kind`,
`judge_model`, `simulated`). The OpenAI-compatible endpoint is `MATRIX_OPENAI_BASE_URL` (shared with experiments), overridden for
judges by `MATRIX_JUDGE_BASE_URL` when set (env only, never request input).
"""

from __future__ import annotations

import json
import logging
import os
import threading
from typing import Any

from sqlalchemy import delete, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from matrix_server.domain.conversation import conversation_of_span, tool_calls_of_span
from matrix_server.domain.spans import Span, SpanKind
from matrix_server.evals import (
    EvalCase,
    EvalDeps,
    OpenAIEmbedder,
    build_metric,
    evaluate_case,
    get_provider,
)
from matrix_server.evals.budget import JudgeCancelled, judge_budget
from matrix_server.evals.judge_audit import record_judge_calls
from matrix_server.evals.runner import (
    is_judged,
    judge_cell_timeout,
    judge_provenance,
    resolve_judge_deps,
)
from matrix_server.online_evals import JOB_KIND, check_not_evaluated_rate
from matrix_server.storage import online_eval_stats
from matrix_server.storage.models import Job, OnlineEval, OnlineEvalNotEvaluated, Score
from matrix_server.storage.text import storable_text
from matrix_server.workers.context import JobLost, lost_event
from matrix_server.workers.runner import on_final_failure, register

logger = logging.getLogger(__name__)

MAX_COMMENT_CHARS = 1000
MAX_CONTEXTS = 100
# Scores from the offline heuristic judge keep `source="llm"` (the score contract accepts only
# human|llm|rule|sdk) but are marked with this label and a comment prefix.
HEURISTIC_LABEL = "heuristic"
HEURISTIC_COMMENT_PREFIX = "[heuristic judge] "

_span_store: Any = None
_span_store_lock = threading.Lock()


def set_span_store(store: Any) -> None:
    """Override the span store (tests, or a process that already built one)."""
    global _span_store
    with _span_store_lock:
        _span_store = store


def get_span_store() -> Any:
    global _span_store
    with _span_store_lock:
        if _span_store is None:
            from matrix_server.config import get_settings
            from matrix_server.storage.spans import build_span_store

            _span_store = build_span_store(get_settings())
        return _span_store


# --------------------------------------------------------------------------- case building


def case_input(span: Span) -> dict[str, Any]:
    if span.input is not None:
        try:
            parsed = json.loads(span.input)
        except ValueError:
            parsed = None
        if isinstance(parsed, dict):
            return parsed
        return {"question": span.input}
    for msg in reversed(span.input_messages):
        if msg.role == "user" and msg.content:
            return {"question": msg.content}
    return {}


def case_output(span: Span) -> str:
    if span.output is not None:
        return span.output
    for msg in reversed(span.output_messages):
        if msg.content:
            return msg.content
    return ""


def build_case(span: Span, trace_spans: list[Span], trace_cost_usd: float | None = None) -> EvalCase:
    contexts: list[str] = []
    for s in sorted(trace_spans, key=lambda s: (s.start_time, s.span_id)):
        if s.kind in (SpanKind.RETRIEVER, SpanKind.RERANKER):
            contexts.extend(d.content for d in s.documents if d.content)
    # A root span stands for the whole request: its cost is the trace total.
    cost = trace_cost_usd if span.parent_span_id is None and trace_cost_usd is not None else span.cost_usd
    return EvalCase(
        input=case_input(span),
        output=case_output(span),
        contexts=contexts[:MAX_CONTEXTS],
        latency_ms=span.duration_ms,
        cost_usd=cost,
        # N2: None when the trace has no messages (or no tool span); the metric then says it is not applicable.
        conversation=conversation_of_span(span, trace_spans),
        actual_tool_calls=tool_calls_of_span(span, trace_spans),
    )


# --------------------------------------------------------------------------- judge


def build_deps(model: dict[str, Any] | None) -> EvalDeps:
    """Judge for one online eval: its `model` ({provider, name}) when set, else the environment.

    Same resolution as offline experiments (`evals.runner.resolve_judge_deps`), so the two call sites
    cannot drift: no provider configured means the local Ollama judge when a local model endpoint is
    configured, else the offline heuristic (ADR-018).
    """
    if model:
        provider_name, model_name = str(model.get("provider", "")), str(model.get("name", ""))
    else:
        provider_name = os.environ.get("MATRIX_JUDGE_PROVIDER", "")
        model_name = os.environ.get("MATRIX_JUDGE_MODEL", "")
    return resolve_judge_deps(
        provider_name, model_name, provider_factory=get_provider, openai_embedder=OpenAIEmbedder
    )


# --------------------------------------------------------------------------- handler


def dedup_key(online_eval_id: str, trace_id: str, span_id: str) -> str:
    return f"online:{online_eval_id}:{trace_id}:{span_id}"


def _existing_score(
    session: Session, project_id: str, online_eval_id: str, trace_id: str, span_id: str, name: str
) -> bool:
    return (
        session.scalars(
            select(Score.id).where(
                Score.project_id == project_id,
                or_(
                    Score.dedup_key == dedup_key(online_eval_id, trace_id, span_id),
                    (Score.trace_id == trace_id) & (Score.span_id == span_id) & (Score.name == name),
                ),
            )
        ).first()
        is not None
    )


def _record_of(project_id: str, online_eval_id: str, trace_id: str, span_id: str) -> tuple:
    return (
        OnlineEvalNotEvaluated.project_id == project_id,
        OnlineEvalNotEvaluated.online_eval_id == online_eval_id,
        OnlineEvalNotEvaluated.trace_id == trace_id,
        OnlineEvalNotEvaluated.span_id == span_id,
    )


def _not_evaluated_recorded(session: Session, project_id: str, key: tuple[str, str, str]) -> bool:
    return session.scalars(select(OnlineEvalNotEvaluated.id).where(*_record_of(project_id, *key))).first() is not None


def _record_not_evaluated(
    session: Session,
    project_id: str,
    key: tuple[str, str, str],
    reason: str,
    provenance: dict[str, Any],
) -> None:
    """Upsert the "not evaluated" record of one span (flushed, committed by the caller)."""
    online_eval_id, trace_id, span_id = key
    record = session.scalars(
        select(OnlineEvalNotEvaluated).where(*_record_of(project_id, *key))
    ).first()
    created = record is None
    if record is None:
        record = OnlineEvalNotEvaluated(
            project_id=project_id, online_eval_id=online_eval_id, trace_id=trace_id, span_id=span_id
        )
        session.add(record)
    record.reason = (storable_text(reason) or "")[:MAX_COMMENT_CHARS]
    for field, value in provenance.items():
        setattr(record, field, value)
    try:
        session.flush()
    except IntegrityError:  # a concurrent duplicate job recorded it first
        session.rollback()
        return
    if created and not _bump(session, project_id, online_eval_id, not_evaluated=1):  # D1: same transaction
        return
    check_not_evaluated_rate(session, project_id, online_eval_id)  # J3


def _bump(session: Session, project_id: str, online_eval_id: str, **deltas: int) -> bool:
    """`online_eval_stats.bump`; False (and the transaction rolled back) when the eval was deleted meanwhile:
    the counter's FK fails, and nothing of the job is worth keeping for a deleted eval."""
    try:
        online_eval_stats.bump(session, project_id, online_eval_id, **deltas)
    except IntegrityError:
        session.rollback()
        logger.info("online eval %s deleted while its job ran: nothing recorded", online_eval_id)
        return False
    return True


def _run_score_hooks(session: Session, project_id: str, score: Score) -> None:
    """Score hooks run in the job's transaction (committed with the job), one savepoint each."""
    from matrix_server.api.query import run_score_hooks

    run_score_hooks(session, project_id, score)


@register(JOB_KIND)
def handle_online_eval_score(session: Session, job: Job) -> None:
    payload = job.payload or {}
    online_eval_id, trace_id, span_id = (
        payload.get("online_eval_id"),
        payload.get("trace_id"),
        payload.get("span_id"),
    )
    if not (isinstance(online_eval_id, str) and isinstance(trace_id, str) and isinstance(span_id, str)):
        logger.warning("job %s: malformed online eval payload, skipped", job.id)
        return
    project_id = job.project_id
    ev = session.scalars(
        select(OnlineEval).where(OnlineEval.id == online_eval_id, OnlineEval.project_id == project_id)
    ).first()
    if ev is None or not ev.enabled:
        return
    if _existing_score(session, project_id, online_eval_id, trace_id, span_id, ev.name):
        return
    if _not_evaluated_recorded(session, project_id, (online_eval_id, trace_id, span_id)):
        # Judged before and not evaluated (J3): a reingested trace does not make the judge try again.
        return

    found = get_span_store().get_trace(project_id, trace_id)
    span = None
    if found is not None:
        summary, spans = found
        span = next((s for s in spans if s.span_id == span_id), None)
    if span is None:
        # Spans are written before the ingest hook runs; a miss is a lagging store: retry later.
        raise LookupError("span not found in the span store")

    metric = build_metric({"type": ev.metric, "params": ev.params or {}})
    case = build_case(span, spans, summary.total_cost_usd)
    deps = build_deps(ev.model)
    lost = lost_event()
    try:
        with judge_budget(judge_cell_timeout(), cancel=lost):
            result = evaluate_case([metric], case, deps)[metric.name]
    except JudgeCancelled:
        raise JobLost from None
    if lost is not None and lost.is_set():
        raise JobLost
    judged = is_judged(metric)
    provenance = judge_provenance(deps if judged else None, metric.type)
    target = f"online_eval:{online_eval_id}:{trace_id}:{span_id}"

    def audit_calls() -> None:
        record_judge_calls(session, project_id, deps, job_kind=JOB_KIND, target=target)

    if result.details.get("error"):
        session.rollback()  # release the read before the side session writes (SQLite locking)
        with Session(bind=session.get_bind()) as side, side.begin():
            record_judge_calls(side, project_id, deps, job_kind=JOB_KIND, target=target)
        raise RuntimeError(f"metric evaluation failed: {result.reason[:200]}")
    if result.value is None:
        if result.details.get("not_evaluated"):
            logger.warning("job %s: online eval %s not evaluated: %s", job.id, online_eval_id, result.reason[:200])
            _record_not_evaluated(
                session, project_id, (online_eval_id, trace_id, span_id), result.reason, provenance
            )
        audit_calls()
        return  # not applicable (e.g. no contexts): nothing to record

    heuristic = provenance["simulated"]
    comment = storable_text(result.reason) or ""
    if heuristic:
        comment = HEURISTIC_COMMENT_PREFIX + comment
    score = Score(
        project_id=project_id,
        trace_id=trace_id,
        span_id=span_id,
        name=ev.name,
        value=float(result.value),
        label=HEURISTIC_LABEL if heuristic else None,
        comment=comment[:MAX_COMMENT_CHARS] or None,
        source="llm",
        dedup_key=dedup_key(online_eval_id, trace_id, span_id),
        **provenance,
    )
    session.add(score)
    try:
        # No savepoint: on SQLite (pysqlite) a SAVEPOINT opened before any write would commit on
        # release. The score is this handler's first write, so a full rollback loses nothing.
        session.flush()
    except IntegrityError:
        # A duplicate job (or a concurrent worker) already recorded this span: nothing more to do.
        session.rollback()
        logger.info("job %s: span already scored by online eval %s", job.id, online_eval_id)
        audit_calls()
        return
    replaced = session.execute(
        delete(OnlineEvalNotEvaluated).where(*_record_of(project_id, online_eval_id, trace_id, span_id))
    ).rowcount
    audit_calls()
    _run_score_hooks(session, project_id, score)
    # D1: last write of the job, so the counter's row lock is held only until the commit.
    _bump(
        session,
        project_id,
        online_eval_id,
        scored=1,
        scored_simulated=1 if score.simulated else 0,
        not_evaluated=-int(replaced or 0),
    )


@on_final_failure(JOB_KIND)
def record_failed_online_eval(session_factory: sessionmaker[Session], job: Job) -> None:
    """The judge failed on every attempt (down, erroring, lease expired): count the span as not
    evaluated, with a fixed reason (never the traceback stored on the job)."""
    payload = job.payload or {}
    key = (payload.get("online_eval_id"), payload.get("trace_id"), payload.get("span_id"))
    if not all(isinstance(part, str) for part in key):
        return
    with session_factory() as session:
        ev = session.scalars(
            select(OnlineEval).where(OnlineEval.id == key[0], OnlineEval.project_id == job.project_id)
        ).first()
        if ev is None or _existing_score(session, job.project_id, *key, ev.name):
            return
        provenance = judge_provenance(None)
        try:
            if is_judged(build_metric({"type": ev.metric, "params": ev.params or {}})):
                provenance = judge_provenance(build_deps(ev.model), ev.metric)
        except ValueError:  # a misconfigured judge is one reason the job failed
            pass
        _record_not_evaluated(
            session, job.project_id, key, "not evaluated: the job failed on every attempt", provenance
        )
        session.commit()
