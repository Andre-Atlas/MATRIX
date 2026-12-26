"""Automatic trace of every gateway chat call (X1, ciclo 10, AND-125).

Before X1 the gateway wrote only its own request log (`GatewayRouter._record_log`): a personal app that called the
gateway did not show up in the inspector. Now each chat completion (plain or streaming) also becomes one LLM span
(OpenInference attributes, normalized by the same code as `POST /v1/traces`) in the project of the caller:

- model asked and model that answered (a registry reference `matrix/<model>@<alias>` resolved by the G1 of ciclo 9
  keeps both, plus the version), provider, tokens, TTFT when streaming, latency, cost (zero for a local or simulated
  model), status and the sanitized error; a call to an A/B route (G1, ciclo 11) also keeps the route and its arm;
- the caller's trace is respected: with a valid W3C `traceparent` header the span joins that trace as a child of the
  caller's span; without one (or with an invalid one) it starts a new trace;
- message content goes through the redaction already used for stored model text (`safety.evaluator.redact_sensitive`:
  CPF, card numbers, API and MATRIX keys, AWS keys, passwords). A virtual key chooses its `trace_mode`: `full`
  (default, redacted content), `metadata` (no content at all: no messages, no output) or `off` (no span);
- writing is best effort and off the response path: `CallTrace.finish` only queues a small record in memory; a
  background thread builds the span (redaction included), writes the batch to the span store and runs the ingestion
  hooks (rules, online evaluation). A full queue drops the span (counted in
  `matrix_gateway_trace_spans_total{outcome="dropped"}`); a store failure is retried once and then dropped. Neither
  ever reaches the caller.

`MATRIX_GATEWAY_TRACE=false` turns the whole feature off (no tracer is built).
"""

from __future__ import annotations

import json
import logging
import re
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, Literal

from matrix_server import metrics
from matrix_server.domain.spans import Span
from matrix_server.ingest.openinference import UNKNOWN_MODEL_KEY, normalize
from matrix_server.ingest.otlp import RawEvent, RawSpan
from matrix_server.safety.evaluator import clean_model_text, redact_sensitive

logger = logging.getLogger(__name__)

TraceMode = Literal["full", "metadata", "off"]
TRACE_MODES: tuple[str, ...] = ("full", "metadata", "off")
DEFAULT_TRACE_MODE: TraceMode = "full"

SPAN_NAME = "gateway.chat_completions"
SCOPE_NAME = "matrix.gateway"
# Free answers (local model, simulator, cache hit): no cost, and no "unknown price" flag on the span.
FREE_PROVIDERS = frozenset({"ollama", "mock", "cache"})
# Scalar invocation parameters copied to the span; anything else (tools, response_format, stop lists, `user`) is
# named only, so a large or personal value never lands there.
_SCALAR_PARAMS = frozenset(
    {"temperature", "max_tokens", "top_p", "n", "seed", "presence_penalty", "frequency_penalty", "stream"}
)
_MAX_ATTEMPTS = 8
_MAX_ERROR_CHARS = 500
_TRACEPARENT_RE = re.compile(r"^([0-9a-f]{2})-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})(-[^\s]*)?$")
_ZERO_TRACE = "0" * 32
ERROR_TEXT_NOT_KEPT = "error text not kept (trace_mode=metadata)"
_ZERO_SPAN = "0" * 16


@dataclass(frozen=True)
class TraceParent:
    """The caller's span, from a W3C `traceparent` header."""

    trace_id: str
    span_id: str


def parse_traceparent(value: str | None) -> TraceParent | None:
    """A valid W3C trace context (`00-<trace-id>-<parent-id>-<flags>`), or None.

    Invalid headers are ignored (a new trace starts), as the spec asks: version `ff`, all-zero ids, wrong lengths or
    characters, and extra fields on version `00`."""
    if not value or len(value) > 256:
        return None
    match = _TRACEPARENT_RE.match(value.strip().lower())
    if match is None:
        return None
    version, trace_id, span_id, _flags, extra = match.groups()
    if version == "ff" or (version == "00" and extra):
        return None
    if trace_id == _ZERO_TRACE or span_id == _ZERO_SPAN:
        return None
    return TraceParent(trace_id=trace_id, span_id=span_id)


def normalize_trace_mode(value: str | None) -> TraceMode:
    if value in TRACE_MODES:
        return value  # type: ignore[return-value]
    return DEFAULT_TRACE_MODE


