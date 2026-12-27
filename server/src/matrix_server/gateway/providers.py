"""Providers the gateway calls (`mock`, `openai`, `anthropic`; the local one is in `ollama.py`) and the parameters each accepts."""

from __future__ import annotations

import asyncio
import os
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any

import httpx

from matrix_server.gateway.circuit_breaker import CircuitBreaker, CircuitState
from matrix_server.gateway.errors import (
    ProviderExecutionError,
    ProviderNotConfiguredError,
    sanitize_provider_error,
)
from matrix_server.gateway.http_pool import AsyncClientPool, shared_pool
from matrix_server.gateway.streaming import HttpxSSEStream, UpstreamStream
from matrix_server.gateway.tokens import estimate_input_tokens

OPENAI_ALLOWED_PARAMS: frozenset[str] = frozenset(
    {
        "model",
        "messages",
        "temperature",
        "top_p",
        "max_tokens",
        "stop",
        "tools",
        "tool_choice",
        "response_format",
        "presence_penalty",
        "frequency_penalty",
        "n",
        "seed",
        "user",
    }
)
ANTHROPIC_ALLOWED_PARAMS: frozenset[str] = frozenset(
    {
        "model",
        "messages",
        "temperature",
        "top_p",
        "max_tokens",
        "stop",
        "tools",
        "tool_choice",
    }
)
MOCK_ALLOWED_PARAMS: frozenset[str] = OPENAI_ALLOWED_PARAMS
EMBEDDING_ALLOWED_PARAMS: frozenset[str] = frozenset({"dimensions", "encoding_format", "user"})
ANTHROPIC_FALLBACK_MODEL = "claude-3-5-sonnet-20241022"
UNPRICED_FREE_PROVIDERS = frozenset({"ollama", "mock"})  # local and simulated answers cost nothing


def billing_model(provider_name: str, model: str) -> str:
    """The model that is really billed: `AnthropicProvider` answers any non-Claude name with Sonnet,
    so a request for a cheap OpenAI model that falls back to it must be priced as Sonnet."""
    if provider_name == "anthropic" and "claude" not in model.lower():
        return ANTHROPIC_FALLBACK_MODEL
    return model


