"""Online evaluation: deterministic sampling of ingested spans and enqueueing of judge jobs.

`make_ingest_hook(session_factory)` returns a callable for `api.ingest.on_spans_ingested`. For each
enabled online eval of the project and each matching span it decides with `should_sample` (a hash of
`(online_eval_id, trace_id)`, so the same trace is always in or out on every replica and retry) and
enqueues an `online_eval.score` job; `workers.online_handlers` scores it.

Those jobs stay out of the per-project job quota (`jobs.QUOTA_KINDS`, review H1) and have a cap of
their own (`max_open_online_eval_jobs_per_project`, Ciclo 5 S1): when the project already has that many
open scoring jobs, ingestion goes on and the extra samples are skipped, with a warning that gives only
the count.

A span the judge already tried and could not score (`OnlineEvalNotEvaluated`) is not sampled again when
its trace is reingested (J3). Each new "not evaluated" record checks the eval's rate over a window and
raises one alert per window when it passes the limit (`check_not_evaluated_rate`, J3).
"""

from __future__ import annotations

import hashlib
import logging
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from matrix_server.domain.spans import Span
from matrix_server.storage.db import utcnow
from matrix_server.storage.jobs import enqueue, open_job_count
from matrix_server.storage.models import Alert, OnlineEval, OnlineEvalNotEvaluated, Score
from matrix_server.storage.online_eval_stats import ONLINE_PREFIX

logger = logging.getLogger(__name__)

JOB_KIND = "online_eval.score"
_JOB_KINDS = frozenset({JOB_KIND})
DEFAULT_MAX_OPEN_JOBS = 2000  # same default as `Settings.max_open_online_eval_jobs_per_project`
CACHE_TTL_SECONDS = 10.0
_SCALE = float(2**64)


def should_sample(trace_id: str, online_eval_id: str, rate: float) -> bool:
    """Deterministic: the first 8 bytes of sha256("<eval id>:<trace id>") as a fraction of 2**64."""
    if rate <= 0:
        return False
    if rate >= 1:
        return True
    digest = hashlib.sha256(f"{online_eval_id}:{trace_id}".encode()).digest()
    return int.from_bytes(digest[:8], "big") / _SCALE < rate


def span_matches(span_filter: dict[str, Any] | None, span: Span) -> bool:
    """No filter: root spans only. With `kind` and/or `name`: any span matching all given fields."""
    span_filter = span_filter or {}
    kind, name = span_filter.get("kind"), span_filter.get("name")
    if kind is None and name is None:
        return span.parent_span_id is None
    if kind is not None and str(span.kind) != kind:
        return False
    return name is None or span.name == name


@dataclass(frozen=True)
class EvalRef:
    """Detached snapshot of an online eval (safe to cache across sessions/threads)."""

    id: str
    name: str
    sampling_rate: float
    filter: dict[str, Any] = field(default_factory=dict)


_cache: dict[str, tuple[float, list[EvalRef]]] = {}
_cache_lock = threading.Lock()


def invalidate_cache(project_id: str | None = None) -> None:
    """Drop the cached online-eval list (of one project, or all). Other replicas expire in TTL."""
    with _cache_lock:
        if project_id is None:
            _cache.clear()
        else:
            _cache.pop(project_id, None)


def _enabled_evals(session: Session, project_id: str) -> list[EvalRef]:
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(project_id)
        if hit is not None and hit[0] > now:
            return hit[1]
    rows = session.scalars(
        select(OnlineEval).where(OnlineEval.project_id == project_id, OnlineEval.enabled.is_(True))
    ).all()
    refs = [EvalRef(r.id, r.name, float(r.sampling_rate), dict(r.filter or {})) for r in rows]
    with _cache_lock:
        _cache[project_id] = (now + CACHE_TTL_SECONDS, refs)
    return refs


