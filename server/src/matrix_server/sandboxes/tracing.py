"""Sandbox transcript recorded as a MATRIX trace (I1, ciclo 10, AND-123).

Before I1 the transcript of a sandbox sample lived only in `SandboxTaskTranscript`: nothing showed up in the trace
inspector. Now each sample also becomes one trace in the project of the run, through the same span store and the same
OpenInference normalization as `POST /v1/traces`:

- root span `AGENT` (`sandbox.sample <task_key>`): the prompt, the final answer, status, score and the run id;
- one `LLM` span per model call (model, tokens, messages) and one `TOOL` span per tool call, with their own times;
- a closing `EVALUATOR` span with the scorer result (value, answer, explanation).

Samples of the `docker` and `fake` backends have steps instead of model events: each step becomes a `TOOL` span laid out
one after the other. A `fake` run (`is_fake_backend_allowed`, CI and dev only) is labeled: `matrix.simulated=true`,
provider `simulated` and `(simulated)` in the root name.

Size limits follow the transcript's own (`MAX_*_CHARS`); text goes through the redaction already used for stored model
text. The link back is `trace_id` inside `scorer_details` (no schema change), also returned by the sandbox API.

Writing is best effort: `record_sample_trace` never raises. A failed write leaves the run and the transcript untouched
(no `trace_id`), is logged by exception type only and counted in `matrix_sandbox_trace_spans_total{outcome="dropped"}`.
"""

from __future__ import annotations

import json
import logging
import math
import secrets
import time
from collections.abc import Callable
from typing import Any

from matrix_server import metrics
from matrix_server.domain.spans import Span
from matrix_server.ingest.openinference import UNKNOWN_MODEL_KEY, normalize
from matrix_server.ingest.otlp import RawEvent, RawSpan
from matrix_server.safety.evaluator import clean_model_text, redact_sensitive

logger = logging.getLogger(__name__)

SCOPE_NAME = "matrix.sandbox"
MAX_INPUT_CHARS = 16_000  # the transcript's own limits (inspect_entry.MAX_TEXT_CHARS / MAX_MESSAGE_CHARS)
MAX_MESSAGE_CHARS = 4_000
MAX_EVENT_CHARS = 2_000
MAX_SPANS_PER_SAMPLE = 400
_FREE_PROVIDERS = {"ollama", "simulated", "sandbox"}


def _redacted(value: Any, limit: int) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    return redact_sensitive(clean_model_text(text))[:limit]


def _int(value: Any) -> int:
    return int(value) if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 2**31 else 0


def _num(value: Any) -> float:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else 0.0


def _nanos(seconds: float) -> int:
    return max(0, int(seconds * 1e9))


def _trace_id() -> str:
    return secrets.token_hex(16)


def _span_id() -> str:
    return secrets.token_hex(8)


class _Builder:
    def __init__(self, trace_id: str, parent: str | None) -> None:
        self.trace_id = trace_id
        self.root_id = parent
        self.raws: list[RawSpan] = []

    def add(
        self,
        name: str,
        start: float,
        end: float,
        attrs: dict[str, Any],
        *,
        parent: str | None,
        error: str | None = None,
        events: list[RawEvent] | None = None,
        span_id: str | None = None,
    ) -> str:
        sid = span_id or _span_id()
        self.raws.append(
            RawSpan(
                trace_id=self.trace_id,
                span_id=sid,
                parent_span_id=parent,
                name=name,
                kind=1,  # SPAN_KIND_INTERNAL: the sandbox runs inside MATRIX
                start_time_unix_nano=_nanos(start),
                end_time_unix_nano=max(_nanos(end), _nanos(start)),
                attributes=attrs,
                events=events or [],
                status_code=2 if error else 1,
                status_message=error,
                scope_name=SCOPE_NAME,
            )
        )
        return sid


def _messages_attrs(prefix: str, rows: list[tuple[str, str]]) -> dict[str, Any]:
    attrs: dict[str, Any] = {}
    for i, (role, content) in enumerate(rows):
        attrs[f"{prefix}.{i}.message.role"] = role
        attrs[f"{prefix}.{i}.message.content"] = content
    return attrs


