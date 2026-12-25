"""Server-sent events for the gateway (L2): upstream SSE parsing, the gateway stream lifecycle and a
`StreamingResponse` that notices a client disconnect and always closes the upstream.

Flow: `GatewayRouter.open_chat_stream` admits the request (rate limits, budget) and opens the
upstream stream of the first provider that answers 2xx (fallback happens only before the first
byte). The API returns `GatewaySSEResponse`, which relays each upstream chunk as `data: <json>`
(re-serialised, so the upstream can never inject SSE fields), then a final chunk with `usage` (the
provider's, or an estimate) and `x_matrix`, then `data: [DONE]`. A provider error after the first
byte becomes a `data: {"error": ...}` event and the stream ends without `[DONE]`.

The stream holds no DB connection: rate-limit reconciliation, the request log and the virtual-key
spend are written once, after the stream ends (normally, by error or because the client went away),
each in a short session of its own and under a shielded cancel scope so a disconnect cannot skip them.
"""

from __future__ import annotations

import contextlib
import json
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

import anyio
import httpx
from starlette.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from matrix_server.gateway.tokens import usage_or_estimate

SSE_DONE = b"data: [DONE]\n\n"
MAX_STREAM_BYTES = 20_000_000
MAX_LINE_BYTES = 1_000_000
MAX_STREAM_SECONDS = 1800.0  # hard cap for a stream whose upstream has no deadline of its own
MAX_TRACED_TOOL_CALLS = 64
STREAM_DEADLINE_GRACE = 5.0  # how long past the upstream deadline a stalled client is tolerated