def filter_provider_params(
    allowed_params: frozenset[str],
    extra_params: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    """Filters extra request parameters against a provider allowlist.

    Returns `(filtered_params, warnings)` where `warnings` lists every dropped parameter.
    """
    filtered: dict[str, Any] = {}
    warnings: list[str] = []
    for key in sorted(extra_params.keys()):
        val = extra_params[key]
        if key in allowed_params:
            filtered[key] = val
        else:
            warnings.append(f"dropped_param:{key}")
    return filtered, warnings


@dataclass
class BaseProvider:
    name: str
    circuit_breaker: CircuitBreaker = field(init=False)
    failure_threshold: int = 3
    cooldown_seconds: float = 30.0
    is_simulated: bool = False
    allowed_params: frozenset[str] = OPENAI_ALLOWED_PARAMS
    supports_stream: bool = False
    supports_embeddings: bool = False

    _latencies: deque[float] = field(default_factory=lambda: deque(maxlen=200))
    _total_requests: int = 0
    _successful_requests: int = 0
    _failed_requests: int = 0

    def __post_init__(self) -> None:
        self.circuit_breaker = CircuitBreaker(
            name=self.name,
            failure_threshold=self.failure_threshold,
            cooldown_seconds=self.cooldown_seconds,
        )

    @property
    def avg_latency_ms(self) -> float:
        if not self._latencies:
            return 0.0
        return round(sum(self._latencies) / len(self._latencies), 2)

    @property
    def total_requests(self) -> int:
        return self._total_requests

    def record_latency(self, latency_ms: float) -> None:
        self._latencies.append(latency_ms)

    def model_names(self) -> list[str]:
        if self.name == "openai":
            return ["gpt-4o", "gpt-4o-mini", "o3-mini"]
        if self.name == "anthropic":
            return ["claude-3-5-sonnet-20241022", "claude-3-5-haiku-20241022"]
        return ["mock-gpt-4o", "mock-fast"]

    def to_dict(
        self,
        *,
        total_requests: int | None = None,
        avg_latency_ms: float | None = None,
        circuit_breaker: CircuitBreaker | None = None,
        scoped: bool = False,
    ) -> dict[str, Any]:
        models = self.model_names()

        if circuit_breaker is not None:
            cb_state = circuit_breaker.state
            cb_failures = circuit_breaker.failure_count
        elif scoped:
            cb_state = CircuitState.CLOSED.value
            cb_failures = 0
        else:
            cb_state = self.circuit_breaker.state
            cb_failures = self.circuit_breaker.failure_count

        return {
            "name": self.name,
            "circuit_breaker": cb_state,
            "failure_count": cb_failures,
            "failure_threshold": self.failure_threshold,
            "avg_latency_ms": self.avg_latency_ms if avg_latency_ms is None else round(avg_latency_ms, 2),
            "total_requests": self._total_requests if total_requests is None else total_requests,
            "models": models,
            "simulated": self.is_simulated,
            "supports_stream": self.supports_stream,
            "supports_embeddings": self.supports_embeddings,
        }

    async def open_stream(
        self,
        messages: list[dict[str, Any]],
        model: str,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> UpstreamStream:
        raise ProviderExecutionError(f"{self.name}: streaming is not supported", status_code=422)

    async def embed(self, model: str, inputs: list[str], **kwargs: Any) -> dict[str, Any]:
        raise ProviderExecutionError(f"{self.name}: embeddings are not supported", status_code=422)

    async def complete(
        self,
        messages: list[dict[str, Any]],
        model: str,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        raise NotImplementedError


@dataclass
class MockProvider(BaseProvider):
    name: str = "mock"
    should_fail: bool = False
    fail_error_message: str = "Mock provider forced failure"
    simulated_latency_ms: float = 2.0
    mock_content: str | None = None
    is_simulated: bool = True
    allowed_params: frozenset[str] = MOCK_ALLOWED_PARAMS
    supports_stream: bool = True
    supports_embeddings: bool = True
    stream_chunk_delay_ms: float = 0.0
    stream_fail_after_chunks: int | None = None  # tests: raise after N chunks (mid-stream failure)
    stream_closed: int = 0  # tests: how many upstream streams were closed

    async def complete(
        self,
        messages: list[dict[str, Any]],
        model: str,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        self._total_requests += 1

        if self.simulated_latency_ms > 0:
            await asyncio.sleep(self.simulated_latency_ms / 1000.0)

        if self.should_fail:
            self._failed_requests += 1
            raise ProviderExecutionError(f"{self.name}: {self.fail_error_message}")

        # Compute synthetic tokens
        prompt_text = " ".join(str(m.get("content", "")) for m in messages)
        p_tokens = max(1, len(prompt_text.split()))
        content = self.mock_content or f"Mock gateway completion for {model}"
        c_tokens = max(1, len(content.split()))
        tot_tokens = p_tokens + c_tokens

        self._successful_requests += 1
        return {
            "id": f"chatcmpl-mock-{uuid.uuid4().hex[:12]}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": content,
                    },
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": p_tokens,
                "completion_tokens": c_tokens,
                "total_tokens": tot_tokens,
            },
        }


    async def open_stream(
        self,
        messages: list[dict[str, Any]],
        model: str,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> UpstreamStream:
        self._total_requests += 1
        if self.should_fail:
            self._failed_requests += 1
            raise ProviderExecutionError(f"{self.name}: {self.fail_error_message}")
        self._successful_requests += 1
        content = self.mock_content or f"Mock gateway completion for {model}"
        return _MockUpstream(self, model, content.split(" "))

    async def embed(self, model: str, inputs: list[str], **kwargs: Any) -> dict[str, Any]:
        self._total_requests += 1
        if self.should_fail:
            self._failed_requests += 1
            raise ProviderExecutionError(f"{self.name}: {self.fail_error_message}")
        self._successful_requests += 1
        data = [{"object": "embedding", "index": i, "embedding": _mock_vector(text)} for i, text in enumerate(inputs)]
        tokens = estimate_input_tokens(inputs)
        return {
            "object": "list",
            "model": model,
            "data": data,
            "usage": {"prompt_tokens": tokens, "total_tokens": tokens},
        }


def _mock_vector(text: str, dims: int = 16) -> list[float]:
    """Deterministic unit vector from the text's SHA-256 (simulated embeddings, never real)."""
    import hashlib
    import math

    digest = hashlib.sha256(text.encode("utf-8")).digest()
    raw = [(digest[i % len(digest)] / 255.0) * 2.0 - 1.0 for i in range(dims)]
    norm = math.sqrt(sum(v * v for v in raw)) or 1.0
    return [round(v / norm, 6) for v in raw]


class _MockUpstream(UpstreamStream):
    def __init__(self, provider: MockProvider, model: str, words: list[str]) -> None:
        self._provider = provider
        self._model = model
        self._words = words
        self._closed = False

    async def chunks(self):
        cid = f"chatcmpl-mock-{uuid.uuid4().hex[:12]}"
        for i, word in enumerate(self._words):
            if self._provider.stream_fail_after_chunks is not None and i >= self._provider.stream_fail_after_chunks:
                raise ProviderExecutionError(f"{self._provider.name}: {self._provider.fail_error_message}")
            if self._provider.stream_chunk_delay_ms > 0:
                await asyncio.sleep(self._provider.stream_chunk_delay_ms / 1000.0)
            yield {
                "id": cid,
                "object": "chat.completion.chunk",
                "created": int(time.time()),
                "model": self._model,
                "choices": [
                    {
                        "index": 0,
                        "delta": {"role": "assistant", "content": word if i == 0 else " " + word},
                        "finish_reason": None,
                    }
                ],
            }
        yield {
            "id": cid,
            "object": "chat.completion.chunk",
            "created": int(time.time()),
            "model": self._model,
            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
        }

    async def aclose(self) -> None:
        if not self._closed:
            self._closed = True
            self._provider.stream_closed += 1


@dataclass
class OpenAIProvider(BaseProvider):
    name: str = "openai"
    api_key_env: str = "OPENAI_API_KEY"
    base_url_env: str = "OPENAI_BASE_URL"
    default_base_url: str = "https://api.openai.com/v1"
    api_key: str | None = None
    base_url: str | None = None
    timeout: float = 30.0
    stream_timeout: float = 600.0
    is_simulated: bool = False
    allowed_params: frozenset[str] = OPENAI_ALLOWED_PARAMS
    supports_stream: bool = True
    supports_embeddings: bool = True
    transport: httpx.AsyncBaseTransport | None = field(default=None, repr=False)
    _pool: AsyncClientPool | None = field(default=None, init=False, repr=False)

    def _resolve_api_key(self) -> str | None:
        return self.api_key or os.environ.get(self.api_key_env)

    def _resolve_base_url(self) -> str:
        return (self.base_url or os.environ.get(self.base_url_env) or self.default_base_url).rstrip("/")

    def _client(self) -> httpx.AsyncClient:
        """Pooled client: the process-wide pool, or this provider's own when a transport is injected."""
        if self.transport is None:
            return shared_pool().get()
        if self._pool is None:
            self._pool = AsyncClientPool(transport=self.transport)
        return self._pool.get()

    def _payload(
        self, messages: list[dict[str, Any]], model: str, temperature: float, max_tokens: int | None, kwargs: dict
    ) -> dict[str, Any]:
        filtered_kwargs, _ = filter_provider_params(self.allowed_params, kwargs)
        payload: dict[str, Any] = {"model": model, "messages": messages, "temperature": temperature}
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        for k, v in filtered_kwargs.items():
            if k not in ("model", "messages", "temperature", "max_tokens", "stream", "stream_options"):
                payload[k] = v
        return payload

    def _headers(self, key: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}

    async def open_stream(
        self,
        messages: list[dict[str, Any]],
        model: str,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> UpstreamStream:
        self._total_requests += 1
        resolved_key = self._resolve_api_key()
        if not resolved_key:
            self._failed_requests += 1
            raise ProviderNotConfiguredError(self.name, self.api_key_env)
        payload = self._payload(messages, model, temperature, max_tokens, kwargs)
        payload["stream"] = True
        payload["stream_options"] = {"include_usage": True}
        client = self._client()
        try:
            req = client.build_request(
                "POST",
                f"{self._resolve_base_url()}/chat/completions",
                json=payload,
                headers=self._headers(resolved_key),
                timeout=httpx.Timeout(self.timeout, connect=min(10.0, self.timeout)),
            )
            resp = await client.send(req, stream=True)
        except Exception as exc:
            self._failed_requests += 1
            raise ProviderExecutionError(
                f"{self.name} error: {sanitize_provider_error(exc, secret_values=[resolved_key])}"
            ) from exc
        if resp.status_code >= 400:
            try:
                await resp.aread()
            finally:
                await resp.aclose()
            self._failed_requests += 1
            err = httpx.HTTPStatusError("upstream error", request=req, response=resp)
            raise ProviderExecutionError(
                f"{self.name} error: {sanitize_provider_error(err, secret_values=[resolved_key])}",
                status_code=resp.status_code,
            )
        self._successful_requests += 1
        return HttpxSSEStream(resp, deadline=time.monotonic() + self.stream_timeout)

    async def embed(self, model: str, inputs: list[str], **kwargs: Any) -> dict[str, Any]:
        self._total_requests += 1
        resolved_key = self._resolve_api_key()
        if not resolved_key:
            self._failed_requests += 1
            raise ProviderNotConfiguredError(self.name, self.api_key_env)
        filtered, _ = filter_provider_params(EMBEDDING_ALLOWED_PARAMS, kwargs)
        payload: dict[str, Any] = {"model": model, "input": inputs, **filtered}
        try:
            resp = await self._client().post(
                f"{self._resolve_base_url()}/embeddings",
                json=payload,
                headers=self._headers(resolved_key),
                timeout=self.timeout,
            )
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPStatusError as exc:
            self._failed_requests += 1
            raise ProviderExecutionError(
                f"{self.name} error: {sanitize_provider_error(exc, secret_values=[resolved_key])}",
                status_code=exc.response.status_code if exc.response is not None else None,
            ) from exc
        except Exception as exc:
            self._failed_requests += 1
            raise ProviderExecutionError(
                f"{self.name} error: {sanitize_provider_error(exc, secret_values=[resolved_key])}"
            ) from exc
        self._successful_requests += 1
        return data

    async def complete(
        self,
        messages: list[dict[str, Any]],
        model: str,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        self._total_requests += 1
        resolved_key = self._resolve_api_key()
        if not resolved_key:
            self._failed_requests += 1
            raise ProviderNotConfiguredError(self.name, self.api_key_env)

        filtered_kwargs, _ = filter_provider_params(self.allowed_params, kwargs)
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        for k, v in filtered_kwargs.items():
            if k not in ("model", "messages", "temperature", "max_tokens"):
                payload[k] = v

        headers = {
            "Authorization": f"Bearer {resolved_key}",
            "Content-Type": "application/json",
        }
        url = f"{self._resolve_base_url()}/chat/completions"

        try:
            resp = await self._client().post(url, json=payload, headers=headers, timeout=self.timeout)
            resp.raise_for_status()
            data = resp.json()
            self._successful_requests += 1
            return data
        except httpx.HTTPStatusError as exc:
            self._failed_requests += 1
            status_code = exc.response.status_code if exc.response is not None else None
            sanitized = sanitize_provider_error(exc, secret_values=[resolved_key])
            raise ProviderExecutionError(
                f"{self.name} error: {sanitized}", status_code=status_code
            ) from exc
        except Exception as exc:
            self._failed_requests += 1
            sanitized = sanitize_provider_error(exc, secret_values=[resolved_key])
            raise ProviderExecutionError(f"{self.name} error: {sanitized}") from exc


@dataclass
class AnthropicProvider(BaseProvider):
    name: str = "anthropic"
    api_key_env: str = "ANTHROPIC_API_KEY"
    base_url_env: str = "ANTHROPIC_BASE_URL"
    default_base_url: str = "https://api.anthropic.com/v1"
    api_key: str | None = None
    base_url: str | None = None
    timeout: float = 30.0
    is_simulated: bool = False
    allowed_params: frozenset[str] = ANTHROPIC_ALLOWED_PARAMS
    transport: httpx.AsyncBaseTransport | None = field(default=None, repr=False)
    _pool: AsyncClientPool | None = field(default=None, init=False, repr=False)

    def _resolve_api_key(self) -> str | None:
        return self.api_key or os.environ.get(self.api_key_env)

    def _resolve_base_url(self) -> str:
        return (self.base_url or os.environ.get(self.base_url_env) or self.default_base_url).rstrip("/")

    def _client(self) -> httpx.AsyncClient:
        if self.transport is None:
            return shared_pool().get()
        if self._pool is None:
            self._pool = AsyncClientPool(transport=self.transport)
        return self._pool.get()

    async def complete(
        self,
        messages: list[dict[str, Any]],
        model: str,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        self._total_requests += 1
        resolved_key = self._resolve_api_key()
        if not resolved_key:
            self._failed_requests += 1
            raise ProviderNotConfiguredError(self.name, self.api_key_env)

        filtered_kwargs, _ = filter_provider_params(self.allowed_params, kwargs)

        # Translate OpenAI messages format to Anthropic messages API
        system_parts: list[str] = []
        anthropic_msgs: list[dict[str, str]] = []
        for m in messages:
            role = str(m.get("role", "user"))
            content = str(m.get("content", ""))
            if role == "system":
                if content:
                    system_parts.append(content)
            else:
                anthropic_msgs.append({"role": role, "content": content})
        system_content = "\n\n".join(system_parts)

        if not anthropic_msgs:
            anthropic_msgs.append({"role": "user", "content": "Hello"})

        anthropic_model = billing_model("anthropic", model)
        payload: dict[str, Any] = {
            "model": anthropic_model,
            "messages": anthropic_msgs,
            "max_tokens": max_tokens or 1024,
            "temperature": temperature,
        }
        if system_content:
            payload["system"] = system_content
        for k in ("top_p", "tools", "tool_choice"):
            if k in filtered_kwargs:
                payload[k] = filtered_kwargs[k]
        if filtered_kwargs.get("stop") is not None:
            stop_val = filtered_kwargs["stop"]
            payload["stop_sequences"] = [stop_val] if isinstance(stop_val, str) else list(stop_val)

        headers = {
            "x-api-key": resolved_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        url = f"{self._resolve_base_url()}/messages"

        try:
            resp = await self._client().post(url, json=payload, headers=headers, timeout=self.timeout)
            resp.raise_for_status()
            data = resp.json()

            # Adapt to OpenAI ChatCompletion format
            extracted_text = ""
            for part in data.get("content", []):
                if part.get("type") == "text":
                    extracted_text += part.get("text", "")

            usage_in = data.get("usage") or {}
            result: dict[str, Any] = {
                "id": f"chatcmpl-claude-{uuid.uuid4().hex[:12]}",
                "object": "chat.completion",
                "created": int(time.time()),
                "model": model,
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": extracted_text,
                        },
                        "finish_reason": "stop",
                    }
                ],
            }
            if usage_in:  # no usage at all -> the router estimates it
                input_tokens = int(usage_in.get("input_tokens", 0) or 0)
                output_tokens = int(usage_in.get("output_tokens", 0) or 0)
                result["usage"] = {
                    "prompt_tokens": input_tokens,
                    "completion_tokens": output_tokens,
                    "total_tokens": input_tokens + output_tokens,
                }
            self._successful_requests += 1
            return result
        except httpx.HTTPStatusError as exc:
            self._failed_requests += 1
            status_code = exc.response.status_code if exc.response is not None else None
            sanitized = sanitize_provider_error(exc, secret_values=[resolved_key])
            raise ProviderExecutionError(
                f"{self.name} error: {sanitized}", status_code=status_code
            ) from exc
        except Exception as exc:
            self._failed_requests += 1
            sanitized = sanitize_provider_error(exc, secret_values=[resolved_key])
            raise ProviderExecutionError(f"{self.name} error: {sanitized}") from exc