def build_sample_spans(
    *,
    project_id: str,
    run_id: str,
    backend: str,
    task_key: str,
    status: str,
    simulated: bool,
    score: float,
    scorer_details: dict[str, Any],
    steps: list[dict[str, Any]],
    events: list[dict[str, Any]] | None,
    duration_ms: float,
    input_tokens: int,
    output_tokens: int,
    error: str | None,
    model: str | None,
    max_chars: int,
    finished_at: float | None = None,
) -> tuple[str, list[Span]]:
    """The trace of one sample: `(trace_id, spans)`; the root is the first span."""
    end = finished_at if finished_at is not None else time.time()
    duration = max(0.0, duration_ms) / 1000.0
    provider = "simulated" if simulated else ("ollama" if backend == "inspect" else "sandbox")
    trace_id = _trace_id()
    b = _Builder(trace_id, None)
    root_id = _span_id()

    common = {
        "matrix.sandbox.run_id": run_id,
        "matrix.sandbox.task_key": task_key,
        "matrix.sandbox.backend": backend,
    }
    if simulated:
        common["matrix.simulated"] = True

    timed = [
        e for e in (events or [])
        if isinstance(e, dict) and isinstance(e.get("start"), (int, float)) and not isinstance(e.get("start"), bool)
        and math.isfinite(e["start"]) and 0 < e["start"] < 7_258_118_400
    ]
    timed = timed[: MAX_SPANS_PER_SAMPLE - 2]
    start = min([e["start"] for e in timed] + [end - duration]) if timed or duration else end
    start = min(start, end)

    body_cursor = start
    if timed:
        for e in timed:
            e_start = float(e["start"])
            e_end = float(e["end"]) if isinstance(e.get("end"), (int, float)) and 0 < e["end"] < 7_258_118_400 else e_start
            e_error = e.get("error") if isinstance(e.get("error"), str) and e.get("error") else None
            if e.get("t") == "model":
                attrs: dict[str, Any] = {
                    **common,
                    "openinference.span.kind": "LLM",
                    "llm.model_name": model or e.get("model") or "",  # Inspect names it `openai-api/matrix/<model>`
                    "matrix.sandbox.inspect_model": str(e.get("model") or "")[:200],
                    "llm.provider": provider,
                    "llm.token_count.prompt": _int(e.get("input_tokens")),
                    "llm.token_count.completion": _int(e.get("output_tokens")),
                    "output.value": _redacted(e.get("output") or "", MAX_EVENT_CHARS),
                    "output.mime_type": "text/plain",
                }
                calls = e.get("tool_calls") if isinstance(e.get("tool_calls"), list) else []
                for j, call in enumerate(calls[:8]):
                    if isinstance(call, dict):
                        base = f"llm.output_messages.0.message.tool_calls.{j}.tool_call.function"
                        attrs[f"{base}.name"] = str(call.get("name") or "")[:200]
                        attrs[f"{base}.arguments"] = _redacted(call.get("arguments") or "", 1000)
                if calls:
                    attrs["llm.output_messages.0.message.role"] = "assistant"
                b.add("llm.generate", e_start, e_end, attrs, parent=root_id, error=e_error)
            elif e.get("t") == "tool":
                name = str(e.get("function") or "tool")[:200]
                attrs = {
                    **common,
                    "openinference.span.kind": "TOOL",
                    "tool.name": name,
                    "tool.parameters": _redacted(e.get("arguments") or "{}", 1000),
                    "input.value": _redacted(e.get("arguments") or "{}", 1000),
                    "output.value": _redacted(e.get("result") or "", MAX_EVENT_CHARS),
                }
                b.add(f"tool.{name}", e_start, e_end, attrs, parent=root_id, error=e_error)
            body_cursor = max(body_cursor, e_end)
    elif steps and backend != "inspect":
        cursor = start
        for step in steps[: MAX_SPANS_PER_SAMPLE - 2]:
            if not isinstance(step, dict):
                continue
            d = max(0.0, _num(step.get("duration_ms"))) / 1000.0
            name = str(step.get("tool_name") or "step")[:200]
            exit_code = step.get("exit_code")
            step_error = (
                f"exit code {exit_code}: {step.get('stderr') or ''}"[:500] if exit_code not in (0, None) else None
            )
            attrs = {
                **common,
                "openinference.span.kind": "TOOL",
                "tool.name": name,
                "tool.parameters": _redacted(step.get("tool_args") or {}, 1000),
                "input.value": _redacted(step.get("tool_args") or {}, 1000),
                "output.value": _redacted(step.get("stdout") or "", MAX_EVENT_CHARS),
                "matrix.sandbox.step": step.get("step"),
                "matrix.sandbox.exit_code": exit_code,
                "llm.token_count.prompt": _int(step.get("input_tokens")),
                "llm.token_count.completion": _int(step.get("output_tokens")),
            }
            if step.get("thought"):
                attrs["matrix.sandbox.thought"] = _redacted(step["thought"], 500)
            b.add(f"tool.{name}", cursor, cursor + d, attrs, parent=root_id, error=step_error)
            cursor += d
        body_cursor = max(body_cursor, cursor)
    elif backend == "inspect":
        # An older frame without events: one LLM span for the whole sample, with the stored messages.
        rows = [
            (str(s.get("role") or ""), _redacted(s.get("content") or "", MAX_MESSAGE_CHARS))
            for s in steps
            if isinstance(s, dict) and s.get("kind") == "message"
        ]
        attrs = {
            **common,
            "openinference.span.kind": "LLM",
            "llm.model_name": model or "",
            "llm.provider": provider,
            "llm.token_count.prompt": _int(input_tokens),
            "llm.token_count.completion": _int(output_tokens),
            **_messages_attrs("llm.input_messages", [r for r in rows if r[0] != "assistant"]),
            **_messages_attrs("llm.output_messages", [r for r in rows if r[0] == "assistant"]),
        }
        b.add("llm.generate", start, max(start, end), attrs, parent=root_id)
        body_cursor = end

    # Scorer result: a short span right after the last event.
    s_start = min(max(body_cursor, start), end)
    scorer_name = str(scorer_details.get("scorer") or scorer_details.get("type") or "scorer")[:100]
    scorer_attrs: dict[str, Any] = {
        **common,
        "openinference.span.kind": "EVALUATOR",
        "matrix.sandbox.score": _num(score),
        "matrix.sandbox.scorer": scorer_name,
        "output.value": _redacted(
            {k: scorer_details.get(k) for k in ("value", "answer", "explanation", "raw") if k in scorer_details},
            MAX_EVENT_CHARS,
        ),
    }
    if scorer_details.get("invalid_score"):
        scorer_attrs["matrix.sandbox.invalid_score"] = True
    b.add(f"scorer.{scorer_name}", s_start, end, scorer_attrs, parent=root_id,
          error="invalid score" if scorer_details.get("invalid_score") else None)

    root_input = scorer_details.get("input")
    root_output = scorer_details.get("completion")
    root_attrs: dict[str, Any] = {
        **common,
        "openinference.span.kind": "AGENT",
        "matrix.sandbox.status": status,
        "matrix.sandbox.score": _num(score),
        "matrix.sandbox.input_tokens": _int(input_tokens),
        "matrix.sandbox.output_tokens": _int(output_tokens),
        "llm.provider": provider,
    }
    if model:
        root_attrs["matrix.sandbox.model"] = model
    if root_input:
        root_attrs["input.value"] = _redacted(root_input, MAX_INPUT_CHARS)
    if root_output:
        root_attrs["output.value"] = _redacted(root_output, MAX_INPUT_CHARS)
    if scorer_details.get("limit"):
        root_attrs["matrix.sandbox.limit"] = str(scorer_details["limit"])[:64]
    name = f"sandbox.sample {task_key}"[:200] + (" (simulated)" if simulated else "")
    b.add(
        name,
        start,
        end,
        root_attrs,
        parent=None,
        error=(error or "sample failed") if status == "error" else None,
        span_id=root_id,
    )

    spans: list[Span] = []
    for raw in reversed(b.raws):  # root first, then the rest in time order
        sp = normalize(raw, project_id, max_chars)
        attrs = dict(sp.attributes)
        attrs.pop(UNKNOWN_MODEL_KEY, None)  # local or simulated model: free, not an "unknown price"
        spans.append(sp.model_copy(update={"cost_usd": 0.0, "attributes": attrs}))
    spans.sort(key=lambda s: (s.parent_span_id is not None, s.start_time))
    return trace_id, spans