# --------------------------------------------------------------------------- one call


@dataclass
class _Pending:
    """Everything a span needs, captured on the request path without any per-character work."""

    project_id: str
    trace_id: str
    span_id: str
    parent_span_id: str | None
    start_ns: int
    end_ns: int
    mode: TraceMode
    attributes: dict[str, Any]
    messages: list[dict[str, Any]]
    output_text: str | None
    output_tool_calls: list[dict[str, Any]]
    ttft_ms: float | None
    error: str | None
    attempts: list[tuple[int, str, str, str]]  # (time ns, provider, model, sanitized error)
    cost_usd: float
    free: bool


@dataclass
class CallTrace:
    """The span of one gateway call, filled as the call goes and queued once by `finish`."""

    tracer: GatewayTracer
    project_id: str
    route: str
    requested_model: str
    mode: TraceMode
    messages: list[dict[str, Any]]
    params: dict[str, Any]
    stream: bool
    parent: TraceParent | None
    virtual_key: tuple[str, str] | None  # (id, prefix)
    trace_id: str = ""
    span_id: str = ""
    start_ns: int = 0
    _t0: float = 0.0
    _log: dict[str, Any] | None = None
    _served: dict[str, Any] | None = None
    _ab: tuple[str, str] | None = None
    _attempts: list[tuple[int, str, str, str]] = field(default_factory=list)
    _cache: str | None = None
    _cache_similarity: float | None = None
    _finished: bool = False

    def __post_init__(self) -> None:
        self.trace_id = self.parent.trace_id if self.parent is not None else secrets.token_hex(16)
        self.span_id = secrets.token_hex(8)
        self.start_ns = time.time_ns()
        self._t0 = time.monotonic()

    @property
    def traceparent(self) -> str:
        """This span as a `traceparent` value (what the response header returns)."""
        return f"00-{self.trace_id}-{self.span_id}-01"

    def record(self, log: dict[str, Any]) -> None:
        """The final request-log fields (model, provider, status, tokens, cost, latency, error).

        Names the row that will hold them (`log_id`, written back to `log`), so the span says which request-log
        entry is its own and the trace screen can open it."""
        log["log_id"] = f"gw-{secrets.token_hex(6)}"
        self._log = dict(log)

    def attempt(self, provider: str, model: str, error: str) -> None:
        """A failed attempt of the fallback cascade (an event on the span)."""
        if len(self._attempts) < _MAX_ATTEMPTS:
            self._attempts.append((time.time_ns(), provider, model, (error or "")[:_MAX_ERROR_CHARS]))

    def served(self, info: dict[str, Any] | None) -> None:
        """`x_matrix.served` of a registry reference (G1, ciclo 9)."""
        self._served = dict(info) if info else None

    def ab(self, route_name: str, arm: str) -> None:
        """The A/B route and the arm that took the call (G1, ciclo 11)."""
        self._ab = (route_name, arm)

    def cache(self, status: str, similarity: float | None = None) -> None:
        self._cache = status
        self._cache_similarity = similarity

    def finish(
        self,
        *,
        output_text: str | None = None,
        output_tool_calls: list[dict[str, Any]] | None = None,
        ttft_ms: float | None = None,
        error_status: int | None = None,
        error_message: str | None = None,
    ) -> None:
        """Queue the span. Never raises and never waits: tracing must not change or slow the answer."""
        if self._finished:
            return
        self._finished = True
        try:
            pending = self._pending(output_text, output_tool_calls or [], ttft_ms, error_status, error_message)
        except Exception:
            logger.exception("gateway trace: could not capture the span of a call")
            return
        self.tracer.offer(pending)

    def _pending(
        self,
        output_text: str | None,
        output_tool_calls: list[dict[str, Any]],
        ttft_ms: float | None,
        error_status: int | None,
        error_message: str | None,
    ) -> _Pending:
        log = self._log or {}
        end_ns = self.start_ns + max(int((time.monotonic() - self._t0) * 1e9), 0)
        status = str(log.get("status") or ("ERROR" if error_status else "UNKNOWN"))
        provider = str(log.get("provider") or "none")
        served_model = str(log.get("model") or self.requested_model)
        error = log.get("error_sanitized") or error_message
        is_error = bool(error_status) or status in ("ERROR", "CANCELLED")
        attrs: dict[str, Any] = {
            "openinference.span.kind": "LLM",
            "llm.model_name": served_model,
            "llm.provider": provider,
            "llm.token_count.prompt": int(log.get("prompt_tokens") or 0),
            "llm.token_count.completion": int(log.get("completion_tokens") or 0),
            "llm.token_count.total": int(log.get("total_tokens") or 0),
            "llm.invocation_parameters": json.dumps(self._invocation_parameters(), default=str),
            "matrix.gateway.route": self.route,
            "matrix.gateway.requested_model": self.requested_model,
            "matrix.gateway.status": status,
            "matrix.gateway.stream": self.stream,
            "matrix.gateway.trace_mode": self.mode,
            "matrix.gateway.latency_ms": round(float(log.get("latency_ms") or (end_ns - self.start_ns) / 1e6), 3),
            "matrix.gateway.simulated": bool(log.get("simulated", False)),
        }
        if log.get("log_id"):
            attrs["matrix.gateway.request_id"] = log["log_id"]
        if self._cache is not None:
            attrs["matrix.gateway.cache"] = self._cache
            if self._cache_similarity is not None:
                attrs["matrix.gateway.cache_similarity"] = self._cache_similarity
        if error_status:
            attrs["http.status_code"] = int(error_status)
        if self.virtual_key is not None:
            attrs["matrix.gateway.virtual_key_id"], attrs["matrix.gateway.virtual_key_prefix"] = self.virtual_key
        if self._served is not None:
            for key in ("ref", "model_name", "version", "alias", "model"):
                if self._served.get(key) is not None:
                    attrs[f"matrix.gateway.served.{key}"] = self._served[key]
        if self._ab is not None:  # not `matrix.gateway.route`, which is the HTTP path
            attrs["matrix.gateway.route_name"], attrs["matrix.gateway.route_arm"] = self._ab
        if ttft_ms is not None:
            attrs["llm.ttft_ms"] = round(float(ttft_ms), 3)
        content = self.mode == "full"
        # A provider's error can quote the prompt: a key that keeps no content keeps no error text either.
        error_text = str(error)[:_MAX_ERROR_CHARS] if content else ERROR_TEXT_NOT_KEPT
        return _Pending(
            project_id=self.project_id,
            trace_id=self.trace_id,
            span_id=self.span_id,
            parent_span_id=self.parent.span_id if self.parent is not None else None,
            start_ns=self.start_ns,
            end_ns=end_ns,
            mode=self.mode,
            attributes=attrs,
            messages=list(self.messages) if content else [],
            output_text=output_text if content else None,
            output_tool_calls=list(output_tool_calls) if content else [],
            ttft_ms=ttft_ms,
            error=error_text if (is_error and error) else None,
            attempts=[a if content else (*a[:3], ERROR_TEXT_NOT_KEPT) for a in self._attempts],
            cost_usd=0.0 if provider in FREE_PROVIDERS else max(float(log.get("cost_usd") or 0.0), 0.0),
            free=provider in FREE_PROVIDERS,
        )

    def _invocation_parameters(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        others: list[str] = []
        for key, value in self.params.items():
            if value is None:
                continue
            if key in _SCALAR_PARAMS and isinstance(value, (int, float, bool)):
                out[key] = value
            else:
                others.append(str(key)[:64])
        if others:
            out["other_params"] = sorted(others)[:32]
        return out


# --------------------------------------------------------------------------- building the span


def _redacted(text: Any) -> str:
    return redact_sensitive(clean_model_text(text if isinstance(text, str) else json.dumps(text, default=str)))


def _content_text(content: Any) -> tuple[str, int]:
    """Text of an OpenAI message `content` (string or list of parts) and how many non-text parts it had."""
    if content is None:
        return "", 0
    if isinstance(content, str):
        return content, 0
    if isinstance(content, list):
        texts: list[str] = []
        other = 0
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str):
                texts.append(part["text"])
            else:
                other += 1  # images and audio are not copied (data URIs are large): counted only
        return "\n".join(texts), other
    return json.dumps(content, default=str), 0