def make_ingest_hook(
    session_factory: sessionmaker[Session], max_open_jobs: int | None = None
) -> Callable[[str, list[Span]], None]:
    cap = DEFAULT_MAX_OPEN_JOBS if max_open_jobs is None else max_open_jobs

    def online_eval_ingest_hook(project_id: str, spans: list[Span]) -> None:
        try:
            _enqueue_sampled(session_factory, project_id, spans, max_open_jobs=cap)
        except Exception as exc:  # noqa: BLE001 - never break ingestion; log the type only (PII)
            logger.error("online eval ingest hook failed: %s", type(exc).__name__)

    return online_eval_ingest_hook


def _enqueue_sampled(
    session_factory: sessionmaker[Session],
    project_id: str,
    spans: list[Span],
    *,
    max_open_jobs: int = DEFAULT_MAX_OPEN_JOBS,
) -> int:
    if not spans:
        return 0
    with session_factory() as session:
        evals = _enabled_evals(session, project_id)
        if not evals:
            return 0
        wanted: list[tuple[EvalRef, Span]] = [
            (ev, span)
            for ev in evals
            for span in spans
            if span_matches(ev.filter, span) and should_sample(span.trace_id, ev.id, ev.sampling_rate)
        ]
        if not wanted:
            return 0
        trace_ids = {span.trace_id for _, span in wanted}
        names = {ev.name for ev, _ in wanted}
        existing = set(
            session.execute(
                select(Score.trace_id, Score.span_id, Score.name).where(
                    Score.project_id == project_id,
                    Score.trace_id.in_(trace_ids),
                    Score.name.in_(names),
                )
            ).all()
        )
        not_evaluated = set(
            session.execute(
                select(
                    OnlineEvalNotEvaluated.online_eval_id,
                    OnlineEvalNotEvaluated.trace_id,
                    OnlineEvalNotEvaluated.span_id,
                ).where(
                    OnlineEvalNotEvaluated.project_id == project_id,
                    OnlineEvalNotEvaluated.online_eval_id.in_({ev.id for ev, _ in wanted}),
                    OnlineEvalNotEvaluated.trace_id.in_(trace_ids),
                )
            ).all()
        )
        todo = [
            (ev, span)
            for ev, span in wanted
            if (span.trace_id, span.span_id, ev.name) not in existing
            and (ev.id, span.trace_id, span.span_id) not in not_evaluated
        ]
        if not todo:
            return 0
        # Best effort under concurrent ingestion (two batches may each see the same room); the overshoot
        # is bounded by one batch, and no lock is taken so ingestion never waits on the job table.
        room = max(0, max_open_jobs - open_job_count(session, project_id, _JOB_KINDS))
        if len(todo) > room:
            logger.warning(
                "online eval scoring cap reached: skipped %d sampled span(s) (cap %d open jobs)",
                len(todo) - room,
                max_open_jobs,
            )
            todo = todo[:room]
        count = 0
        for ev, span in todo:
            enqueue(
                session,
                project_id,
                JOB_KIND,
                {"online_eval_id": ev.id, "trace_id": span.trace_id, "span_id": span.span_id},
            )
            count += 1
        session.commit()
        return count


# --------------------------------------------------------------------------- not-evaluated alert (J3)

DEFAULT_ALERT_RATE = 0.2
DEFAULT_ALERT_MIN_SAMPLES = 10
DEFAULT_ALERT_WINDOW_S = 24 * 3600.0


def _env_float(name: str, default: float, low: float, high: float) -> float:
    try:
        value = float((os.environ.get(name) or "").strip() or default)
    except ValueError:
        return default
    return value if low <= value <= high else default


def not_evaluated_alert_settings() -> tuple[float, int, float]:
    """(rate limit, minimum sampled spans, window in seconds), from the operator's environment:
    `MATRIX_NOT_EVALUATED_ALERT_RATE` (0..1, default 0.2), `MATRIX_NOT_EVALUATED_ALERT_MIN_SAMPLES`
    (default 10) and `MATRIX_NOT_EVALUATED_ALERT_WINDOW_S` (default 24 h). Invalid values fall back."""
    rate = _env_float("MATRIX_NOT_EVALUATED_ALERT_RATE", DEFAULT_ALERT_RATE, 0.0, 1.0)
    min_samples = int(_env_float("MATRIX_NOT_EVALUATED_ALERT_MIN_SAMPLES", DEFAULT_ALERT_MIN_SAMPLES, 1, 1e9))
    window = _env_float("MATRIX_NOT_EVALUATED_ALERT_WINDOW_S", DEFAULT_ALERT_WINDOW_S, 60.0, 90 * 86400.0)
    return rate, min_samples, window