def record_sample_trace(
    span_store: Any,
    on_written: Callable[[str, list[Span]], None] | None,
    **kwargs: Any,
) -> str | None:
    """Build and write the trace of one sample. Returns its `trace_id`, or None on any failure (never raises)."""
    if span_store is None:
        return None
    try:
        trace_id, spans = build_sample_spans(**kwargs)
    except Exception as exc:  # noqa: BLE001 - a trace is a mirror of the transcript, never a reason to fail the run
        logger.error("sandbox trace: span build failed: %s", type(exc).__name__)
        metrics.record_sandbox_trace_spans("dropped")
        return None
    for attempt in range(2):
        try:
            span_store.insert(spans)
            break
        except Exception as exc:  # noqa: BLE001
            if attempt == 0:
                time.sleep(0.2)
                continue
            logger.error("sandbox trace: span store insert failed: %s", type(exc).__name__)
            metrics.record_sandbox_trace_spans("dropped", len(spans))
            return None
    metrics.record_sandbox_trace_spans("written", len(spans))
    if on_written is not None:
        try:
            on_written(kwargs["project_id"], spans)
        except Exception as exc:  # noqa: BLE001 - hooks never break tracing
            logger.error("sandbox trace: ingestion hooks failed: %s", type(exc).__name__)
    return trace_id


__all__ = ["build_sample_spans", "record_sample_trace"]
