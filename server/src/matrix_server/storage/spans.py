"""Span storage: the `SpanStore` protocol, an in-memory store and a ClickHouse store.

Every read and write is scoped by `project_id`. Trace summaries are derived from spans:
root = span without parent (earliest one on ties; earliest span when none is parentless),
status = "error" if any span errored, cost summed, tokens summed over LLM and EMBEDDING spans
only (AGENT/CHAIN spans often repeat their children's usage), previews = root input/output
cut to 300 chars, session/user from the root or else the earliest span that has them, tags =
sorted union. Trace start = earliest span start; `since`/`until` filter on it. Pagination
cursors are opaque base64 of (time in µs, id), descending.

A span re-sent by an exporter retry is stored once: the last write wins in both stores.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
import math
import re
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol, runtime_checkable
from urllib.parse import unquote, urlsplit

from matrix_server.config import Settings
from matrix_server.domain.spans import SessionSummary, Span, SpanKind, TraceSummary, input_text

logger = logging.getLogger(__name__)

PREVIEW_CHARS = 300
MAX_LIMIT = 500
# Span kinds whose token usage counts towards trace/overview totals (same kinds that are costed).
USAGE_KINDS = frozenset({SpanKind.LLM, SpanKind.EMBEDDING})
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


class InvalidCursor(ValueError):
    """The pagination cursor is malformed."""


@runtime_checkable
class SpanStore(Protocol):
    def insert(self, spans: list[Span]) -> None: ...

    def list_traces(
        self,
        project_id: str,
        *,
        session_id: str | None = None,
        user_id: str | None = None,
        name: str | None = None,
        status: str | None = None,
        kind: str | None = None,
        model: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> tuple[list[TraceSummary], str | None]: ...

    def get_trace(self, project_id: str, trace_id: str) -> tuple[TraceSummary, list[Span]] | None: ...

    def get_traces_batch(
        self, project_id: str, trace_ids: Sequence[str]
    ) -> dict[str, tuple[TraceSummary, list[Span]]]: ...

    def list_sessions(
        self, project_id: str, limit: int = 50, cursor: str | None = None
    ) -> tuple[list[SessionSummary], str | None]: ...

    def get_session(
        self, project_id: str, session_id: str, limit: int = 50, cursor: str | None = None
    ) -> tuple[SessionSummary, list[TraceSummary], str | None] | None:
        """Session summary plus one page of its traces (newest first) and the next cursor."""
        ...

    def overview(self, project_id: str, since: datetime | None = None) -> dict[str, Any]: ...

    def sample_traces(
        self,
        project_id: str,
        *,
        since: datetime,
        until: datetime,
        name: str | None = None,
        limit: int = 10_000,
        max_chars: int = 8_000,
        max_total_chars: int = 160_000_000,
        check: Callable[[], None] = lambda: None,
    ) -> tuple[list[dict[str, Any]], int]:
        """`(rows, total)`: up to `limit` of the `total` traces that start in `[since, until)`, chosen by a hash of
        their id (spread over the window, and the same ones each time), one dict per trace with latency, tokens, cost,
        status, first model used and the root's input (`input_text`) and output cut to `max_chars` (drift, D1 of the ciclo 11). It
        stops early once the texts add up to `max_total_chars`; `check` runs before each batch and may raise."""
        ...

    def get_span(self, project_id: str, trace_id: str, span_id: str) -> Span | None: ...

    def delete_project(self, project_id: str) -> None:
        """Remove every span of a project (project deletion; may complete asynchronously)."""
        ...


# --------------------------------------------------------------------------- shared helpers

# How ClickHouse gathers the writes that arrive together before it stores them (`async_insert`), with the answer only
# after they are stored. The server's own wait goes from 50 ms with one client to 200 ms with many, and that wait was
# nearly the whole time of an ingestion request and of a batch of run metrics on the Mac. Up to 50 ms still puts the
# writes of many clients in at most 20 parts a second per table, far below what the merges take.
ASYNC_INSERT_SETTINGS = {
    "async_insert": 1,
    "wait_for_async_insert": 1,
    "async_insert_busy_timeout_min_ms": 5,
    "async_insert_busy_timeout_max_ms": 50,
}


def to_micros(value: datetime) -> int:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    delta = value - _EPOCH
    return (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds


def from_micros(micros: int) -> datetime:
    return _EPOCH + timedelta(microseconds=int(micros))


def encode_cursor(time: datetime, key: str) -> str:
    raw = json.dumps([to_micros(time), key], separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[int, str]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        micros, key = json.loads(raw)
    except (binascii.Error, ValueError, TypeError) as exc:
        raise InvalidCursor("invalid cursor") from exc
    if not isinstance(micros, int) or isinstance(micros, bool) or not isinstance(key, str):
        raise InvalidCursor("invalid cursor")
    return micros, key


def _clamp_limit(limit: int) -> int:
    return max(1, min(int(limit), MAX_LIMIT))


def _root_key(span: Span) -> tuple[bool, datetime, str]:
    return (span.parent_span_id is not None, span.start_time, span.span_id)


def _preview(value: str | None) -> str | None:
    return None if value is None else value[:PREVIEW_CHARS]


def summarize_trace(spans: Sequence[Span]) -> TraceSummary:
    if not spans:
        raise ValueError("a trace needs at least one span")
    ordered = sorted(spans, key=_root_key)
    root = ordered[0]
    start = min(s.start_time for s in spans)
    end = max(s.end_time for s in spans)
    return TraceSummary(
        trace_id=root.trace_id,
        name=root.name,
        session_id=next((s.session_id for s in ordered if s.session_id), None),
        user_id=next((s.user_id for s in ordered if s.user_id), None),
        start_time=start,
        end_time=end,
        duration_ms=(to_micros(end) - to_micros(start)) / 1000,
        status="error" if any(s.status == "error" for s in spans) else "ok",
        span_count=len(spans),
        input_tokens=sum(s.input_tokens for s in spans if s.kind in USAGE_KINDS),
        output_tokens=sum(s.output_tokens for s in spans if s.kind in USAGE_KINDS),
        total_cost_usd=sum(s.cost_usd for s in spans),
        root_kind=root.kind,
        input_preview=_preview(input_text(root)),
        output_preview=_preview(root.output),
        tags=sorted({t for s in spans for t in s.tags}),
    )


def _text_chars(row: dict[str, Any]) -> int:
    return len(row["input"] or "") + len(row["output"] or "")


def percentile(values: Sequence[float], q: float) -> float:
    """Linear interpolation (numpy default, ClickHouse quantileExactInclusive)."""
    if not values:
        return 0.0
    ordered = sorted(values)
    pos = (len(ordered) - 1) * q
    low = math.floor(pos)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (pos - low)


def _trace_matches(
    summary: TraceSummary,
    *,
    session_id: str | None,
    user_id: str | None,
    name: str | None,
    status: str | None,
    kind: str | None,
    since: datetime | None,
    until: datetime | None,
) -> bool:
    if session_id is not None and summary.session_id != session_id:
        return False
    if user_id is not None and summary.user_id != user_id:
        return False
    if name is not None and summary.name != name:
        return False
    if status is not None and summary.status != status:
        return False
    if kind is not None and summary.root_kind.value != kind:
        return False
    if since is not None and summary.start_time < since:
        return False
    return until is None or summary.start_time <= until


def _empty_overview() -> dict[str, Any]:
    return {
        "trace_count": 0,
        "error_rate": 0.0,
        "p50_latency_ms": 0.0,
        "p95_latency_ms": 0.0,
        "total_cost_usd": 0.0,
        "input_tokens": 0,
        "output_tokens": 0,
        "by_model": [],
    }


# --------------------------------------------------------------------------- memory


class MemorySpanStore:
    """Thread-safe in-memory store for tests and dev mode. Re-inserting a span id replaces it."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._data: dict[str, dict[str, dict[str, Span]]] = {}

    def insert(self, spans: list[Span]) -> None:
        with self._lock:
            for span in spans:
                if not span.project_id:
                    raise ValueError("span without project_id")
                trace = self._data.setdefault(span.project_id, {}).setdefault(span.trace_id, {})
                trace[span.span_id] = span

    def _traces_with_model(self, project_id: str, model: str) -> set[str]:
        with self._lock:
            return {
                trace_id
                for trace_id, spans in self._data.get(project_id, {}).items()
                if any(span.model == model for span in spans.values())
            }

    def _summaries(self, project_id: str) -> list[TraceSummary]:
        with self._lock:
            traces = [list(t.values()) for t in self._data.get(project_id, {}).values()]
        return [summarize_trace(spans) for spans in traces if spans]

    def list_traces(
        self,
        project_id: str,
        *,
        session_id: str | None = None,
        user_id: str | None = None,
        name: str | None = None,
        status: str | None = None,
        kind: str | None = None,
        model: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> tuple[list[TraceSummary], str | None]:
        limit = _clamp_limit(limit)
        after = decode_cursor(cursor) if cursor else None
        with_model = self._traces_with_model(project_id, model) if model is not None else None
        items = [
            s
            for s in self._summaries(project_id)
            if (with_model is None or s.trace_id in with_model)
            and _trace_matches(
                s,
                session_id=session_id,
                user_id=user_id,
                name=name,
                status=status,
                kind=kind,
                since=since,
                until=until,
            )
        ]
        items.sort(key=lambda s: (to_micros(s.start_time), s.trace_id), reverse=True)
        if after is not None:
            items = [s for s in items if (to_micros(s.start_time), s.trace_id) < after]
        return _page(items, limit, lambda s: encode_cursor(s.start_time, s.trace_id))

    def get_trace(self, project_id: str, trace_id: str) -> tuple[TraceSummary, list[Span]] | None:
        with self._lock:
            spans = list(self._data.get(project_id, {}).get(trace_id, {}).values())
        if not spans:
            return None
        spans.sort(key=lambda s: (s.start_time, s.span_id))
        return summarize_trace(spans), spans

    def get_traces_batch(
        self, project_id: str, trace_ids: Sequence[str]
    ) -> dict[str, tuple[TraceSummary, list[Span]]]:
        unique_ids = list(dict.fromkeys(tid for tid in trace_ids if tid))
        if not unique_ids:
            return {}
        with self._lock:
            proj = self._data.get(project_id, {})
            raw_by_trace = {tid: list(proj[tid].values()) for tid in unique_ids if proj.get(tid)}
        out: dict[str, tuple[TraceSummary, list[Span]]] = {}
        for tid, spans in raw_by_trace.items():
            spans.sort(key=lambda s: (s.start_time, s.span_id))
            out[tid] = (summarize_trace(spans), spans)
        return out

    def _sessions(self, project_id: str) -> list[SessionSummary]:
        by_session: dict[str, list[TraceSummary]] = {}
        for summary in self._summaries(project_id):
            if summary.session_id:
                by_session.setdefault(summary.session_id, []).append(summary)
        sessions = []
        for sid, traces in by_session.items():
            traces.sort(key=lambda s: (s.start_time, s.trace_id))
            sessions.append(
                SessionSummary(
                    session_id=sid,
                    user_id=next((t.user_id for t in traces if t.user_id), None),
                    trace_count=len(traces),
                    first_seen=min(t.start_time for t in traces),
                    last_seen=max(t.end_time for t in traces),
                    total_cost_usd=sum(t.total_cost_usd for t in traces),
                )
            )
        return sessions

    def list_sessions(
        self, project_id: str, limit: int = 50, cursor: str | None = None
    ) -> tuple[list[SessionSummary], str | None]:
        limit = _clamp_limit(limit)
        after = decode_cursor(cursor) if cursor else None
        items = sorted(
            self._sessions(project_id), key=lambda s: (to_micros(s.last_seen), s.session_id), reverse=True
        )
        if after is not None:
            items = [s for s in items if (to_micros(s.last_seen), s.session_id) < after]
        return _page(items, limit, lambda s: encode_cursor(s.last_seen, s.session_id))

    def get_session(
        self, project_id: str, session_id: str, limit: int = 50, cursor: str | None = None
    ) -> tuple[SessionSummary, list[TraceSummary], str | None] | None:
        summary = next((s for s in self._sessions(project_id) if s.session_id == session_id), None)
        if summary is None:
            return None
        traces, next_cursor = self.list_traces(project_id, session_id=session_id, limit=limit, cursor=cursor)
        return summary, traces, next_cursor

    def overview(self, project_id: str, since: datetime | None = None) -> dict[str, Any]:
        summaries = [s for s in self._summaries(project_id) if since is None or s.start_time >= since]
        if not summaries:
            return _empty_overview()
        trace_ids = {s.trace_id for s in summaries}
        with self._lock:
            spans = [
                span
                for tid, trace in self._data.get(project_id, {}).items()
                if tid in trace_ids
                for span in trace.values()
            ]
        models: dict[str, list[float]] = {}
        for span in spans:
            if span.model:
                models.setdefault(span.model, []).append(span.cost_usd)
        durations = [s.duration_ms for s in summaries]
        by_model = [{"model": m, "calls": len(c), "cost_usd": sum(c)} for m, c in models.items()]
        by_model.sort(key=lambda m: (-m["cost_usd"], m["model"]))
        return {
            "trace_count": len(summaries),
            "error_rate": sum(1 for s in summaries if s.status == "error") / len(summaries),
            "p50_latency_ms": percentile(durations, 0.5),
            "p95_latency_ms": percentile(durations, 0.95),
            "total_cost_usd": sum(s.total_cost_usd for s in summaries),
            "input_tokens": sum(s.input_tokens for s in summaries),
            "output_tokens": sum(s.output_tokens for s in summaries),
            "by_model": by_model,
        }

    def sample_traces(
        self,
        project_id: str,
        *,
        since: datetime,
        until: datetime,
        name: str | None = None,
        limit: int = 10_000,
        max_chars: int = 8_000,
        max_total_chars: int = 160_000_000,
        check: Callable[[], None] = lambda: None,
    ) -> tuple[list[dict[str, Any]], int]:
        with self._lock:
            traces = [list(t.values()) for t in self._data.get(project_id, {}).values() if t]
        found = [(s, spans) for spans in traces if since <= (s := summarize_trace(spans)).start_time < until]
        if name is not None:
            found = [(s, spans) for s, spans in found if s.name == name]
        found.sort(key=lambda f: (hashlib.sha256(f[0].trace_id.encode()).digest(), f[0].trace_id))
        check()
        rows: list[dict[str, Any]] = []
        chars = 0
        for summary, spans in found[:limit]:
            if chars >= max_total_chars:
                break
            ordered = sorted(spans, key=_root_key)
            root = ordered[0]
            asked = input_text(root)
            rows.append({
                "trace_id": summary.trace_id,
                "latency_ms": summary.duration_ms,
                "input_tokens": summary.input_tokens,
                "output_tokens": summary.output_tokens,
                "cost_usd": summary.total_cost_usd,
                "status": summary.status,
                "model": next((s.model for s in ordered if s.model), None),
                "input": None if asked is None else asked[:max_chars],
                "output": None if root.output is None else root.output[:max_chars],
            })
            chars += _text_chars(rows[-1])
        return rows, len(found)

    def get_span(self, project_id: str, trace_id: str, span_id: str) -> Span | None:
        with self._lock:
            return self._data.get(project_id, {}).get(trace_id, {}).get(span_id)

    def delete_project(self, project_id: str) -> None:
        with self._lock:
            self._data.pop(project_id, None)


def _page(items: list[Any], limit: int, make_cursor: Any) -> tuple[list[Any], str | None]:
    if len(items) > limit:
        page = items[:limit]
        return page, make_cursor(page[-1])
    return items, None


# --------------------------------------------------------------------------- ClickHouse

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_JSON_COLUMNS = (
    "input_messages",
    "output_messages",
    "documents",
    "tool",
    "media",
    "invocation_parameters",
    "attributes",
    "events",
)
# (name, type); order is the insert order.
_COLUMNS: tuple[tuple[str, str], ...] = (
    ("project_id", "String"),
    ("trace_id", "String"),
    ("span_id", "String"),
    ("parent_span_id", "String"),
    ("name", "String"),
    ("kind", "LowCardinality(String)"),
    ("start_time", "DateTime64(6, 'UTC')"),
    ("end_time", "DateTime64(6, 'UTC')"),
    ("duration_ms", "Float64"),
    ("status", "LowCardinality(String)"),
    ("status_message", "Nullable(String)"),
    ("model", "LowCardinality(String)"),
    ("provider", "LowCardinality(String)"),
    ("input_tokens", "UInt64"),
    ("output_tokens", "UInt64"),
    ("reasoning_tokens", "UInt64"),
    ("cache_read_tokens", "UInt64"),
    ("cache_write_tokens", "UInt64"),
    ("cost_usd", "Float64"),
    ("ttft_ms", "Nullable(Float64)"),
    ("input", "Nullable(String) CODEC(ZSTD(3))"),
    ("output", "Nullable(String) CODEC(ZSTD(3))"),
    ("input_messages", "String CODEC(ZSTD(3))"),
    ("output_messages", "String CODEC(ZSTD(3))"),
    ("documents", "String CODEC(ZSTD(3))"),
    ("tool", "String CODEC(ZSTD(3))"),
    ("media", "String CODEC(ZSTD(3))"),
    ("invocation_parameters", "String CODEC(ZSTD(3))"),
    ("attributes", "String CODEC(ZSTD(3))"),
    ("events", "String CODEC(ZSTD(3))"),
    ("session_id", "String"),
    ("user_id", "String"),
    ("tags", "Array(String)"),
)
_COLUMN_NAMES = [name for name, _ in _COLUMNS]
_TIME_COLUMNS = ("start_time", "end_time")
_SELECT_SPAN = ", ".join(
    f"toUnixTimestamp64Micro({c}) AS {c}" if c in _TIME_COLUMNS else c for c in _COLUMN_NAMES[1:]
)
# Root ordering key: parentless first, then earliest, then span id (same as `_root_key`).
_ROOT_KEY = "tuple(parent_span_id != '', start_time, span_id)"
_USAGE_FILTER = "kind IN ({})".format(", ".join(f"'{k.value}'" for k in sorted(USAGE_KINDS)))
# Columns read by the aggregations (the dedup key columns first).
_LIGHT_COLUMNS = (
    "project_id, trace_id, span_id, parent_span_id, name, kind, start_time, end_time, status, "
    "model, input_tokens, output_tokens, cost_usd, session_id, user_id"
)
# `domain.spans.input_text` in SQL: the input, else the last user message (gateway spans have only messages).
_INPUT_TEXT = (
    "if(match(ifNull(input, ''), '[^[:space:]]'), input, ifNull(nullIf(JSONExtractString(arrayLast("
    "m -> JSONExtractString(m, 'role') = 'user' AND match(JSONExtractString(m, 'content'), '[^[:space:]]'), "
    "JSONExtractArrayRaw(input_messages)), 'content'), ''), input))"
)
_SUMMARY_COLUMNS = f"{_LIGHT_COLUMNS}, leftUTF8({_INPUT_TEXT}, {PREVIEW_CHARS}) AS input_cut, output, tags"
_TRACE_AGG = f"""
    toUnixTimestamp64Micro(min(start_time)) AS ts,
    toUnixTimestamp64Micro(max(end_time)) AS te,
    count() AS span_count,
    sumIf(input_tokens, {_USAGE_FILTER}) AS in_tok,
    sumIf(output_tokens, {_USAGE_FILTER}) AS out_tok,
    sum(cost_usd) AS cost,
    max(status = 'error') AS has_error,
    argMin(name, {_ROOT_KEY}) AS root_name,
    argMin(kind, {_ROOT_KEY}) AS root_kind,
    argMin(tuple(input_cut), {_ROOT_KEY}).1 AS input_preview,
    argMin(tuple(leftUTF8(output, {PREVIEW_CHARS})), {_ROOT_KEY}).1 AS output_preview,
    argMinIf(session_id, {_ROOT_KEY}, session_id != '') AS sid,
    argMinIf(user_id, {_ROOT_KEY}, user_id != '') AS uid,
    arraySort(groupUniqArrayArray(tags)) AS all_tags
"""


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def _span_row(span: Span) -> list[Any]:
    data = span.model_dump(mode="json")
    return [
        span.project_id,
        span.trace_id,
        span.span_id,
        span.parent_span_id or "",
        span.name,
        span.kind.value,
        span.start_time,
        span.end_time,
        span.duration_ms,
        span.status,
        span.status_message,
        span.model or "",
        span.provider or "",
        span.input_tokens,
        span.output_tokens,
        span.reasoning_tokens,
        span.cache_read_tokens,
        span.cache_write_tokens,
        span.cost_usd,
        span.ttft_ms,
        span.input,
        span.output,
        _dumps(data["input_messages"]),
        _dumps(data["output_messages"]),
        _dumps(data["documents"]),
        _dumps(data["tool"]) if span.tool is not None else "",
        _dumps(data["media"]),
        _dumps(data["invocation_parameters"]),
        _dumps(data["attributes"]),
        _dumps(data["events"]),
        span.session_id or "",
        span.user_id or "",
        list(span.tags),
    ]


def _span_from_row(project_id: str, row: dict[str, Any]) -> Span:
    data = dict(row)
    for col in _TIME_COLUMNS:
        data[col] = from_micros(data[col])
    for col in _JSON_COLUMNS:
        data[col] = json.loads(data[col]) if data[col] else None
    for col in ("parent_span_id", "model", "provider", "session_id", "user_id"):
        data[col] = data[col] or None
    for col in ("input_messages", "output_messages", "documents", "media", "events"):
        data[col] = data[col] or []
    for col in ("invocation_parameters", "attributes"):
        data[col] = data[col] or {}
    data["project_id"] = project_id
    return Span.model_validate(data)


def _summary_from_row(row: dict[str, Any]) -> TraceSummary:
    try:
        root_kind = SpanKind(row["root_kind"])
    except ValueError:
        root_kind = SpanKind.UNKNOWN
    return TraceSummary(
        trace_id=row["trace_id"],
        name=row["root_name"],
        session_id=row["sid"] or None,
        user_id=row["uid"] or None,
        start_time=from_micros(row["ts"]),
        end_time=from_micros(row["te"]),
        duration_ms=(row["te"] - row["ts"]) / 1000,
        status="error" if row["has_error"] else "ok",
        span_count=int(row["span_count"]),
        input_tokens=int(row["in_tok"]),
        output_tokens=int(row["out_tok"]),
        total_cost_usd=float(row["cost"]),
        root_kind=root_kind,
        input_preview=row["input_preview"],
        output_preview=row["output_preview"],
        tags=list(row["all_tags"]),
    )


def _finite(value: Any) -> float:
    number = float(value or 0.0)
    return 0.0 if math.isnan(number) or math.isinf(number) else number


_READ_THREADS = 8


# The TTL `apply_retention` writes, as ClickHouse prints it back.
_RETENTION_TTL = re.compile(r"\bTTL toDateTime\(start_time\) \+ toIntervalDay\((\d+)\)")


class ClickHouseSpanStore:
    """Spans in a ClickHouse `ReplacingMergeTree(version)` table, parameterized queries only.

    Layout: `ORDER BY (project_id, trace_id, start_time, span_id)` makes a trace a contiguous
    range of the primary key, so trace/span lookups and the per-page aggregation
    (`trace_id IN (...)`) read only the needed granules. `list_traces` first ranks trace ids
    with a `GROUP BY trace_id` over light columns of one project, then aggregates the heavy
    columns (previews, tags) only for the page. Partitions by month prune `since` filters.

    Exporter retries can store a span more than once. Each insert gets a strictly increasing
    `version` (server clock in ns, assigned here, never a column DEFAULT); background merges
    keep the highest version, and every read deduplicates first (`LIMIT 1 BY` span key ordered
    by `version DESC`) so aggregates never count a retried span twice, merged or not.
    """

    def __init__(
        self,
        url: str,
        database: str = "matrix",
        *,
        async_insert: bool = True,
        client: Any = None,
    ) -> None:
        if not _IDENTIFIER.match(database):
            raise ValueError("invalid ClickHouse database name")
        self.database = database
        self.table = f"`{database}`.`spans`"
        self._insert_settings = dict(ASYNC_INSERT_SETTINGS) if async_insert else {}
        self._client = client if client is not None else self._connect(url)
        self._version_lock = threading.Lock()
        self._last_version = 0
        # For the second query of a read that needs two; its threads start on first use.
        self._pool = ThreadPoolExecutor(max_workers=_READ_THREADS, thread_name_prefix="matrix-spans-read")

    @staticmethod
    def _connect(url: str) -> Any:
        import clickhouse_connect

        parts = urlsplit(url)
        secure = parts.scheme == "https"
        return clickhouse_connect.get_client(
            host=parts.hostname or "localhost",
            port=parts.port or (8443 if secure else 8123),
            username=unquote(parts.username) if parts.username else "default",
            password=unquote(parts.password) if parts.password else "",
            secure=secure,
            autogenerate_session_id=False,
        )

    def ping(self, timeout: float = 2.0) -> bool:
        """Cheap reachability check for `/ready` (audit Z1-L13): ClickHouse's `/ping` with a short timeout.
        Never raises; any failure is `False`."""
        try:
            return bool(self._client.ping(timeout=timeout))
        except Exception:  # noqa: BLE001 - readiness only wants up/down
            return False

    # ---- schema

    def ensure_schema(self) -> None:
        columns = ",\n    ".join(f"`{name}` {ctype}" for name, ctype in _COLUMNS)
        self._client.command(f"CREATE DATABASE IF NOT EXISTS `{self.database}`")
        self._client.command(
            f"""
CREATE TABLE IF NOT EXISTS {self.table} (
    {columns},
    `version` UInt64,
    INDEX idx_session session_id TYPE bloom_filter(0.01) GRANULARITY 4,
    INDEX idx_user user_id TYPE bloom_filter(0.01) GRANULARITY 4,
    INDEX idx_model model TYPE set(256) GRANULARITY 4
)
ENGINE = ReplacingMergeTree(version)
PARTITION BY toYYYYMM(start_time)
ORDER BY (project_id, trace_id, start_time, span_id)
SETTINGS index_granularity = 8192
"""
        )
        # No migration path: a table from before the ReplacingMergeTree switch (pre-release, no
        # production data) must be dropped and recreated.
        engine = self._client.query(
            "SELECT engine FROM system.tables WHERE database = {db:String} AND name = 'spans'",
            parameters={"db": self.database},
        ).result_rows
        if engine and engine[0][0] != "ReplacingMergeTree":
            raise RuntimeError(
                f"{self.table} uses {engine[0][0]}; drop it so it is recreated as ReplacingMergeTree"
            )

    def retention_days(self) -> int | None:
        """Days the table keeps a span, or `None` when it keeps them all."""
        ttl = _RETENTION_TTL.search(self._table_ddl())
        return int(ttl.group(1)) if ttl else None

    def _table_ddl(self) -> str:
        rows = self._client.query(
            "SELECT create_table_query FROM system.tables WHERE database = {db:String} AND name = 'spans'",
            parameters={"db": self.database},
        ).result_rows
        return str(rows[0][0]) if rows else ""

    def apply_retention(self, days: int | None) -> bool:
        """Make the table keep spans for `days` (by `start_time`), or for good with `None`; `True` if it changed.

        ClickHouse deletes the expired spans by itself, in background merges, within hours of a new deadline and as
        days go by. Only a changed deadline alters the table, so restarts cost nothing. `None` only takes off a TTL
        written here: one an operator wrote by hand stays."""
        if self.retention_days() == days:
            return False
        if days is None:
            self._client.command(f"ALTER TABLE {self.table} REMOVE TTL")
        else:
            self._client.command(
                f"ALTER TABLE {self.table} MODIFY TTL toDateTime(start_time) + toIntervalDay({int(days)})"
            )
        return True

    def drop_database(self) -> None:
        self._client.command(f"DROP DATABASE IF EXISTS `{self.database}`")

    def delete_project(self, project_id: str) -> None:
        """Schedules a mutation (applied asynchronously by ClickHouse)."""
        if not project_id:
            raise ValueError("project_id required")
        self._client.command(
            f"ALTER TABLE {self.table} DELETE WHERE project_id = {{project_id:String}}",
            parameters={"project_id": project_id},
        )

    # ---- writes

    def insert(self, spans: list[Span]) -> None:
        if not spans:
            return
        for span in spans:
            if not span.project_id:
                raise ValueError("span without project_id")
        first = self._next_versions(len(spans))
        # Later rows of a batch get higher versions, so in-batch duplicates also resolve to the last.
        rows = [[*_span_row(s), first + i] for i, s in enumerate(spans)]
        self._client.insert(
            self.table,
            rows,
            column_names=[*_COLUMN_NAMES, "version"],
            settings=self._insert_settings,
        )

    def _next_versions(self, count: int) -> int:
        """First of `count` strictly increasing versions (ns since epoch, monotonic in-process)."""
        with self._version_lock:
            first = max(time.time_ns(), self._last_version + 1)
            self._last_version = first + count - 1
            return first

    def _dedup(self, columns: str, where: str) -> str:
        """Subquery with one row per span (highest version) among rows matching `where`."""
        return f"""(
            SELECT {columns}
            FROM {self.table}
            WHERE {where}
            ORDER BY version DESC
            LIMIT 1 BY project_id, trace_id, span_id
        )"""

    def _since_candidates(self) -> str:
        """Traces with a span at or after `since`: a trace starting at/after `since` is among them.

        Exact pre-filter (no slack): the trace start is then recomputed over all of its spans.
        """
        return f"""trace_id IN (
            SELECT trace_id FROM {self.table}
            WHERE project_id = {{project_id:String}}
              AND start_time >= fromUnixTimestamp64Micro({{since:Int64}}, 'UTC')
        )"""

    def _traces_with(self, column: str) -> str:
        """Traces with a span, in any stored version, whose `column` is the parameter of the same name: every trace
        whose value is that one is among them, so the aggregation reads only traces that can match. The value of the
        trace is then recomputed from the latest version of each span."""
        return f"""trace_id IN (
            SELECT trace_id FROM {self.table}
            WHERE project_id = {{project_id:String}} AND {column} = {{{column}:String}}
        )"""

    # ---- reads

    def _together(self, first: Callable[[], Any], second: Callable[[], Any]) -> tuple[Any, Any]:
        """Run two independent queries of one read at the same time: they only read, and the client is already shared by
        the API's threads. An error of either one is raised here."""
        other = self._pool.submit(second)
        return first(), other.result()

    def _rows(self, sql: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        result = self._client.query(sql, parameters=params)
        names = result.column_names
        return [dict(zip(names, row, strict=True)) for row in result.result_rows]

    def list_traces(
        self,
        project_id: str,
        *,
        session_id: str | None = None,
        user_id: str | None = None,
        name: str | None = None,
        status: str | None = None,
        kind: str | None = None,
        model: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> tuple[list[TraceSummary], str | None]:
        limit = _clamp_limit(limit)
        params: dict[str, Any] = {"project_id": project_id, "limit": limit + 1}
        where = ["project_id = {project_id:String}"]
        having = ["1"]
        if since is not None:
            params["since"] = to_micros(since)
            where.append(self._since_candidates())
            having.append("ts >= {since:Int64}")
        if until is not None:
            params["until"] = to_micros(until)
            having.append("ts <= {until:Int64}")
        if session_id is not None:
            params["session_id"] = session_id
            where.append(self._traces_with("session_id"))
            having.append("sid = {session_id:String}")
        if user_id is not None:
            params["user_id"] = user_id
            where.append(self._traces_with("user_id"))
            having.append("uid = {user_id:String}")
        if name is not None:
            params["name"] = name
            having.append("root_name = {name:String}")
        if kind is not None:
            params["kind"] = kind
            having.append("root_kind = {kind:String}")
        if model is not None:
            params["model"] = model
            # Any span of the trace called it, like the overview's calls per model. Pre-filtered in WHERE, so the
            # aggregation reads only traces that can match; the HAVING then looks at the latest version of each span.
            where.append(self._traces_with("model"))
            having.append("countIf(model = {model:String}) > 0")
        if status is not None:
            if status not in ("ok", "error"):
                return [], None
            params["has_error"] = 1 if status == "error" else 0
            having.append("has_error = {has_error:UInt8}")
        if cursor:
            params["cursor_ts"], params["cursor_id"] = decode_cursor(cursor)
            having.append("(ts, trace_id) < ({cursor_ts:Int64}, {cursor_id:String})")
        ranked = f"""
            SELECT trace_id
            FROM (
                SELECT
                    trace_id,
                    toUnixTimestamp64Micro(min(start_time)) AS ts,
                    max(status = 'error') AS has_error,
                    argMin(name, {_ROOT_KEY}) AS root_name,
                    argMin(kind, {_ROOT_KEY}) AS root_kind,
                    argMinIf(session_id, {_ROOT_KEY}, session_id != '') AS sid,
                    argMinIf(user_id, {_ROOT_KEY}, user_id != '') AS uid
                FROM {self._dedup(_LIGHT_COLUMNS, " AND ".join(where))}
                GROUP BY trace_id
                HAVING {" AND ".join(having)}
                ORDER BY ts DESC, trace_id DESC
                LIMIT {{limit:UInt32}}
            )
        """
        page_where = f"project_id = {{project_id:String}} AND trace_id IN ({ranked})"
        sql = f"""
            SELECT trace_id, {_TRACE_AGG}
            FROM {self._dedup(_SUMMARY_COLUMNS, page_where)}
            GROUP BY trace_id
            ORDER BY ts DESC, trace_id DESC
        """
        items = [_summary_from_row(r) for r in self._rows(sql, params)]
        return _page(items, limit, lambda s: encode_cursor(s.start_time, s.trace_id))

    def _spans(self, project_id: str, trace_id: str, span_id: str | None = None) -> list[Span]:
        params = {"project_id": project_id, "trace_id": trace_id}
        span_filter = ""
        if span_id is not None:
            params["span_id"] = span_id
            span_filter = "AND span_id = {span_id:String}"
        sql = f"""
            SELECT {_SELECT_SPAN}
            FROM {self.table}
            WHERE project_id = {{project_id:String}} AND trace_id = {{trace_id:String}} {span_filter}
            ORDER BY version
        """
        # A retried export can store a span twice; the highest version (latest insert) wins.
        unique: dict[str, Span] = {}
        for row in self._rows(sql, params):
            unique[row["span_id"]] = _span_from_row(project_id, row)
        return sorted(unique.values(), key=lambda s: (s.start_time, s.span_id))

    def get_trace(self, project_id: str, trace_id: str) -> tuple[TraceSummary, list[Span]] | None:
        spans = self._spans(project_id, trace_id)
        if not spans:
            return None
        return summarize_trace(spans), spans

    def get_traces_batch(
        self, project_id: str, trace_ids: Sequence[str]
    ) -> dict[str, tuple[TraceSummary, list[Span]]]:
        unique_ids = list(dict.fromkeys(tid for tid in trace_ids if tid))
        if not unique_ids:
            return {}
        sql = f"""
            SELECT {_SELECT_SPAN}
            FROM (
                SELECT *
                FROM {self.table}
                WHERE project_id = {{project_id:String}} AND trace_id IN {{trace_ids:Array(String)}}
                ORDER BY version DESC
                LIMIT 1 BY project_id, trace_id, span_id
            )
        """
        by_trace: dict[str, list[Span]] = {}
        for row in self._rows(sql, {"project_id": project_id, "trace_ids": unique_ids}):
            span = _span_from_row(project_id, row)
            by_trace.setdefault(span.trace_id, []).append(span)
        out: dict[str, tuple[TraceSummary, list[Span]]] = {}
        for tid, spans in by_trace.items():
            spans.sort(key=lambda s: (s.start_time, s.span_id))
            out[tid] = (summarize_trace(spans), spans)
        return out

    def sample_traces(
        self,
        project_id: str,
        *,
        since: datetime,
        until: datetime,
        name: str | None = None,
        limit: int = 10_000,
        max_chars: int = 8_000,
        max_total_chars: int = 160_000_000,
        check: Callable[[], None] = lambda: None,
    ) -> tuple[list[dict[str, Any]], int]:
        params: dict[str, Any] = {
            "project_id": project_id, "since": to_micros(since), "until": to_micros(until), "limit": limit,
        }
        having = "ts >= {since:Int64} AND ts < {until:Int64}"
        if name is not None:
            params["name"] = name
            having += " AND root_name = {name:String}"
        # A trace that starts in the window has a span that starts in it: only those are grouped, however old the window
        # is. Its start is then worked out over all of its spans.
        candidates = f"""
            SELECT trace_id FROM {self.table}
            WHERE project_id = {{project_id:String}}
              AND start_time >= fromUnixTimestamp64Micro({{since:Int64}}, 'UTC')
              AND start_time < fromUnixTimestamp64Micro({{until:Int64}}, 'UTC')
        """
        # Ids first, over the light columns only; the texts are then read a batch of traces at a time.
        picked = self._rows(
            f"""
            SELECT trace_id, count() OVER () AS total
            FROM (
                SELECT
                    trace_id,
                    toUnixTimestamp64Micro(min(start_time)) AS ts,
                    argMin(name, {_ROOT_KEY}) AS root_name
                FROM {self._dedup(_LIGHT_COLUMNS, f"project_id = {{project_id:String}} AND trace_id IN ({candidates})")}
                GROUP BY trace_id
                HAVING {having}
            )
            ORDER BY cityHash64(trace_id), trace_id
            LIMIT {{limit:UInt32}}
            """,
            params,
        )
        ids = [r["trace_id"] for r in picked]
        rows: list[dict[str, Any]] = []
        chars = 0
        texts = (
            f"{_LIGHT_COLUMNS}, leftUTF8({_INPUT_TEXT}, {int(max_chars)}) AS input_cut, "
            f"leftUTF8(output, {int(max_chars)}) AS output_cut"
        )
        for start in range(0, len(ids), MAX_LIMIT):
            if chars >= max_total_chars:
                break
            check()
            batch = ids[start : start + MAX_LIMIT]
            found = self._rows(
                f"""
                SELECT
                    trace_id,
                    toUnixTimestamp64Micro(min(start_time)) AS ts,
                    toUnixTimestamp64Micro(max(end_time)) AS te,
                    sumIf(input_tokens, {_USAGE_FILTER}) AS in_tok,
                    sumIf(output_tokens, {_USAGE_FILTER}) AS out_tok,
                    sum(cost_usd) AS cost,
                    max(status = 'error') AS has_error,
                    argMinIf(model, {_ROOT_KEY}, model != '') AS first_model,
                    argMin(tuple(input_cut), {_ROOT_KEY}).1 AS root_input,
                    argMin(tuple(output_cut), {_ROOT_KEY}).1 AS root_output
                FROM {self._dedup(texts, "project_id = {project_id:String} AND trace_id IN {ids:Array(String)}")}
                GROUP BY trace_id
                """,
                {"project_id": project_id, "ids": batch},
            )
            by_id = {r["trace_id"]: r for r in found}
            rows += [
                {
                    "trace_id": tid,
                    "latency_ms": (r["te"] - r["ts"]) / 1000,
                    "input_tokens": int(r["in_tok"]),
                    "output_tokens": int(r["out_tok"]),
                    "cost_usd": _finite(r["cost"]),
                    "status": "error" if r["has_error"] else "ok",
                    "model": r["first_model"] or None,
                    "input": r["root_input"],
                    "output": r["root_output"],
                }
                for tid in batch
                if (r := by_id.get(tid)) is not None  # deleted in between
            ]
            chars += sum(_text_chars(row) for row in rows[-len(batch):])
        return rows, int(picked[0]["total"]) if picked else 0

    def get_span(self, project_id: str, trace_id: str, span_id: str) -> Span | None:
        spans = self._spans(project_id, trace_id, span_id)
        return spans[0] if spans else None

    def _session_rows(
        self, project_id: str, *, session_id: str | None, limit: int, cursor: str | None
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"project_id": project_id, "limit": limit}
        having = ["1"]
        if session_id is not None:
            params["session_id"] = session_id
            having.append("sid = {session_id:String}")
        if cursor:
            params["cursor_ts"], params["cursor_id"] = decode_cursor(cursor)
            having.append("(last_seen, sid) < ({cursor_ts:Int64}, {cursor_id:String})")
        candidates = f"""trace_id IN (
            SELECT trace_id FROM {self.table}
            WHERE project_id = {{project_id:String}} AND session_id != ''
        )"""
        if session_id is not None:
            candidates = self._traces_with("session_id")
        session_traces = f"project_id = {{project_id:String}} AND {candidates}"
        sql = f"""
            SELECT
                sid,
                argMinIf(uid, tuple(ts, trace_id), uid != '') AS user_id,
                count() AS trace_count,
                min(ts) AS first_seen,
                max(te) AS last_seen,
                sum(cost) AS total_cost
            FROM (
                SELECT
                    trace_id,
                    toUnixTimestamp64Micro(min(start_time)) AS ts,
                    toUnixTimestamp64Micro(max(end_time)) AS te,
                    sum(cost_usd) AS cost,
                    argMinIf(session_id, {_ROOT_KEY}, session_id != '') AS sid,
                    argMinIf(user_id, {_ROOT_KEY}, user_id != '') AS uid
                FROM {self._dedup(_LIGHT_COLUMNS, session_traces)}
                GROUP BY trace_id
                HAVING sid != ''
            )
            GROUP BY sid
            HAVING {" AND ".join(having)}
            ORDER BY last_seen DESC, sid DESC
            LIMIT {{limit:UInt32}}
        """
        return self._rows(sql, params)

    @staticmethod
    def _session_from_row(row: dict[str, Any]) -> SessionSummary:
        return SessionSummary(
            session_id=row["sid"],
            user_id=row["user_id"] or None,
            trace_count=int(row["trace_count"]),
            first_seen=from_micros(row["first_seen"]),
            last_seen=from_micros(row["last_seen"]),
            total_cost_usd=float(row["total_cost"]),
        )

    def list_sessions(
        self, project_id: str, limit: int = 50, cursor: str | None = None
    ) -> tuple[list[SessionSummary], str | None]:
        limit = _clamp_limit(limit)
        rows = self._session_rows(project_id, session_id=None, limit=limit + 1, cursor=cursor)
        items = [self._session_from_row(r) for r in rows]
        return _page(items, limit, lambda s: encode_cursor(s.last_seen, s.session_id))

    def get_session(
        self, project_id: str, session_id: str, limit: int = 50, cursor: str | None = None
    ) -> tuple[SessionSummary, list[TraceSummary], str | None] | None:
        rows, (traces, next_cursor) = self._together(
            lambda: self._session_rows(project_id, session_id=session_id, limit=1, cursor=None),
            lambda: self.list_traces(project_id, session_id=session_id, limit=limit, cursor=cursor),
        )
        if not rows:
            return None
        return self._session_from_row(rows[0]), traces, next_cursor

    def overview(self, project_id: str, since: datetime | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {"project_id": project_id}
        where = "project_id = {project_id:String}"
        having = ""
        if since is not None:
            params["since"] = to_micros(since)
            where += f" AND {self._since_candidates()}"
            having = "HAVING ts >= {since:Int64}"
        traces = f"""
            SELECT
                trace_id,
                toUnixTimestamp64Micro(min(start_time)) AS ts,
                toUnixTimestamp64Micro(max(end_time)) AS te,
                max(status = 'error') AS has_error,
                sum(cost_usd) AS cost,
                sumIf(input_tokens, {_USAGE_FILTER}) AS in_tok,
                sumIf(output_tokens, {_USAGE_FILTER}) AS out_tok
            FROM {self._dedup(_LIGHT_COLUMNS, where)}
            GROUP BY trace_id
            {having}
        """
        totals_sql = f"""
            SELECT
                count() AS trace_count,
                avg(has_error) AS error_rate,
                quantileExactInclusive(0.5)((te - ts) / 1000) AS p50,
                quantileExactInclusive(0.95)((te - ts) / 1000) AS p95,
                sum(cost) AS total_cost,
                sum(in_tok) AS input_tokens,
                sum(out_tok) AS output_tokens
            FROM ({traces})
        """
        trace_filter = f"AND trace_id IN (SELECT trace_id FROM ({traces}))" if since is not None else ""
        models_sql = f"""
            SELECT model, count() AS calls, sum(cost_usd) AS model_cost
            FROM {self._dedup(_LIGHT_COLUMNS, f"project_id = {{project_id:String}} {trace_filter}")}
            WHERE model != ''
            GROUP BY model
            ORDER BY model_cost DESC, model ASC
        """
        (totals,), models = self._together(
            lambda: self._rows(totals_sql, params), lambda: self._rows(models_sql, params)
        )
        if not totals["trace_count"]:
            return _empty_overview()
        return {
            "trace_count": int(totals["trace_count"]),
            "error_rate": _finite(totals["error_rate"]),
            "p50_latency_ms": _finite(totals["p50"]),
            "p95_latency_ms": _finite(totals["p95"]),
            "total_cost_usd": _finite(totals["total_cost"]),
            "input_tokens": int(totals["input_tokens"]),
            "output_tokens": int(totals["output_tokens"]),
            "by_model": [
                {"model": m["model"], "calls": int(m["calls"]), "cost_usd": float(m["model_cost"])}
                for m in models
            ],
        }


def build_span_store(settings: Settings) -> SpanStore:
    """Store selected by `settings.span_store`; the ClickHouse schema is created if missing."""
    if settings.span_store == "clickhouse":
        # In queued OTLP ingestion (O1) the queue already batches, so its writes are plain synchronous inserts:
        # an async insert waited on would add the server's flush time (~200 ms) to every queue write.
        store = ClickHouseSpanStore(
            settings.clickhouse_url,
            settings.clickhouse_database,
            async_insert=settings.otlp_ingest_mode != "queued",
        )
        store.ensure_schema()
        return store
    return MemorySpanStore()


def apply_span_retention(store: SpanStore, days: int | None) -> None:
    """Apply `MATRIX_SPAN_RETENTION_DAYS` when the API starts. Only the API does it, so a worker started without the
    variable never undoes it. A failure is logged and the API starts anyway: the traces just stay."""
    if not isinstance(store, ClickHouseSpanStore):
        return
    try:
        changed = store.apply_retention(days)
    except Exception:
        logger.exception("could not apply MATRIX_SPAN_RETENTION_DAYS; the spans table keeps its current retention")
        return
    if changed and days is None:
        logger.warning("spans are now kept forever (MATRIX_SPAN_RETENTION_DAYS is empty)")
    elif changed:
        logger.warning("spans older than %d days are now deleted (MATRIX_SPAN_RETENTION_DAYS)", days)


__all__ = [
    "ClickHouseSpanStore",
    "InvalidCursor",
    "MemorySpanStore",
    "SpanStore",
    "apply_span_retention",
    "build_span_store",
    "decode_cursor",
    "encode_cursor",
    "summarize_trace",
]