def _recent_alert(session: Session, project_id: str, online_eval_id: str, since: datetime) -> bool:
    """An alert of this eval (not of a rule) in the window: served by `ix_alerts_project_id`."""
    return session.scalars(
        select(Alert.id).where(
            Alert.project_id == project_id,
            Alert.online_eval_id == online_eval_id,
            Alert.rule_id.is_(None),
            Alert.created_at >= since,
        ).limit(1)
    ).first() is not None


def _count_window(
    session: Session, project_id: str, online_eval_id: str, name: str, since: datetime
) -> tuple[int, int]:
    """(not-evaluated records, scores) of the eval in the window.

    The records use `uq_online_eval_not_evaluated_span` (project, eval, ...) and filter the window on
    those rows. The scores have no index that bounds the window: `uq_scores_dedup` (project, dedup_key)
    only narrows to the project, because a `LIKE 'online:<eval>:%'` prefix uses a btree neither on
    PostgreSQL with a non-C collation nor on SQLite (case-insensitive LIKE). This runs only when no alert
    is in the window (`check_not_evaluated_rate`); an index on (project_id, name, created_at) would bound
    it (Z1 of cycle 5: recommendation, no migration here)."""
    missed = session.scalar(
        select(func.count(OnlineEvalNotEvaluated.id)).where(
            OnlineEvalNotEvaluated.project_id == project_id,
            OnlineEvalNotEvaluated.online_eval_id == online_eval_id,
            OnlineEvalNotEvaluated.created_at >= since,
        )
    ) or 0
    scored = session.scalar(
        select(func.count(Score.id)).where(
            Score.project_id == project_id,
            Score.name == name,
            Score.dedup_key.like(ONLINE_PREFIX + online_eval_id + ":%"),  # a read: no counter to bump
            Score.created_at >= since,
        )
    ) or 0
    return int(missed), int(scored)


def check_not_evaluated_rate(session: Session, project_id: str, online_eval_id: str) -> Alert | None:
    """Alert when the eval's share of spans the judge could not score passes the limit (J3).

    Over the window: not-evaluated records against those records plus the eval's scores. Fires only from
    `min_samples` spans on, and at most once per window per eval (a newer alert of this eval in the
    window is enough, and it is looked up before anything is counted). The message carries counts only,
    never the judge's text. Flushed in the caller's transaction (the job commits it with the record)."""
    limit, min_samples, window = not_evaluated_alert_settings()
    since = utcnow() - timedelta(seconds=window)
    ev = session.scalars(
        select(OnlineEval).where(OnlineEval.id == online_eval_id, OnlineEval.project_id == project_id)
    ).first()
    if ev is None:
        return None
    # The cheap check first: with an alert of this eval already in the window nothing is raised, so the
    # counts (the score count has no index on the window, see `_count_window`) are not run at all.
    if _recent_alert(session, project_id, online_eval_id, since):
        return None
    missed, scored = _count_window(session, project_id, online_eval_id, ev.name, since)
    total = missed + scored
    if total < min_samples or missed / total < limit:
        return None
    hours = window / 3600
    alert = Alert(
        project_id=project_id,
        online_eval_id=online_eval_id,
        message=(
            f"Online eval '{ev.name}': the judge could not score {missed} of {total} sampled spans "
            f"in the last {hours:g} h ({missed / total:.0%}, limit {limit:.0%})"
        ),
    )
    session.add(alert)
    session.flush()
    logger.warning("online eval %s: not-evaluated rate %d/%d over the limit, alert raised",
                   online_eval_id, missed, total)
    return alert
