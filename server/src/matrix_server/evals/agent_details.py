"""What an experiment cell keeps of the agent, conversation and `dag` metrics' `details` (N2, cycle 10): fixed
shapes with bounded sizes, for the web. The judged rows (`statements`) are stored by `evals.runner`; this adds
their `turn` and the shapes only these metrics have (`calls`, `path`, `goal_source`)."""

from __future__ import annotations

import json
import math
from typing import Any

from matrix_server.storage.text import storable_text

__all__ = ["agent_details"]

MAX_STORED_CALLS = 100
MAX_STORED_STEPS = 50
MAX_ARGUMENTS_CHARS = 2_000
MAX_TEXT_CHARS = 1_000


def _text(value: Any, limit: int = MAX_TEXT_CHARS) -> str:
    return (storable_text(str(value or "")) or "")[:limit]


def _call(call: Any) -> dict[str, str] | None:
    """Arguments go as JSON text: storable whatever they hold, and cut without breaking the shape."""
    if not isinstance(call, dict):
        return None
    args = json.dumps(call.get("arguments"), ensure_ascii=False, sort_keys=True, default=str)
    return {"name": _text(call.get("name"), 200), "arguments": _text(args, MAX_ARGUMENTS_CHARS)}


def _call_row(row: dict[str, Any]) -> dict[str, Any]:
    out = {"status": _text(row.get("status"), 16), "expected": _call(row.get("expected")),
           "actual": _call(row.get("actual"))}
    if row.get("judge_text"):
        out["judge_text"] = _text(row["judge_text"])
    return out


def _step(step: dict[str, Any]) -> dict[str, Any]:
    result = step.get("result")
    out = {"node": _text(step.get("node"), 64), "type": _text(step.get("type"), 16),
           "result": result if isinstance(result, bool) else None}
    if step.get("judge_text"):
        out["judge_text"] = _text(step["judge_text"])
    return out


def agent_details(details: dict[str, Any], statements: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """The storable part of `details`. `statements` are the already stored judged rows, which get their `turn`."""
    out: dict[str, Any] = {}
    calls, path = details.get("calls"), details.get("path")
    if isinstance(calls, list):
        out["calls"] = [_call_row(r) for r in calls[:MAX_STORED_CALLS] if isinstance(r, dict)]
        out["mode"], out["arg_match"] = _text(details.get("mode"), 16), _text(details.get("arg_match"), 16)
        for key in ("precision", "recall"):
            value = details.get(key)
            if isinstance(value, float) and math.isfinite(value):
                out[key] = value
    if isinstance(path, list):
        out["path"] = [_step(s) for s in path[:MAX_STORED_STEPS] if isinstance(s, dict)]
    if details.get("goal_source") in ("reference", "inferred"):
        out["goal_source"] = details["goal_source"]
    if details.get("truncated") is True:
        out["truncated"] = True
    source = details.get("statements")
    for row, src in zip(statements or [], source if isinstance(source, list) else [], strict=False):
        if isinstance(src.get("turn"), int):
            row["turn"] = src["turn"]
    return out