def _message_attributes(prefix: str, index: int, message: dict[str, Any]) -> tuple[dict[str, Any], int]:
    text, other = _content_text(message.get("content"))
    base = f"{prefix}.{index}.message"
    attrs: dict[str, Any] = {f"{base}.role": str(message.get("role") or ""), f"{base}.content": _redacted(text)}
    for j, call in enumerate(message.get("tool_calls") or []):
        function = (call or {}).get("function") or {}
        attrs[f"{base}.tool_calls.{j}.tool_call.function.name"] = _redacted(function.get("name") or "")
        attrs[f"{base}.tool_calls.{j}.tool_call.function.arguments"] = _redacted(function.get("arguments") or "")
    return attrs, other


def build_span(pending: _Pending, max_chars: int) -> Span:
    """The MATRIX `Span` of a gateway call, through the same OpenInference normalization as `POST /v1/traces`."""
    attrs = dict(pending.attributes)
    for key in ("llm.model_name", "matrix.gateway.requested_model"):  # the caller's text, whatever the model field held
        attrs[key] = _redacted(attrs[key])
    media_skipped = 0
    for i, message in enumerate(pending.messages):
        if isinstance(message, dict):
            extra, other = _message_attributes("llm.input_messages", i, message)
            attrs.update(extra)
            media_skipped += other
    if media_skipped:
        attrs["matrix.gateway.media_parts_not_copied"] = media_skipped
    if pending.output_text is not None:
        attrs["output.value"] = _redacted(pending.output_text)
        attrs["output.mime_type"] = "text/plain"
    if pending.output_tool_calls:
        extra, _ = _message_attributes(
            "llm.output_messages", 0, {"role": "assistant", "content": pending.output_text or "",
                                       "tool_calls": pending.output_tool_calls}
        )
        attrs.update(extra)
    events = [
        RawEvent(
            name="gateway.attempt_error",
            time_unix_nano=at,
            attributes={"llm.provider": provider, "llm.model_name": model, "exception.message": error},
        )
        for at, provider, model, error in pending.attempts
    ]
    if pending.ttft_ms is not None:
        events.append(RawEvent(name="first_token", time_unix_nano=pending.start_ns + int(pending.ttft_ms * 1e6)))
    raw = RawSpan(
        trace_id=pending.trace_id,
        span_id=pending.span_id,
        parent_span_id=pending.parent_span_id,
        name=SPAN_NAME,
        kind=3,  # SPAN_KIND_CLIENT: the gateway calls a model on behalf of the caller
        start_time_unix_nano=pending.start_ns,
        end_time_unix_nano=max(pending.end_ns, pending.start_ns),
        attributes=attrs,
        events=events,
        status_code=2 if pending.error is not None or attrs.get("matrix.gateway.status") in ("ERROR", "CANCELLED")
        else 1,
        status_message=pending.error,
        scope_name=SCOPE_NAME,
    )
    span = normalize(raw, pending.project_id, max_chars)
    # The gateway already knows what the call cost (its billing model, zero when local, simulated or cached).
    span_attrs = dict(span.attributes)
    if pending.free:
        span_attrs.pop(UNKNOWN_MODEL_KEY, None)
    return span.model_copy(update={"cost_usd": pending.cost_usd, "attributes": span_attrs})


