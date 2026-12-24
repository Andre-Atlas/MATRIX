"""In-container entry point of the Inspect AI sandbox engine (ADR-016, L4).

This file is NOT imported by the server. The server reads it as text and runs it with
`python -I -c <source>` inside the hardened sandbox container (`--network none`, read-only rootfs,
uid 65534), so it may only use the standard library plus what the sandbox image ships
(`inspect_ai`, `openai`, `regex`).

Protocol (JSON Lines):
- stdin, first line: the job spec `{"t": "spec", ...}` written by the server.
- stdout: frames to the server: `req` (a model call to relay), `sample` (one scored sample) and
  `done` (end of the evaluation). Nothing else is ever written to the real stdout: fd 1 is
  redirected to stderr before Inspect is imported, so stray prints cannot corrupt the protocol.
- stdin, after the spec: `res` frames answering `req` frames, matched by `id`.

The container has no network. Inspect's OpenAI-compatible client talks to a tiny HTTP server on
the container's loopback, which turns each call into a `req` frame; the server forwards it to the
operator's local model through `egress.local_model_client(purpose="model")` and writes back `res`.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

MAX_SPEC_BYTES = 4 * 1024 * 1024
MAX_REQUEST_BYTES = 1024 * 1024
MAX_TEXT_CHARS = 16_000
MAX_MESSAGE_CHARS = 4_000
MAX_MESSAGES = 50
MAX_EVENTS = 100  # model and tool events copied per sample (I1, AND-123): the transcript becomes a trace
MAX_EVENT_CHARS = 2_000
RELAY_WAIT_SECONDS = 300.0

# --- protocol channel: keep the real stdout for frames only -----------------------------------

_PROTO_FD = os.dup(1)
os.dup2(2, 1)
_proto = os.fdopen(_PROTO_FD, "wb", buffering=0)
_proto_lock = threading.Lock()


def emit(frame: dict[str, Any]) -> None:
    line = json.dumps(frame, ensure_ascii=False, default=str).encode("utf-8") + b"\n"
    with _proto_lock:
        _proto.write(line)


def _cut(value: Any, limit: int) -> str:
    text = value if isinstance(value, str) else ("" if value is None else str(value))
    return text if len(text) <= limit else text[:limit] + "…[truncated]"


# --- relay: loopback HTTP server -> `req` frames -> `res` frames ----------------------------------

_pending: dict[int, dict[str, Any]] = {}
_pending_lock = threading.Lock()
_next_id = [0]


def _stdin_reader() -> None:
    for raw in sys.stdin.buffer:
        try:
            frame = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(frame, dict) or frame.get("t") != "res":
            continue
        with _pending_lock:
            slot = _pending.get(frame.get("id"))
        if slot is not None:
            slot["res"] = frame
            slot["event"].set()
    # stdin closed: the server finished with us or is gone (the `docker run` client closes it when it
    # dies). Either way nobody reads our frames any more, so exit instead of running on as an orphan.
    with _pending_lock:
        for slot in _pending.values():
            slot["event"].set()
    sys.stderr.flush()
    os._exit(125)


def _start_watchdog(spec: dict[str, Any]) -> None:
    """Last line of defence when the server cannot kill us (it crashed): exit on our own clock."""
    seconds = spec.get("watchdog_seconds")
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not 1 <= seconds <= 7200:
        return
    timer = threading.Timer(float(seconds), lambda: os._exit(124))
    timer.daemon = True
    timer.start()


class _RelayHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args: Any) -> None:  # silence the default access log
        return

    def _relay(self, method: str) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        if length < 0 or length > MAX_REQUEST_BYTES:
            self._reply(413, json.dumps({"error": {"message": "request too large"}}))
            return
        body = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        with _pending_lock:
            _next_id[0] += 1
            rid = _next_id[0]
            slot = {"event": threading.Event(), "res": None}
            _pending[rid] = slot
        emit({"t": "req", "id": rid, "method": method, "path": self.path, "body": body})
        slot["event"].wait(RELAY_WAIT_SECONDS)
        with _pending_lock:
            _pending.pop(rid, None)
        res = slot["res"]
        if res is None:
            self._reply(504, json.dumps({"error": {"message": "model relay did not answer"}}))
            return
        self._reply(int(res.get("status") or 502), str(res.get("body") or ""))

    def _reply(self, status: int, body: str) -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        self._relay("GET")

    def do_POST(self) -> None:
        self._relay("POST")


def start_relay() -> str:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _RelayHandler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}/v1"


# --- Inspect task ----------------------------------------------------------------------------------


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(getattr(c, "text", "") or "" for c in content)
    return "" if content is None else str(content)


def build_scorer(spec: dict[str, Any]):
    from inspect_ai.scorer import (
        CORRECT,
        INCORRECT,
        Score,
        Target,
        accuracy,
        exact,
        includes,
        match,
        model_graded_qa,
        scorer,
        stderr,
    )
    from inspect_ai.solver import TaskState

    cfg = spec.get("scorer") or {}
    name = cfg.get("name") or "includes"
    if name == "includes":
        return includes()
    if name == "match":
        return match()
    if name == "exact":
        return exact()
    if name == "llm_judge":
        return model_graded_qa(instructions=cfg.get("rubric") or None)
    if name == "regex":
        import regex  # ships in the sandbox image; supports a per-call timeout (ReDoS guard)

        compiled = regex.compile(cfg["pattern"])
        timeout = float(cfg.get("timeout_seconds") or 1.0)

        @scorer(metrics=[accuracy(), stderr()])
        def regex_scorer():
            async def score(state: TaskState, target: Target) -> Score:
                answer = state.output.completion or ""
                try:
                    matched = compiled.search(answer[:MAX_TEXT_CHARS], timeout=timeout) is not None
                except TimeoutError:
                    return Score(value=INCORRECT, answer=_cut(answer, 200), explanation="regex timed out")
                return Score(value=CORRECT if matched else INCORRECT, answer=_cut(answer, 200))

            return score

        return regex_scorer()
    raise ValueError(f"unsupported scorer for the inspect engine: {name}")


def _epoch(value: Any) -> float | None:
    try:
        return float(value.timestamp()) if value is not None else None
    except Exception:  # noqa: BLE001 - a missing or odd timestamp only loses timing, never the sample
        return None


def _events(sample: Any) -> list[dict[str, Any]]:
    """Model calls and tool calls of a sample, with wall-clock times, for the MATRIX trace (I1, AND-123)."""
    out: list[dict[str, Any]] = []
    for ev in getattr(sample, "events", None) or []:
        if len(out) >= MAX_EVENTS:
            break
        kind = getattr(ev, "event", None)
        if kind == "model":
            output = getattr(ev, "output", None)
            usage = getattr(output, "usage", None)
            calls: list[dict[str, str]] = []
            for choice in (getattr(output, "choices", None) or [])[:1]:
                msg = getattr(choice, "message", None)
                for call in (getattr(msg, "tool_calls", None) or [])[:8]:
                    calls.append(
                        {
                            "name": _cut(getattr(call, "function", ""), 200),
                            "arguments": _cut(json.dumps(getattr(call, "arguments", {}), default=str), 1000),
                        }
                    )
            err = getattr(ev, "error", None)
            out.append(
                {
                    "t": "model",
                    "start": _epoch(getattr(ev, "timestamp", None)),
                    "end": _epoch(getattr(ev, "completed", None)),
                    "model": _cut(getattr(ev, "model", ""), 200),
                    "input_tokens": int(getattr(usage, "input_tokens", 0) or 0),
                    "output_tokens": int(getattr(usage, "output_tokens", 0) or 0),
                    "output": _cut(getattr(output, "completion", "") if output else "", MAX_EVENT_CHARS),
                    "tool_calls": calls,
                    "error": _cut(err, 500) if err else None,
                }
            )
        elif kind == "tool":
            err = getattr(ev, "error", None)
            out.append(
                {
                    "t": "tool",
                    "start": _epoch(getattr(ev, "timestamp", None)),
                    "end": _epoch(getattr(ev, "completed", None)),
                    "function": _cut(getattr(ev, "function", ""), 200),
                    "arguments": _cut(json.dumps(getattr(ev, "arguments", {}), default=str), 1000),
                    "result": _cut(_text(getattr(ev, "result", "")), MAX_EVENT_CHARS),
                    "error": _cut(getattr(err, "message", err), 500) if err else None,
                }
            )
    return out


def run(spec: dict[str, Any], base_url: str) -> int:
    import inspect_ai
    from inspect_ai import Task, eval
    from inspect_ai.dataset import MemoryDataset, Sample
    from inspect_ai.model import GenerateConfig, get_model
    from inspect_ai.scorer import value_to_float
    from inspect_ai.solver import generate, system_message

    samples = [
        Sample(id=s["id"], input=s["input"], target=s.get("target") or "")
        for s in spec["samples"]
    ]
    solver = [generate()]
    if spec.get("system_message"):
        solver = [system_message(spec["system_message"]), generate()]

    gen = spec.get("generate") or {}
    config = GenerateConfig(
        max_tokens=int(gen.get("max_tokens") or 256),
        temperature=float(gen.get("temperature") if gen.get("temperature") is not None else 0.0),
        seed=gen.get("seed"),
        max_retries=1,
        timeout=int(spec.get("model_call_timeout") or 120),
    )
    model = get_model(
        f"openai-api/matrix/{spec['model']}",
        config=config,
        base_url=base_url,
        api_key="matrix-sandbox-relay",  # not a secret: the relay ignores it
        stream=False,
        responses_api=False,
    )
    task = Task(
        dataset=MemoryDataset(samples, name=_cut(spec.get("name") or "matrix", 80)),
        solver=solver,
        scorer=build_scorer(spec),
        name="matrix_sandbox",
    )
    limits = spec.get("limits") or {}
    logs = eval(
        task,
        model=model,
        display="none",
        log_dir="/tmp/inspect-logs",
        log_format="json",
        max_samples=1,
        max_connections=1,
        max_tasks=1,
        fail_on_error=False,
        time_limit=int(limits.get("time_limit") or 0) or None,
        message_limit=int(limits.get("message_limit") or 0) or None,
        token_limit=int(limits.get("token_limit") or 0) or None,
        score_display=False,
    )
    to_float = value_to_float()
    log = logs[0]
    for s in log.samples or []:
        score_frame: dict[str, Any] = {}
        if s.scores:
            first = next(iter(s.scores.values()))
            score_frame = {
                "value": to_float(first.value),
                "raw": _cut(first.value, 64),
                "answer": _cut(first.answer, 2000),
                "explanation": _cut(first.explanation, 2000),
            }
        usage = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
        for u in (s.model_usage or {}).values():
            usage["input_tokens"] += int(u.input_tokens or 0)
            usage["output_tokens"] += int(u.output_tokens or 0)
            usage["total_tokens"] += int(u.total_tokens or 0)
        messages = [
            {"role": m.role, "content": _cut(_text(m.content), MAX_MESSAGE_CHARS)}
            for m in (s.messages or [])[:MAX_MESSAGES]
        ]
        emit(
            {
                "t": "sample",
                "id": s.id,
                "epoch": s.epoch,
                "input": _cut(_text(s.input), MAX_TEXT_CHARS),
                "target": _cut(s.target if isinstance(s.target, str) else json.dumps(s.target), 2000),
                "completion": _cut(s.output.completion if s.output else "", MAX_TEXT_CHARS),
                "messages": messages,
                "score": score_frame,
                "usage": usage,
                "error": _cut(s.error.message, 2000) if s.error else None,
                "limit": _cut(getattr(s.limit, "type", None), 64) if s.limit else None,
                "total_time": s.total_time,
                "events": _events(s),
            }
        )
    metrics: dict[str, Any] = {}
    if log.results and log.results.scores:
        for es in log.results.scores:
            for mname, metric in es.metrics.items():
                metrics[f"{es.name}/{mname}"] = metric.value
    emit(
        {
            "t": "done",
            "inspect_version": inspect_ai.__version__,
            "status": log.status,
            "error": _cut(log.error.message, 2000) if log.error else None,
            "metrics": metrics,
            "samples": len(log.samples or []),
        }
    )
    return 0 if log.status == "success" else 1


def main() -> int:
    raw = sys.stdin.buffer.readline(MAX_SPEC_BYTES)
    try:
        spec = json.loads(raw)
        if not isinstance(spec, dict) or spec.get("t") != "spec":
            raise ValueError("first stdin line must be the spec frame")
    except ValueError as exc:
        emit({"t": "done", "status": "error", "error": f"invalid spec: {exc}"})
        return 2
    _start_watchdog(spec)
    threading.Thread(target=_stdin_reader, daemon=True).start()
    base_url = start_relay()
    try:
        return run(spec, base_url)
    except BaseException as exc:  # noqa: BLE001 - report every failure as a frame
        traceback.print_exc(file=sys.stderr)
        emit({"t": "done", "status": "error", "error": _cut(f"{type(exc).__name__}: {exc}", 2000)})
        return 1


if __name__ == "__main__":
    code = main()
    # Exit without interpreter shutdown: the stdin reader thread may still block on a read, and a
    # normal shutdown aborts on the stdin lock. Every frame is already written (unbuffered fd).
    sys.stderr.flush()
    os._exit(code)