class UpstreamStreamError(Exception):
    """The upstream sent something that is not a valid OpenAI-style chunk, or an error event."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


# `ensure_ascii=False` leaves these raw, and `str.splitlines()` (a common way to read SSE) treats
# them as line ends, so model output could forge events for such a client. In JSON they are valid escapes.
_LINE_SEPARATORS = {"\u2028": "\\u2028", "\u2029": "\\u2029", "\u0085": "\\u0085"}


def sse_data(obj: Any) -> bytes:
    text = json.dumps(obj, separators=(",", ":"), ensure_ascii=False)
    for raw, escaped in _LINE_SEPARATORS.items():
        text = text.replace(raw, escaped)
    return b"data: " + text.encode("utf-8") + b"\n\n"


async def iter_capped_lines(
    byte_iter: AsyncIterator[bytes], *, max_bytes: int = MAX_STREAM_BYTES, deadline: float | None = None
) -> AsyncIterator[str]:
    """Lines of a byte stream with a total byte cap, a per-line cap and an optional deadline."""
    total = 0
    buf = b""
    async for chunk in byte_iter:
        total += len(chunk)
        if total > max_bytes:
            raise UpstreamStreamError("stream exceeds the size limit")
        if deadline is not None and time.monotonic() > deadline:
            raise UpstreamStreamError("stream exceeded its deadline")
        buf += chunk
        while True:
            idx = buf.find(b"\n")
            if idx < 0:
                break
            line, buf = buf[:idx], buf[idx + 1 :]
            yield line.rstrip(b"\r").decode("utf-8", errors="replace")
        if len(buf) > MAX_LINE_BYTES:
            raise UpstreamStreamError("stream line exceeds the size limit")
    if buf:
        yield buf.rstrip(b"\r").decode("utf-8", errors="replace")


async def iter_sse_json(lines: AsyncIterator[str], *, require_done: bool = False) -> AsyncIterator[dict[str, Any]]:
    """JSON objects of the `data:` events of an OpenAI-style SSE stream, up to `[DONE]`.

    Comments and other fields (`event:`, `id:`, `retry:`) are ignored; an `{"error": ...}` event
    raises `UpstreamStreamError`. With `require_done`, an EOF before `[DONE]` (a generation cut by
    the server) raises `UpstreamStreamError` too instead of ending the stream as a success."""
    data: list[str] = []

    def flush() -> tuple[bool, dict[str, Any] | None]:
        payload = "\n".join(data).strip()
        data.clear()
        if not payload:
            return False, None
        if payload == "[DONE]":
            return True, None
        try:
            obj = json.loads(payload)
        except ValueError as exc:
            raise UpstreamStreamError("invalid stream chunk") from exc
        if not isinstance(obj, dict):
            raise UpstreamStreamError("invalid stream chunk")
        if obj.get("error"):
            err = obj["error"]
            message = err.get("message") if isinstance(err, dict) else str(err)
            raise UpstreamStreamError(str(message or "upstream error"))
        return False, obj

    async for line in lines:
        if line == "":
            done, obj = flush()
            if done:
                return
            if obj is not None:
                yield obj
            continue
        if line.startswith(":"):
            continue
        field, _, value = line.partition(":")
        if field == "data":
            data.append(value.removeprefix(" "))
    done, obj = flush()
    if obj is not None and not done:
        yield obj
    if require_done and not done:
        raise UpstreamStreamError("the stream ended before its end marker: the generation was cut")


class UpstreamStream:
    """An open provider stream: `chunks()` once, then `aclose()` (idempotent). `deadline` is the
    `time.monotonic()` instant by which it must be over, if the provider enforces one."""

    deadline: float | None = None
    # True: a stream that ends without any text or tool call is an error (a local model answering nothing).
    require_content: bool = False

    def chunks(self) -> AsyncIterator[dict[str, Any]]:  # pragma: no cover - interface
        raise NotImplementedError

    async def aclose(self) -> None:  # pragma: no cover - interface
        return None


class HttpxSSEStream(UpstreamStream):
    """OpenAI-style SSE over an open `httpx.Response` (`stream=True`). `owned_client` is closed too
    (a one-off client); a shared pool client is left open.

    The OpenAI chat API and the compatible servers end every stream with `data: [DONE]`, so by default
    an EOF before it is a cut generation and ends the stream as an error, not as a paid success
    (Z1-L6). Only `OpenAIProvider` builds this class (Anthropic does not stream through the gateway and
    uses another event format); `require_done=False` is there for a compatible server that omits it."""

    def __init__(
        self,
        response: httpx.Response,
        *,
        owned_client: httpx.AsyncClient | None = None,
        deadline: float | None = None,
        max_bytes: int = MAX_STREAM_BYTES,
        require_done: bool = True,
    ) -> None:
        self._response = response
        self._owned_client = owned_client
        self._deadline = deadline
        self.deadline = deadline
        self._max_bytes = max_bytes
        self._require_done = require_done
        self.closed = False

    def chunks(self) -> AsyncIterator[dict[str, Any]]:
        lines = iter_capped_lines(self._response.aiter_raw(), max_bytes=self._max_bytes, deadline=self._deadline)
        return iter_sse_json(lines, require_done=self._require_done)

    async def aclose(self) -> None:
        if self.closed:
            return
        self.closed = True
        with anyio.CancelScope(shield=True):
            try:
                await self._response.aclose()
            finally:
                if self._owned_client is not None:
                    await self._owned_client.aclose()


@dataclass
class StreamOutcome:
    outcome: Literal["ok", "error", "cancelled"]
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    usage_estimated: bool
    latency_ms: float
    ttft_ms: float | None
    error: str | None = None
    trips_circuit_breaker: bool = True
    output_text: str | None = None  # what was relayed (text, tool calls as JSON): the span's output (X1)
    output_tool_calls: list[dict[str, Any]] = field(default_factory=list)  # the first choice's, put back together


class GatewayStream:
    """Relays one upstream stream to the client and finalizes exactly once."""

    def __init__(
        self,
        upstream: UpstreamStream,
        *,
        provider_name: str,
        model: str,
        simulated: bool,
        prompt_tokens_estimate: int,
        finalize: Callable[[StreamOutcome], Awaitable[None]],
        sanitize: Callable[[Exception], str],
        warnings: list[str] | None = None,
        fallback: bool = False,
        started_at: float | None = None,
    ) -> None:
        self.upstream = upstream
        self.provider_name = provider_name
        self.model = model
        self.simulated = simulated
        self.warnings = list(warnings or [])
        self.fallback = fallback
        self.served: dict[str, Any] | None = None  # `x_matrix.served` of a registry reference (G1, ciclo 9)
        self.route: dict[str, str] | None = None  # `x_matrix.route` (`name`, `arm`) of an A/B route (G1, ciclo 11)
        self.trace: dict[str, str] | None = None  # `x_matrix.trace` (`trace_id`, `span_id`) of the call's span (X1)
        self._prompt_est = prompt_tokens_estimate
        self._finalize = finalize
        self._sanitize = sanitize
        self._started = started_at if started_at is not None else time.monotonic()
        self._ttft: float | None = None
        self._text: list[str] = []
        self._tool_calls: dict[int, dict[str, Any]] = {}
        self._has_output = False
        self._usage: dict[str, Any] | None = None
        self._outcome: Literal["ok", "error", "cancelled"] = "cancelled"
        self._error: str | None = None
        self._trips = True
        self._closed = False
        self._id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
        self.outcome: StreamOutcome | None = None

    def x_matrix(self, **extra: Any) -> dict[str, Any]:
        out: dict[str, Any] = {"simulated": self.simulated, "provider": self.provider_name, "cache": "BYPASS"}
        if self.warnings:
            out["warnings"] = self.warnings
        if self.served is not None:
            out["served"] = self.served
        if self.route is not None:
            out["route"] = self.route
        if self.trace is not None:
            out["trace"] = self.trace
        out.update(extra)
        return out

    @property
    def text(self) -> str:
        """The answer relayed so far (content deltas, plus tool calls as compact JSON). Read by in-process
        callers that consume `events()` themselves (the playground, P1 of ciclo 10)."""
        return "".join(self._text)

    def _absorb(self, chunk: dict[str, Any]) -> bool:
        """Record text and usage of `chunk`; False when it carries nothing to relay (usage-only)."""
        usage = chunk.pop("usage", None)
        if isinstance(usage, dict):
            self._usage = usage
        chunk.pop("x_matrix", None)
        if isinstance(chunk.get("id"), str):
            self._id = chunk["id"][:100]
        choices = chunk.get("choices")
        if not choices:
            return False
        for choice in choices:
            delta = (choice or {}).get("delta") or {}
            content = delta.get("content")
            if isinstance(content, str):
                self._text.append(content)
                if content:
                    self._has_output = True
            if delta.get("tool_calls"):
                self._has_output = True
                self._text.append(json.dumps(delta["tool_calls"], separators=(",", ":"), default=str))
                if not choice.get("index"):
                    self._absorb_tool_calls(delta["tool_calls"])
        return True

    def _absorb_tool_calls(self, parts: Any) -> None:
        """A streamed call comes in pieces: id and name first, then the arguments, all with the call's `index`. Some
        local servers send whole calls without one: then an id not seen before starts a new call."""
        for part in parts if isinstance(parts, list) else []:
            if not isinstance(part, dict):
                continue
            index = part.get("index")
            if not isinstance(index, int):
                last = max(self._tool_calls, default=-1)
                same = last >= 0 and part.get("id") in (None, "", self._tool_calls[last].get("id"))
                index = last if same else last + 1
            if index not in self._tool_calls and len(self._tool_calls) >= MAX_TRACED_TOOL_CALLS:
                continue
            call = self._tool_calls.setdefault(index, {"id": None, "function": {"name": "", "arguments": ""}})
            function = part.get("function") if isinstance(part.get("function"), dict) else {}
            call["id"] = call["id"] or part.get("id")
            call["function"]["name"] = call["function"]["name"] or str(function.get("name") or "")
            arguments = function.get("arguments")
            if arguments:
                call["function"]["arguments"] += arguments if isinstance(arguments, str) else json.dumps(arguments, default=str)

    def _tokens(self) -> tuple[int, int, int, bool]:
        usage = self._usage if self._outcome == "ok" else None
        return usage_or_estimate(usage, prompt_tokens=self._prompt_est, completion="".join(self._text))

    async def events(self) -> AsyncIterator[bytes]:
        try:
            async for chunk in self.upstream.chunks():
                if self._ttft is None:
                    self._ttft = (time.monotonic() - self._started) * 1000.0
                if self._absorb(chunk):
                    yield sse_data(chunk)
            if getattr(self.upstream, "require_content", False) and not self._has_output:
                # F-9: a local model that answers with nothing is a failed call, not a billed success.
                raise UpstreamStreamError("the provider returned an empty answer")
            self._outcome = "ok"
            p, c, t, estimated = self._tokens()
            yield sse_data(
                {
                    "id": self._id,
                    "object": "chat.completion.chunk",
                    "created": int(time.time()),
                    "model": self.model,
                    "choices": [],
                    "usage": {"prompt_tokens": p, "completion_tokens": c, "total_tokens": t},
                    "x_matrix": self.x_matrix(usage_estimated=estimated),
                }
            )
            yield SSE_DONE
        except Exception as exc:  # noqa: BLE001 - any upstream failure after the first byte ends the stream
            self._outcome = "error"
            self._error = self._sanitize(exc)
            status = getattr(exc, "status_code", None)
            self._trips = not (status is not None and 400 <= status < 500 and status not in (408, 429))
            yield sse_data(
                {
                    "error": {"message": self._error, "type": "provider_error", "code": "upstream_stream_error"},
                    "x_matrix": self.x_matrix(),
                }
            )
        finally:
            await self.aclose()

    def note_timeout(self) -> None:
        """The client stopped reading and the stream was cut at its deadline (logged as CANCELLED)."""
        if self._error is None:
            self._error = "stream cut: the client did not read it before the deadline"

    async def aclose(self) -> None:
        """Close the upstream and finalize (log, limits, spend) once, shielded from cancellation."""
        if self._closed:
            return
        self._closed = True
        with anyio.CancelScope(shield=True):
            try:
                await self.upstream.aclose()
            finally:
                p, c, t, estimated = self._tokens()
                self.outcome = StreamOutcome(
                    outcome=self._outcome,
                    prompt_tokens=p,
                    completion_tokens=c,
                    total_tokens=t,
                    usage_estimated=estimated,
                    latency_ms=(time.monotonic() - self._started) * 1000.0,
                    ttft_ms=self._ttft,
                    error=self._error,
                    trips_circuit_breaker=self._trips,
                    output_text="".join(self._text),
                    output_tool_calls=[call for _, call in sorted(self._tool_calls.items())],
                )
                await self._finalize(self.outcome)


class GatewaySSEResponse(StreamingResponse):
    """`text/event-stream` that stops as soon as the client disconnects (whatever the ASGI spec
    version) and always closes the gateway stream, even if the body was never iterated."""

    def __init__(self, stream: GatewayStream, *, headers: dict[str, str] | None = None) -> None:
        base = {"cache-control": "no-cache", "x-accel-buffering": "no"}
        super().__init__(stream.events(), media_type="text/event-stream", headers={**base, **(headers or {})})
        self.gateway_stream = stream

    def _time_limit(self) -> float:
        deadline = self.gateway_stream.upstream.deadline
        if deadline is None:
            return MAX_STREAM_SECONDS
        return max(0.0, deadline - time.monotonic()) + STREAM_DEADLINE_GRACE

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # The upstream deadline is checked when a chunk arrives, which never happens while a client
        # that stopped reading blocks `send`: this limit closes the upstream (and frees the model's
        # slot) whatever the client does.
        try:
            with anyio.move_on_after(self._time_limit()) as limit:
                async with anyio.create_task_group() as tg:

                    async def relay() -> None:
                        with contextlib.suppress(OSError):
                            await self.stream_response(send)
                        tg.cancel_scope.cancel()

                    async def watch() -> None:
                        await self.listen_for_disconnect(receive)
                        tg.cancel_scope.cancel()

                    tg.start_soon(relay)
                    tg.start_soon(watch)
            if limit.cancelled_caught:
                self.gateway_stream.note_timeout()
        finally:
            with anyio.CancelScope(shield=True):
                closer = getattr(self.body_iterator, "aclose", None)
                if closer is not None:
                    with contextlib.suppress(RuntimeError):
                        await closer()
                await self.gateway_stream.aclose()