# --------------------------------------------------------------------------- writer


class GatewayTracer:
    """Builds `CallTrace`s and writes their spans from a background thread.

    `store` is the span store (`insert(spans)`); `on_written(project_id, spans)` runs after a successful write (the
    ingestion hooks). `max_pending` bounds the memory: past it, new spans are dropped and counted."""

    def __init__(
        self,
        store: Any,
        *,
        on_written: Callable[[str, list[Span]], None] | None = None,
        max_chars: int = 100_000,
        max_pending: int = 10_000,
        flush_spans: int = 200,
        flush_interval: float = 0.25,
        retry_delay: float = 0.5,
    ) -> None:
        self.store = store
        self.on_written = on_written
        self.max_chars = max_chars
        self.max_pending = max(1, int(max_pending))
        self.flush_spans = max(1, int(flush_spans))
        self.flush_interval = max(0.01, float(flush_interval))
        self.retry_delay = max(0.0, float(retry_delay))
        self._cond = threading.Condition()
        self._pending: deque[_Pending] = deque()
        self._writing = 0
        self._closing = False
        self._thread: threading.Thread | None = None
        self.written = 0
        self.dropped = 0

    # ---- request side

    def begin(
        self,
        *,
        project_id: str,
        route: str,
        model: str,
        messages: list[dict[str, Any]],
        params: dict[str, Any],
        stream: bool,
        parent: TraceParent | None,
        virtual_key: Any = None,
    ) -> CallTrace | None:
        """The trace of one call, or None when its virtual key turned tracing off."""
        mode = normalize_trace_mode(getattr(virtual_key, "trace_mode", None))
        if mode == "off":
            return None
        return CallTrace(
            tracer=self,
            project_id=project_id,
            route=route,
            requested_model=model,
            mode=mode,
            messages=messages,
            params=params,
            stream=stream,
            parent=parent,
            virtual_key=(virtual_key.id, virtual_key.prefix) if virtual_key is not None else None,
        )

    def offer(self, pending: _Pending) -> None:
        with self._cond:
            if self._closing or len(self._pending) + self._writing >= self.max_pending:
                self.dropped += 1
                metrics.record_gateway_trace_spans("dropped")
                return
            self._pending.append(pending)
            self._ensure_thread()
            if len(self._pending) == 1 or len(self._pending) >= self.flush_spans:
                self._cond.notify_all()

    # ---- lifecycle

    def _ensure_thread(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, name="gateway-trace-writer", daemon=True)
            self._thread.start()

    def drain(self, timeout: float = 5.0) -> bool:
        """Wait until every queued span was written or dropped (tests, shutdown). True when empty in time."""
        deadline = time.monotonic() + max(timeout, 0.0)
        with self._cond:
            self._cond.notify_all()
            while self._pending or self._writing:
                left = deadline - time.monotonic()
                if left <= 0:
                    return False
                self._cond.wait(min(left, 0.05))
        return True

    def close(self, timeout: float = 5.0) -> int:
        """Stop taking spans, write what is queued for up to `timeout` s; returns the spans left unwritten."""
        self.drain(timeout)
        with self._cond:
            self._closing = True
            left = len(self._pending)
            self._pending.clear()
            self._cond.notify_all()
        if left:
            self.dropped += left
            metrics.record_gateway_trace_spans("dropped", left)
        return left

    # ---- writer thread

    def _run(self) -> None:
        while True:
            with self._cond:
                while not self._pending and not self._closing:
                    self._cond.wait()
                if self._closing and not self._pending:
                    return
                if len(self._pending) < self.flush_spans and not self._closing:
                    self._cond.wait(self.flush_interval)
                batch = [self._pending.popleft() for _ in range(min(len(self._pending), self.flush_spans))]
                self._writing = len(batch)
            try:
                self._write(batch)
            except Exception:
                logger.exception("gateway trace: unexpected writer failure")
            finally:
                with self._cond:
                    self._writing = 0
                    self._cond.notify_all()

    def _write(self, batch: Iterable[_Pending]) -> None:
        spans: list[Span] = []
        for pending in batch:
            try:
                spans.append(build_span(pending, self.max_chars))
            except Exception as exc:  # noqa: BLE001 - one bad span is dropped, never the batch
                self.dropped += 1
                metrics.record_gateway_trace_spans("dropped")
                logger.error("gateway trace: span build failed: %s", type(exc).__name__)
        if not spans:
            return
        for attempt in range(2):
            try:
                self.store.insert(spans)
                break
            except Exception as exc:  # noqa: BLE001 - retried once, then dropped
                if attempt == 0:
                    time.sleep(self.retry_delay)
                    continue
                self.dropped += len(spans)
                metrics.record_gateway_trace_spans("dropped", len(spans))
                logger.error("gateway trace: span store insert failed: %s", type(exc).__name__)
                return
        self.written += len(spans)
        metrics.record_gateway_trace_spans("written", len(spans))
        if self.on_written is None:
            return
        by_project: dict[str, list[Span]] = {}
        for span in spans:
            by_project.setdefault(span.project_id, []).append(span)
        for project_id, project_spans in by_project.items():
            try:
                self.on_written(project_id, project_spans)
            except Exception as exc:  # noqa: BLE001 - hooks never break tracing
                logger.error("gateway trace: ingestion hooks failed: %s", type(exc).__name__)


__all__ = [
    "DEFAULT_TRACE_MODE",
    "TRACE_MODES",
    "CallTrace",
    "GatewayTracer",
    "TraceMode",
    "TraceParent",
    "build_span",
    "normalize_trace_mode",
    "parse_traceparent",
]
