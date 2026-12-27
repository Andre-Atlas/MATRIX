"""Local model provider for the gateway: Ollama, or any OpenAI-compatible local server (ADR-016, L2).

The server is reached only through the operator's configuration: `resolve_local_model_base_url()`
gives the base URL (`MATRIX_LOCAL_LLM_URL`, honoured only when listed in
`MATRIX_LOCAL_MODEL_ENDPOINTS`); buffered calls go through `egress.local_model_client(purpose=...)`
and streams through `gateway.local_stream` (same policy). Neither ever receives `settings=`, and no
request field can change the URL. Paths are the OpenAI-compatible `/v1/chat/completions` and
`/v1/embeddings`, both in `egress.LOCAL_MODEL_PATHS`. Model names are checked by
`gateway.local_catalog` before the provider is called.

Answers are real model output: `is_simulated` is False and the gateway labels them `simulated=false`.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from matrix_server.egress.local_models import local_model_client, resolve_local_model_base_url
from matrix_server.egress.policy import EgressError
from matrix_server.gateway.errors import (
    ProviderBadAnswerError,
    ProviderExecutionError,
    ProviderNotConfiguredError,
)
from matrix_server.gateway.local_catalog import (
    LOCAL_ENDPOINTS_ENV,
    GatewayLocalSettings,
    current_project_id,
    local_model_names,
)
from matrix_server.gateway.local_gate import DEFAULT_CONCURRENCY, GateLease, local_model_gate
from matrix_server.gateway.local_stream import LocalStream, LocalStreamError, open_local_stream
from matrix_server.gateway.providers import OPENAI_ALLOWED_PARAMS, BaseProvider, filter_provider_params
from matrix_server.gateway.streaming import UpstreamStream, iter_sse_json
from matrix_server.gateway.tokens import estimate_input_tokens

_UPSTREAM_ONLY = ("model", "messages", "temperature", "max_tokens", "stream", "stream_options")


def _validate_chat_answer(name: str, data: dict[str, Any]) -> None:
    """F-9: a 200 with no `choices`, or only an empty message, is not an answer (and is never cached)."""
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ProviderBadAnswerError(f"{name} error: the response has no assistant message", problem="no_message")
    not_text = False
    for choice in choices:
        message = (choice or {}).get("message") if isinstance(choice, dict) else None
        if isinstance(message, dict) and (message.get("tool_calls") or message.get("function_call")):
            return
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, str):
            if content.strip():
                return
        elif message is not None:
            not_text = True
    if not_text:
        raise ProviderBadAnswerError(f"{name} error: the assistant message is not text", problem="not_text")
    raise ProviderBadAnswerError(f"{name} error: the model returned an empty answer", problem="empty")


def _validate_embeddings(name: str, data: dict[str, Any], expected: int) -> None:
    rows = data.get("data")
    if not isinstance(rows, list) or len(rows) != expected:
        got = len(rows) if isinstance(rows, list) else 0
        raise ProviderExecutionError(f"{name} error: expected {expected} embeddings, got {got}")
    for row in rows:
        vec = row.get("embedding") if isinstance(row, dict) else None
        if not isinstance(vec, list) or not vec:
            raise ProviderExecutionError(f"{name} error: an embedding is missing or empty")


class _LocalUpstream(UpstreamStream):
    """The open local stream and the gate slot it holds; closing it gives the slot back (D2)."""

    require_content = True

    def __init__(self, stream: LocalStream, lease: GateLease | None = None) -> None:
        self._stream = stream
        self._lease = lease
        self.deadline = stream.deadline

    def chunks(self):
        return iter_sse_json(self._stream.lines(), require_done=True)

    async def aclose(self) -> None:
        try:
            await self._stream.aclose()
        finally:
            if self._lease is not None:
                self._lease.release()


# Default cap on calls to the local model running at once, buffered calls and streams together
# (`MATRIX_LOCAL_MODEL_CONCURRENCY`); the others wait in `gateway.local_gate` without holding a thread,
# for a bounded time.
MAX_BLOCKING_MODEL_CALLS = DEFAULT_CONCURRENCY


@dataclass
class OllamaProvider(BaseProvider):
    name: str = "ollama"
    is_simulated: bool = False
    allowed_params: frozenset[str] = OPENAI_ALLOWED_PARAMS
    supports_stream: bool = True
    supports_embeddings: bool = True
    session_factory: Callable[[], Session] | None = field(default=None, repr=False)
    timeout: float | None = None  # None: MATRIX_GATEWAY_LOCAL_TIMEOUT_SECONDS
    stream_idle_timeout: float | None = None  # None: MATRIX_GATEWAY_LOCAL_STREAM_IDLE_SECONDS
    max_response_bytes: int = 20_000_000

    def model_names(self) -> list[str]:
        return local_model_names()

    def _timeouts(self) -> tuple[float, float]:
        s = GatewayLocalSettings()
        total = self.timeout if self.timeout is not None else s.local_timeout_seconds
        idle = self.stream_idle_timeout if self.stream_idle_timeout is not None else s.local_stream_idle_seconds
        return float(total), float(idle)

    def _base_url(self) -> str:
        base = resolve_local_model_base_url()
        if base is None:
            raise ProviderNotConfiguredError(self.name, LOCAL_ENDPOINTS_ENV)
        return base

    def _post_sync(self, url: str, payload: dict[str, Any], purpose: str, project_id: str | None) -> dict[str, Any]:
        timeout, _ = self._timeouts()
        client = local_model_client(
            purpose=purpose,
            project_id=project_id,
            session_factory=self.session_factory,
            timeout=timeout,
            max_response_bytes=self.max_response_bytes,
        )
        try:
            resp = client.post(url, json=payload)
        except EgressError as exc:
            raise ProviderExecutionError(f"{self.name} error: {exc.reason}") from exc
        if not resp.is_success:
            raise ProviderExecutionError(
                f"{self.name} error: HTTP {resp.status_code}: {resp.text[:200]}", status_code=resp.status_code
            )
        try:
            data = resp.json()
        except ValueError as exc:
            raise ProviderExecutionError(f"{self.name} error: invalid JSON response") from exc
        if not isinstance(data, dict):
            raise ProviderExecutionError(f"{self.name} error: invalid response")
        return data

    async def _post_blocking(self, url: str, payload: dict[str, Any], purpose: str) -> dict[str, Any]:
        """Run the call through the local model gate: a thread counted apart from the shared pool, a
        per-project cap and a bounded wait that ends in `ProviderBusyError` (429), so a slow model
        queues its own callers instead of starving `/health` and every sync route (audit R-1)."""
        project_id = current_project_id.get()
        return await local_model_gate().call(project_id, self._post_sync, url, payload, purpose, project_id)

    def _chat_payload(
        self,
        messages: list[dict[str, Any]],
        model: str,
        temperature: float,
        max_tokens: int | None,
        kwargs: dict[str, Any],
    ) -> dict[str, Any]:
        filtered, _ = filter_provider_params(self.allowed_params, kwargs)
        payload: dict[str, Any] = {"model": model, "messages": messages, "temperature": temperature}
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        for k, v in filtered.items():
            if k not in _UPSTREAM_ONLY:
                payload[k] = v
        return payload

    async def complete(
        self,
        messages: list[dict[str, Any]],
        model: str,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        self._total_requests += 1
        try:
            url = self._base_url() + "/v1/chat/completions"
            payload = self._chat_payload(messages, model, temperature, max_tokens, kwargs)
            payload["stream"] = False
            data = await self._post_blocking(url, payload, "model")
            _validate_chat_answer(self.name, data)
        except Exception:
            self._failed_requests += 1
            raise
        self._successful_requests += 1
        data.setdefault("id", f"chatcmpl-local-{uuid.uuid4().hex[:12]}")
        data.setdefault("object", "chat.completion")
        data.setdefault("created", int(time.time()))
        return data

    async def open_stream(
        self,
        messages: list[dict[str, Any]],
        model: str,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> UpstreamStream:
        self._total_requests += 1
        try:
            url = self._base_url() + "/v1/chat/completions"
        except ProviderNotConfiguredError:
            self._failed_requests += 1
            raise
        payload = self._chat_payload(messages, model, temperature, max_tokens, kwargs)
        payload["stream"] = True
        payload["stream_options"] = {"include_usage": True}
        timeout, idle = self._timeouts()
        project_id = current_project_id.get()
        # A stream keeps the model as busy as a buffered call: it takes a gate slot (same caps, same
        # bounded wait, 429 when full) and holds it until the gateway closes the stream (D2).
        try:
            lease = await local_model_gate().lease(project_id)
        except Exception:
            self._failed_requests += 1
            raise
        try:
            stream = await open_local_stream(
                url,
                payload,
                purpose="model",
                project_id=project_id,
                session_factory=self.session_factory,
                timeout=timeout,
                idle_timeout=idle,
                max_bytes=self.max_response_bytes,
            )
        except LocalStreamError as exc:
            lease.release()
            self._failed_requests += 1
            raise ProviderExecutionError(
                f"{self.name} error: HTTP {exc.status_code}: {exc.body[:200]}", status_code=exc.status_code
            ) from exc
        except EgressError as exc:
            lease.release()
            self._failed_requests += 1
            raise ProviderExecutionError(f"{self.name} error: {exc.reason}") from exc
        except BaseException:
            lease.release()
            raise
        self._successful_requests += 1
        return _LocalUpstream(stream, lease)

    async def embed(self, model: str, inputs: list[str], **kwargs: Any) -> dict[str, Any]:
        self._total_requests += 1
        try:
            url = self._base_url() + "/v1/embeddings"
            payload: dict[str, Any] = {"model": model, "input": inputs}
            if kwargs.get("dimensions") is not None:
                payload["dimensions"] = kwargs["dimensions"]
            data = await self._post_blocking(url, payload, "embedding")
            _validate_embeddings(self.name, data, len(inputs))
        except Exception:
            self._failed_requests += 1
            raise
        self._successful_requests += 1
        if not (data.get("usage") or {}).get("prompt_tokens"):
            est = estimate_input_tokens(inputs)
            data["usage"] = {"prompt_tokens": est, "total_tokens": est}
        return data
