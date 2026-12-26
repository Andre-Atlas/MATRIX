"""AI Gateway Router & Orchestrator (MATRIX Gateway Layer 2 / T8).

Manages:
- OpenAI-compatible chat completion routing
- Strict no-silent-mock policy: missing provider API keys return 503 provider_not_configured;
  mock provider runs only when explicitly requested (`provider="mock"`), tagged `simulated=True`
- Per-project isolation for cache, rate limits, stats, providers, rules, and audit logs
- Shared DB persistence (`gateway_rate_windows`, `gateway_requests`) with bounded retention cleanup
- Per-provider parameter allowlist with `x-matrix-warnings` and configurable caps for `n` & `max_tokens`
- Provider cascading fallback and per-provider circuit breaker protection
- Sanitized error reporting (no secrets, no full URLs, max 200 chars of provider body)
- L2: local provider `ollama` (ADR-016), SSE streaming end to end, embeddings, virtual keys `mxv_`
  (per-key RPM/TPM, budget and model allowlist), one shared httpx pool for remote providers
  (`net.async_client_kwargs`), character-based token estimation when usage is missing
- G1 (ciclo 11): `route/<name>` splits chat calls between local models by weight (`gateway.routes`)
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import secrets
import threading
import time
import uuid
from collections import OrderedDict, deque
from collections.abc import Callable, Iterable
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import httpx
from fastapi import HTTPException
from sqlalchemy import and_, case, delete, func, insert, select
from sqlalchemy.orm import Session, sessionmaker
from starlette.concurrency import run_in_threadpool

from matrix_server import metrics
from matrix_server.auth import UNAUTHORIZED_DETAIL
from matrix_server.egress.local_models import get_local_model_settings
from matrix_server.gateway import virtual_keys
from matrix_server.gateway.cache import CacheEntry, GatewayCache
from matrix_server.gateway.circuit_breaker import CircuitBreaker, CircuitState
from matrix_server.gateway.http_pool import AsyncClientPool, shared_pool
from matrix_server.gateway.local_catalog import (
    current_project_id,
    is_local_model_request,
    resolve_local_model,
)
from matrix_server.gateway.models import GatewayRequest
from matrix_server.gateway.rate_limiter import GatewayRateLimiter
from matrix_server.gateway.routes import RouteError, RoutePick, draw, is_route_ref
from matrix_server.gateway.semantic_cache import SemanticCache, eligible_text
from matrix_server.gateway.semantic_cache import context_key as semantic_context_key
from matrix_server.gateway.served import is_served_ref, resolve_served_ref, served_info
from matrix_server.gateway.streaming import (
    GatewayStream,
    HttpxSSEStream,
    StreamOutcome,
    UpstreamStream,
)
from matrix_server.gateway.tokens import (
    completion_text,
    estimate_input_tokens,
    estimate_messages_tokens,
    usage_or_estimate,
)
from matrix_server.gateway.tracing import CallTrace, GatewayTracer, TraceParent
from matrix_server.gateway.virtual_keys import VirtualKeyContext
from matrix_server.mlops.serving import ServedTarget, ServingError
from matrix_server.pricing import compute_cost, get_price
from matrix_server.storage.db import as_utc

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
MAX_EMBEDDING_INPUTS = 256
DEFAULT_COMPLETION_RESERVE = 256  # tokens reserved for the answer when `max_tokens` is not given
ANTHROPIC_FALLBACK_MODEL = "claude-3-5-sonnet-20241022"
UNPRICED_FREE_PROVIDERS = frozenset({"ollama", "mock"})  # local and simulated answers cost nothing


def billing_model(provider_name: str, model: str) -> str:
    """The model that is really billed: `AnthropicProvider` answers any non-Claude name with Sonnet,
    so a request for a cheap OpenAI model that falls back to it must be priced as Sonnet."""
    if provider_name == "anthropic" and "claude" not in model.lower():
        return ANTHROPIC_FALLBACK_MODEL
    return model

LogStatus = Literal["CACHE_HIT", "DIRECT", "FALLBACK", "ERROR", "CANCELLED", "ATTEMPT_ERROR"]
# One failed provider attempt inside a cascade (no explicit `provider`), logged per provider so
# `GET /gateway/stats` can count it (M1 review, AND-67). It is not a request: request totals, the legacy
# counters, the request log and `/gateway/providers` counts leave it out (`_REQUEST_ROW`).
ATTEMPT_ERROR: Literal["ATTEMPT_ERROR"] = "ATTEMPT_ERROR"
_REQUEST_ROW = GatewayRequest.status != ATTEMPT_ERROR


# ServingError code -> (HTTP status, error code) for `matrix/<model>@<alias>` in the gateway (G1, ciclo 9).
_SERVED_REF_ERRORS: dict[str, tuple[int, str]] = {
    "invalid": (400, "invalid_model_ref"),
    "not_found": (404, "model_ref_not_found"),
    "not_served": (409, "model_version_not_served"),
    "changed": (409, "model_version_changed"),
}


def _status_code(status: str) -> int:
    if status == "ERROR":
        return 503
    if status == "CANCELLED":
        return 499  # client closed the stream before the end
    return 200

_URL_RE = re.compile(r"https?://[^\s'\"<>]+", re.IGNORECASE)
_BEARER_RE = re.compile(r"(Bearer\s+)[^\s'\"]+", re.IGNORECASE)
_API_KEY_HEADER_RE = re.compile(r"(x-api-key\s*[:=]\s*)[^\s'\",;]+", re.IGNORECASE)
_SK_KEY_RE = re.compile(r"\bsk-[A-Za-z0-9_-]{8,}\b")


def sanitize_provider_error(
    exc: Exception | str,
    *,
    secret_values: Iterable[str] = (),
    max_body_chars: int = 200,
) -> str:
    """Sanitizes provider errors: strips secrets, redacts URLs, and bounds provider body length."""
    if isinstance(exc, httpx.HTTPStatusError):
        status_code = exc.response.status_code if exc.response is not None else "unknown"
        raw_body = ""
        if exc.response is not None:
            try:
                raw_body = exc.response.text or ""
            except Exception:  # noqa: BLE001
                raw_body = ""
        cleaned_body = _redact_text(raw_body, secret_values=secret_values)
        if len(cleaned_body) > max_body_chars:
            cleaned_body = cleaned_body[:max_body_chars] + "..."
        msg = f"HTTP {status_code}: {cleaned_body}" if cleaned_body else f"HTTP {status_code}"
    else:
        raw_msg = str(exc)
        msg = _redact_text(raw_msg, secret_values=secret_values)
        if len(msg) > max_body_chars + 100:
            msg = msg[: max_body_chars + 100] + "..."
    return msg.strip()


def _redact_text(text: str, *, secret_values: Iterable[str] = ()) -> str:
    cleaned = text
    for secret in secret_values:
        if secret and len(secret) >= 4:
            cleaned = cleaned.replace(secret, "[redacted-secret]")
    cleaned = _BEARER_RE.sub(r"\1[redacted-secret]", cleaned)
    cleaned = _API_KEY_HEADER_RE.sub(r"\1[redacted-secret]", cleaned)
    cleaned = _SK_KEY_RE.sub("[redacted-secret]", cleaned)
    cleaned = _URL_RE.sub("[redacted-url]", cleaned)
    return cleaned


class GatewayError(Exception):
    """Base exception for Gateway operations."""


class AllProvidersUnavailableError(GatewayError):
    """Raised when all providers in the cascading fallback chain fail or have OPEN circuit breakers."""


class ProviderExecutionError(GatewayError):
    """Raised when a specific provider fails during request execution."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code

    @property
    def is_client_error(self) -> bool:
        """True for client-induced HTTP 4xx errors (excluding 408/429 availability/rate signals)."""
        return (
            self.status_code is not None
            and 400 <= self.status_code < 500
            and self.status_code not in (408, 429)
        )

    @property
    def trips_circuit_breaker(self) -> bool:
        """Only 429, 408, 5xx, and transport/connection/timeout errors trip the circuit breaker."""
        return not self.is_client_error


class ProviderBusyError(ProviderExecutionError):
    """The local model's own admission queue is full or its wait deadline passed (audit R-1).

    The model is healthy, only saturated: this never trips the circuit breaker, and when it is the
    only failure the gateway answers 429 with `Retry-After` instead of 503."""

    def __init__(self, message: str, *, retry_after: int = 1) -> None:
        super().__init__(message, status_code=429)
        self.retry_after = max(1, int(retry_after))

    @property
    def trips_circuit_breaker(self) -> bool:
        return False


class ProviderBadAnswerError(ProviderExecutionError):
    """A provider answered 2xx but the body is not an answer (F-9). `problem` is `empty`, `no_message`
    or `not_text`; callers that care (the safety target) map it to their own error kinds."""

    def __init__(self, message: str, *, problem: Literal["empty", "no_message", "not_text"]) -> None:
        super().__init__(message)
        self.problem = problem


def _parse_iso_utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return as_utc(parsed) or datetime.min.replace(tzinfo=UTC)


def _percentile_from_sorted(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (len(sorted_vals) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


class ProviderNotConfiguredError(GatewayError):
    """Raised when a provider's required operator API key environment variable is not set."""

    def __init__(self, provider: str, env_var: str) -> None:
        self.provider = provider
        self.env_var = env_var
        super().__init__(f"{provider}: {env_var} not configured")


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


def _cache_kind(hit: bool, similarity: float | None) -> str | None:
    """`semantic` when the answer was of another prompt, close enough; `exact` when it was of the same one."""
    if not hit:
        return None
    return "exact" if similarity is None else "semantic"


@dataclass
class GatewayRequestLog:
    id: str
    timestamp: str
    project_id: str
    model: str
    provider: str
    status: LogStatus
    latency_ms: float
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cost_usd: float
    simulated: bool = False
    route: str = "/api/v1/gateway/chat/completions"
    error_sanitized: str | None = None
    ttft_ms: float | None = None
    route_name: str | None = None
    route_arm: str | None = None
    trace_id: str | None = None
    cache_similarity: float | None = None  # only a semantic cache hit has one

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "request_id": self.id,
            "timestamp": self.timestamp,
            "project_id": self.project_id,
            "route": self.route,
            "model": self.model,
            "provider": self.provider,
            "status": self.status,
            "status_code": _status_code(self.status),
            "latency_ms": round(self.latency_ms, 2),
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "tokens": {
                "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "total_tokens": self.total_tokens,
                "prompt": self.prompt_tokens,
                "completion": self.completion_tokens,
                "total": self.total_tokens,
            },
            "cost_usd": round(self.cost_usd, 6),
            "saved_cost_usd": round(self.cost_usd, 6) if self.status == "CACHE_HIT" else 0.0,
            "cache_hit": self.status == "CACHE_HIT",
            "cache_kind": _cache_kind(self.status == "CACHE_HIT", self.cache_similarity),
            "cache_score": self.cache_similarity,
            "fallback_triggered": self.status == "FALLBACK",
            "simulated": self.simulated,
            "error_sanitized": self.error_sanitized,
            "route_name": self.route_name,
            "route_arm": self.route_arm,
            "trace_id": self.trace_id,
        }


def _row_to_log_dict(row: GatewayRequest) -> dict[str, Any]:
    utc_ts = as_utc(row.ts)
    ts_iso = utc_ts.isoformat().replace("+00:00", "Z") if utc_ts else ""
    tot = row.input_tokens + row.output_tokens
    return {
        "id": row.id,
        "request_id": row.id,
        "timestamp": ts_iso,
        "project_id": row.project_id,
        "route": row.route,
        "model": row.model,
        "provider": row.provider,
        "status": row.status,
        "status_code": _status_code(row.status),
        "latency_ms": round(row.latency_ms, 2),
        "prompt_tokens": row.input_tokens,
        "completion_tokens": row.output_tokens,
        "total_tokens": tot,
        "tokens": {
            "prompt_tokens": row.input_tokens,
            "completion_tokens": row.output_tokens,
            "total_tokens": tot,
            "prompt": row.input_tokens,
            "completion": row.output_tokens,
            "total": tot,
        },
        "cost_usd": round(row.cost_usd, 6),
        "saved_cost_usd": round(row.cost_usd, 6) if row.cache_hit else 0.0,
        "cache_hit": row.cache_hit,
        "cache_kind": _cache_kind(row.cache_hit, row.cache_similarity),
        "cache_score": row.cache_similarity,
        "fallback_triggered": row.status == "FALLBACK",
        "simulated": row.simulated,
        "error_sanitized": row.error_sanitized,
        "route_name": row.route_name,
        "route_arm": row.route_arm,
        "trace_id": row.trace_id,
    }


_log = logging.getLogger(__name__)


_INSERT_LOG = insert(GatewayRequest.__table__)


def _only_the_project_window(vkey: VirtualKeyContext | None) -> bool:
    """The admission takes nothing but a place in the project's window: no virtual key, or one without limits
    or budget of its own. Then nothing has to be undone together, and no transaction is needed."""
    return vkey is None or (
        vkey.rpm_limit is None and vkey.tpm_limit is None and vkey.budget_tokens is None and vkey.budget_usd is None
    )


class _Windows(tuple):
    """What `_admit` took (`(project_window, key_window, reserved)`), plus whether `_settle` already
    gave it back or charged it: settling twice must not charge twice (F-4), and a cancelled request
    releases only what is still unsettled (F-13)."""

    settled: bool = False


def _trace_error(exc: BaseException) -> tuple[int, str]:
    """HTTP status and message of a call that ended in an exception, for its span (X1)."""
    if isinstance(exc, HTTPException):
        detail = exc.detail
        if isinstance(detail, dict):
            code, message = detail.get("code"), detail.get("message")
            text = ": ".join(str(x) for x in (code, message) if x) or "error"
        else:
            text = str(detail)
        return exc.status_code, _redact_text(text)[:500]
    if isinstance(exc, asyncio.CancelledError):
        return 499, "cancelled: the client went away before the answer"
    return 500, type(exc).__name__


def _trace_ids(trace: CallTrace) -> dict[str, str]:
    return {"trace_id": trace.trace_id, "span_id": trace.span_id}


@dataclass(frozen=True)
class _Target:
    """What a chat call will really call: the model asked for, or the arm drawn when it named an A/B route."""

    model: str
    provider: str | None
    served: ServedTarget | None
    candidates: list[tuple[str, str]]
    pick: RoutePick | None = None

    def x_matrix(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.served is not None:
            out["served"] = served_info(self.model, self.served)
        if self.pick is not None:
            out["route"] = self.pick.as_dict()
        return out


def _route_log(pick: RoutePick | None, trace: CallTrace | None) -> dict[str, Any]:
    """The log fields that say which arm of which A/B route took the call, and in which trace."""
    if pick is None:
        return {}
    return {
        "route_name": pick.route,
        "route_arm": pick.arm.name,
        "trace_id": trace.trace_id if trace is not None else None,
    }


def _tool_calls(response: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        calls = ((response.get("choices") or [{}])[0].get("message") or {}).get("tool_calls")
    except (AttributeError, IndexError, TypeError):
        return []
    return [c for c in calls if isinstance(c, dict)] if isinstance(calls, list) else []


def _budget_exceeded(kind: str) -> HTTPException:
    return HTTPException(
        status_code=429,
        detail={
            "code": "budget_exceeded",
            "message": f"The virtual key's {kind} budget is exhausted.",
            "budget": kind,
        },
    )


@dataclass
class GatewayRouter:
    cache: GatewayCache = field(default_factory=GatewayCache)
    rate_limiter: GatewayRateLimiter = field(default_factory=GatewayRateLimiter)
    providers: dict[str, BaseProvider] = field(default_factory=dict)
    # Default fallback chain contains ONLY real providers; mock runs ONLY when explicitly requested.
    routing_order: list[str] = field(default_factory=lambda: ["openai", "anthropic"])
    session_factory: sessionmaker[Session] | None = None
    # X1, ciclo 10: automatic trace of every chat call (None = no tracing; `create_app` builds one).
    tracer: GatewayTracer | None = None
    # G2, ciclo 11: embedding match of the prompt cache, only for keys with `cache_mode: semantic` (None = never).
    semantic_cache: SemanticCache | None = None

    max_tokens_cap: int = 8192
    max_n_cap: int = 4
    retention_days: int = 30
    cleanup_interval_requests: int = 100
    cleanup_batch_size: int = 500
    max_circuit_breakers: int = 1024
    stats_percentile_sample_size: int = 5000

    _logs: deque[GatewayRequestLog] = field(default_factory=lambda: deque(maxlen=1000))
    # failed cascade attempts (in-memory mode) kept apart so they never evict or pollute request logs
    _attempt_logs: deque[GatewayRequestLog] = field(default_factory=lambda: deque(maxlen=1000))
    _latencies: deque[float] = field(default_factory=lambda: deque(maxlen=1000))
    _write_counter: int = 0
    _cleanup_lock: threading.Lock = field(default_factory=threading.Lock)
    _logs_lock: threading.Lock = field(default_factory=threading.Lock)
    _cb_lock: threading.Lock = field(default_factory=threading.Lock)
    _circuit_breakers: OrderedDict[tuple[str, str], CircuitBreaker] = field(default_factory=OrderedDict)

    def __post_init__(self) -> None:
        if not self.providers:
            from matrix_server.gateway.ollama import OllamaProvider  # ollama.py imports this module

            self.providers = {
                "openai": OpenAIProvider(name="openai"),
                "anthropic": AnthropicProvider(name="anthropic"),
                "ollama": OllamaProvider(name="ollama"),
                "mock": MockProvider(name="mock"),
            }
        if self.session_factory is not None and self.rate_limiter.session_factory is None:
            self.rate_limiter.session_factory = self.session_factory
        if self.session_factory is not None:
            for prov in self.providers.values():
                self._bind_provider(prov)

    def _bind_provider(self, provider: BaseProvider) -> None:
        # Providers that audit their own calls (local model client) need the session factory.
        if hasattr(provider, "session_factory") and provider.session_factory is None:
            provider.session_factory = self.session_factory  # type: ignore[attr-defined]

    def bind_session_factory(self, session_factory: sessionmaker[Session]) -> None:
        """Attaches a SQLAlchemy session factory for shared DB persistence."""
        self.session_factory = session_factory
        self.rate_limiter.session_factory = session_factory
        for prov in self.providers.values():
            self._bind_provider(prov)

    def get_circuit_breaker(self, project_id: str, provider_name: str, model: str | None = None) -> CircuitBreaker:
        """Returns the project-isolated circuit breaker for `(project_id, provider_name)` with LRU eviction.

        With `model` (the arms of an A/B route, G1 of ciclo 11), a breaker of that model alone: a broken arm opens
        its own and the other arm, on the same local provider, keeps answering."""
        key = (project_id, provider_name if model is None else f"{provider_name}|{model}")
        with self._cb_lock:
            cb = self._circuit_breakers.get(key)
            if cb is not None:
                self._circuit_breakers.move_to_end(key)
                return cb
            prov = self.providers.get(provider_name)
            cb = CircuitBreaker(
                name=f"{project_id}:{key[1]}",
                failure_threshold=prov.failure_threshold if prov is not None else 3,
                cooldown_seconds=prov.cooldown_seconds if prov is not None else 30.0,
            )
            self._circuit_breakers[key] = cb
            cap = max(1, int(self.max_circuit_breakers))
            while len(self._circuit_breakers) > cap:
                self._circuit_breakers.popitem(last=False)
            return cb

    def _peek_circuit_breaker(self, project_id: str, provider_name: str) -> CircuitBreaker | None:
        """Read-only lookup of a project's circuit breaker without mutating LRU order or inserting."""
        with self._cb_lock:
            return self._circuit_breakers.get((project_id, provider_name))

    def register_provider(self, provider: BaseProvider) -> None:
        """Registers or replaces a provider in the gateway."""
        self.providers[provider.name] = provider
        if self.session_factory is not None:
            self._bind_provider(provider)
        with self._cb_lock:
            stale_keys = [k for k in self._circuit_breakers if k[1].partition("|")[0] == provider.name]
            for k in stale_keys:
                self._circuit_breakers.pop(k, None)
        # mock runs only when asked; ollama is chosen by model name (local models), never as a
        # silent fallback for a remote model.
        if provider.name not in self.routing_order and provider.name not in ("mock", "ollama"):
            self.routing_order.append(provider.name)

    def set_routing_order(self, order: list[str]) -> None:
        """Sets the cascading fallback order of provider names."""
        self.routing_order = list(order)

    # --- request admission ------------------------------------------------------------------------

    def _validate_caps(self, max_tokens: int | None, kwargs: dict[str, Any]) -> None:
        if max_tokens is not None and max_tokens > self.max_tokens_cap:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "max_tokens_cap_exceeded",
                    "message": f"max_tokens ({max_tokens}) exceeds gateway cap of {self.max_tokens_cap}.",
                },
            )

        if "n" in kwargs and kwargs["n"] is not None:
            # a JSON integer only: `Infinity` overflowed int(), `true`/`2.9`/`"2"` reached the provider as is
            n_val = kwargs["n"]
            if isinstance(n_val, bool) or not isinstance(n_val, int):
                raise HTTPException(status_code=422, detail="Parameter 'n' must be an integer.")
            if n_val < 1 or n_val > self.max_n_cap:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "code": "n_cap_exceeded",
                        "message": f"Parameter 'n' ({n_val}) must be between 1 and {self.max_n_cap}.",
                    },
                )

    def _candidates(
        self,
        model: str,
        provider: str | None,
        *,
        kind: Literal["chat", "embedding"] = "chat",
        served: ServedTarget | None = None,
    ) -> list[tuple[str, str]]:
        """`(provider_name, upstream_model)` in the order to try.

        A registry reference (`matrix/<model>@<alias>`, already resolved by `_resolve_served`) goes to
        its served tag on `ollama` only. Explicit `provider` wins. Otherwise a local model
        (`ollama/<name>`, `local`, or a name the operator allows locally) goes to `ollama` only; anything
        else follows `routing_order`."""
        if served is not None:
            return [("ollama", served.model)]
        if is_route_ref(model):  # only `_resolve_target` handles a route, for chat (a paid API must not see it)
            raise HTTPException(
                status_code=400,
                detail={"code": "route_chat_only", "message": "An A/B route (route/<name>) only takes chat completions."},
            )
        if is_served_ref(model):  # never routed without its resolution (a paid API must not see it)
            raise HTTPException(
                status_code=400,
                detail={"code": "invalid_model_ref", "message": "Registry references must be resolved first."},
            )
        if provider is not None:
            if provider not in self.providers:
                raise HTTPException(
                    status_code=400,
                    detail={"code": "unknown_provider", "message": f"Unknown provider '{provider}'."},
                )
            if provider == "ollama":
                return [("ollama", resolve_local_model(model, kind))]
            return [(provider, model)]
        if "ollama" in self.providers and is_local_model_request(model):
            return [("ollama", resolve_local_model(model, kind))]
        return [(name, model) for name in self.routing_order]

    async def _resolve_served(self, project_id: str, model: str, provider: str | None) -> ServedTarget | None:
        """`matrix/<model>@<alias>` (or `@<version>`) -> the version served on the local Ollama (G1, ciclo 9).

        `None` for any other model name. Only the local provider serves a reference; no fallback to
        another version or provider: 404 when the model, alias or version does not exist in this
        project, 409 when that version is not served."""
        if not is_served_ref(model):
            return None
        if provider is not None and provider != "ollama":
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "served_ref_local_only",
                    "message": "A registry reference (matrix/<model>@<alias>) is served only by the local provider.",
                },
            )
        if "ollama" not in self.providers or self.session_factory is None:
            raise HTTPException(
                status_code=503,
                detail={"code": "served_ref_unavailable", "message": "Registry references are not available here."},
            )
        try:
            return await run_in_threadpool(resolve_served_ref, self.session_factory, project_id, model)
        except ServingError as exc:
            status, code = _SERVED_REF_ERRORS.get(exc.code, (409, "model_version_not_served"))
            raise HTTPException(status_code=status, detail={"code": code, "message": str(exc)}) from exc

    async def _resolve_target(
        self,
        project_id: str,
        model: str,
        provider: str | None,
        vkey: VirtualKeyContext | None,
        *,
        route: str,
        messages: list[dict[str, Any]],
        sticky_key: str | None,
        trace_parent: TraceParent | None,
        trace: CallTrace | None,
    ) -> _Target:
        """The model a chat call goes to, checked against its virtual key. For `route/<name>` (G1, ciclo 11) it is
        the arm of the caller's session (`sticky_key`), else of its trace; with neither, of this call's own trace,
        so an app that sends the returned trace back stays on the same arm.

        A route has one candidate, on the local provider: nothing to fall back to. An arm that cannot be resolved
        (its alias is gone, the operator removed the model) is a failed call of that arm, logged as such."""
        if not is_route_ref(model):
            served = await self._resolve_served(project_id, model, provider)
            candidates = self._check_key_model(vkey, model, self._candidates(model, provider, served=served))
            return _Target(model, provider, served, candidates)
        if provider is not None and provider != "ollama":
            raise HTTPException(
                status_code=400,
                detail={"code": "route_local_only", "message": "An A/B route is served only by the local provider."},
            )
        if "ollama" not in self.providers or self.session_factory is None:
            raise HTTPException(
                status_code=503, detail={"code": "route_unavailable", "message": "A/B routes are not available here."}
            )
        if sticky_key:
            key = f"session:{sticky_key}"
        elif trace_parent is not None or trace is not None:
            key = f"trace:{(trace_parent or trace).trace_id}"  # type: ignore[union-attr]
        else:
            key = f"call:{secrets.token_hex(16)}"
        try:
            pick = await run_in_threadpool(self._draw, project_id, model, key)
        except RouteError as exc:
            raise HTTPException(status_code=404, detail={"code": "route_not_found", "message": str(exc)}) from exc
        await self._check_key_route(project_id, vkey, pick)
        if trace is not None:
            trace.ab(pick.route, pick.arm.name)
        try:
            served, candidates = await self._resolve_arm(project_id, pick.arm.model)
        except HTTPException as exc:
            await self._log_unresolved_arm(project_id, route, vkey, pick, exc, messages, trace)
            raise
        self._check_key_arm(vkey, pick, pick.arm.model, candidates)  # an alias may have moved since the first check
        return _Target(pick.arm.model, "ollama", served, candidates, pick)

    def _draw(self, project_id: str, model: str, key: str) -> RoutePick:
        assert self.session_factory is not None
        with self.session_factory() as db:
            return draw(db, project_id, model, key)

    async def _resolve_arm(
        self, project_id: str, model: str
    ) -> tuple[ServedTarget | None, list[tuple[str, str]]]:
        """The local tag of an arm. `ollama` is always explicit: a local name the operator no longer allows is
        refused here, never sent to the remote providers of the default cascade."""
        served = await self._resolve_served(project_id, model, "ollama")
        return served, self._candidates(model, "ollama", served=served)

    async def _check_key_route(self, project_id: str, vkey: VirtualKeyContext | None, pick: RoutePick) -> None:
        """A key limited to some models must be allowed every arm that can be drawn, by the arm's own names. The
        route's name in `allowed_models` authorizes nothing (an admin of the project can change its arms), and
        checking only the drawn arm would refuse some sessions of the same app and not others."""
        if vkey is None or vkey.allowed_models is None:
            return
        for arm in pick.arms:
            if vkey.allows_model(arm.model):  # by its own name: nothing to resolve
                continue
            try:
                _, candidates = await self._resolve_arm(project_id, arm.model)
            except HTTPException:
                candidates = []  # not callable now: only its own name could allow it
            self._check_key_arm(vkey, pick, arm.model, candidates)

    def _check_key_arm(
        self, vkey: VirtualKeyContext | None, pick: RoutePick, model: str, candidates: list[tuple[str, str]]
    ) -> None:
        """`_check_key_model` for an arm, without naming its model to a key that may not use it."""
        try:
            self._check_key_model(vkey, model, candidates)
        except HTTPException as exc:
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "model_not_allowed_for_key",
                    "message": f"Route '{pick.route}' has an arm this key may not use.",
                },
            ) from exc

    async def _log_unresolved_arm(
        self,
        project_id: str,
        route: str,
        vkey: VirtualKeyContext | None,
        pick: RoutePick,
        exc: HTTPException,
        messages: list[dict[str, Any]],
        trace: CallTrace | None,
    ) -> None:
        """The `ERROR` row of an arm that no longer resolves. It goes through admission like any call, so a client
        that insists is rate limited instead of filling the log."""
        log = {
            "project_id": project_id,
            "route": route,
            "model": pick.arm.model,
            "provider": "none",
            "status": "ERROR",
            "latency_ms": 0.0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "cost_usd": 0.0,
            "error_sanitized": _trace_error(exc)[1],
            **_route_log(pick, trace),
        }
        est_tokens = estimate_messages_tokens(messages)
        windows = await self._admit(project_id, est_tokens, vkey)
        if trace is not None:
            trace.record(log)
        await self._settle_best_effort(project_id, windows, est_tokens, 0, vkey, charge=False, log=log)

    def _check_key_model(
        self, vkey: VirtualKeyContext | None, model: str, candidates: list[tuple[str, str]]
    ) -> list[tuple[str, str]]:
        """The candidates a virtual key may use, or 403 when none (all of them without `allowed_models`).

        Each `(provider, model)` pair is checked on its own: the name the provider will really bill
        (a fallback to Anthropic runs Sonnet, whatever name was asked) and `provider/model`. The
        requested alias (`local`, `ollama/x`) and local model names only authorize the local
        provider, so a key limited to local models cannot send the prompt to a paid API by naming a
        local model with `provider: "openai"`. Fallback never leaves the allowed set."""
        if vkey is None or vkey.allowed_models is None:
            return candidates
        allowed: list[tuple[str, str]] = []
        for p, m in candidates:
            billed = billing_model(p, m)
            names = [f"{p}/{m}", f"{p}/{billed}"]
            if p == "ollama":
                names += [model, m]
            elif not is_local_model_request(m):
                names.append(billed)
            if vkey.allows_model(*names):
                allowed.append((p, m))
        if not allowed:
            raise HTTPException(
                status_code=403,
                detail={"code": "model_not_allowed_for_key", "message": f"Model '{model[:100]}' is not allowed for this key."},
            )
        return allowed

    @staticmethod
    def _cache_filter(
        vkey: VirtualKeyContext | None, candidates: list[tuple[str, str]]
    ) -> Callable[[CacheEntry], bool] | None:
        """For a key limited to some models, a cached answer counts only if the `(provider, model)` that
        produced it is one this key may use (`candidates` is already `_check_key_model`'s output).
        Without it, a limited key got from the cache the answer another key of the project obtained by
        fallback to a provider this one cannot use (Z1-L5). An entry of unknown origin is refused."""
        if vkey is None or vkey.allowed_models is None:
            return None
        allowed = frozenset(candidates)

        def accept(entry: CacheEntry) -> bool:
            return (entry.origin_provider, entry.origin_model) in allowed

        return accept

    def _check_key_pricing(self, vkey: VirtualKeyContext | None, candidates: list[tuple[str, str]]) -> None:
        """A key with a USD budget needs priced models: an unlisted remote model would cost 0 and
        never use the budget. Local and simulated providers are free by definition."""
        if vkey is None or vkey.budget_usd is None:
            return
        for p, m in candidates:
            prov = self.providers.get(p)
            if p in UNPRICED_FREE_PROVIDERS or (prov is not None and prov.is_simulated):
                continue
            if get_price(billing_model(p, m)) is None:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "code": "model_unpriced_for_budget",
                        "message": "This key has a USD budget and the model has no known price; use a priced model "
                        "or a key with a token budget.",
                    },
                )

    def _reserve_estimate(
        self,
        vkey: VirtualKeyContext | None,
        candidates: list[tuple[str, str]],
        prompt_tokens: int,
        completion_tokens: int,
    ) -> float:
        """Worst-case USD of a call over the candidates (what a USD-budget key reserves up front)."""
        if vkey is None or vkey.budget_usd is None:
            return 0.0
        return max(
            (
                compute_cost(billing_model(p, m), input_tokens=prompt_tokens, output_tokens=completion_tokens)
                for p, m in candidates
                if p not in UNPRICED_FREE_PROVIDERS
            ),
            default=0.0,
        )

    async def _admit(
        self, project_id: str, est_tokens: int, vkey: VirtualKeyContext | None, est_usd: float = 0.0
    ) -> _Windows:
        """Budget and rate limits before calling a provider: the key's (if any), then the project's.
        Returns `(project_window, key_window, reserved)` for `_settle`; `reserved` is the estimated
        spend taken from the key's budget (`(tokens, usd)`, zero for a key without a budget).

        With a shared database the whole admission is one transaction (G1, R-10): a refusal at any
        step rolls back the steps before it, so nothing has to be given back afterwards."""
        if vkey is not None:
            exhausted = vkey.budget_exhausted()
            if exhausted is not None:
                raise _budget_exceeded(exhausted)
        if self._shared_db():
            return await run_in_threadpool(self._admit_db, project_id, est_tokens, vkey, est_usd)
        key_window: int | None = None
        if vkey is not None and (vkey.rpm_limit is not None or vkey.tpm_limit is not None):
            limits = (
                vkey.rpm_limit if vkey.rpm_limit is not None else 2**31 - 1,
                vkey.tpm_limit if vkey.tpm_limit is not None else 2**62,
            )
            allowed, reason, key_window = await run_in_threadpool(
                self.rate_limiter.acquire,
                project_id,
                estimated_tokens=est_tokens,
                scope=vkey.rate_scope,
                limits=limits,
            )
            if not allowed:
                kind = "TPM" if reason and reason.startswith("TPM") else "RPM"
                raise HTTPException(
                    status_code=429,
                    detail={"code": "key_rate_limited", "message": f"{kind} limit of the virtual key exceeded."},
                )

        async def release_key_window() -> None:
            if vkey is not None and key_window is not None:
                await run_in_threadpool(
                    self.rate_limiter.reconcile_tokens,
                    project_id=project_id,
                    window_start=key_window,
                    estimated_tokens=est_tokens,
                    actual_tokens=0,
                    scope=vkey.rate_scope,
                )

        allowed, reason, window_start = await run_in_threadpool(
            self.rate_limiter.acquire,
            project_id,
            estimated_tokens=est_tokens,
        )
        if not allowed:
            await release_key_window()
            raise HTTPException(status_code=429, detail=reason or "Rate limit exceeded")
        reserved: tuple[int, float] = (0, 0.0)
        if vkey is not None and (vkey.budget_tokens is not None or vkey.budget_usd is not None):
            # one conditional UPDATE: concurrent calls cannot all pass a check made before any is paid
            taken = await run_in_threadpool(
                virtual_keys.reserve_budget, self.session_factory, vkey.id, tokens=est_tokens, usd=est_usd
            )
            if taken is not None:
                await run_in_threadpool(
                    self.rate_limiter.reconcile_tokens,
                    project_id=project_id,
                    window_start=window_start,
                    estimated_tokens=est_tokens,
                    actual_tokens=0,
                )
                await release_key_window()
                if taken == "gone":
                    raise HTTPException(status_code=401, detail=UNAUTHORIZED_DETAIL)
                raise _budget_exceeded(taken)
            reserved = (est_tokens, est_usd)
        return _Windows((window_start, key_window, reserved))

    def _shared_db(self) -> bool:
        """Router, rate limiter and key budgets all use the same database: their writes of one request
        can share a transaction."""
        return self.session_factory is not None and self.rate_limiter.session_factory is self.session_factory

    def _admit_db(
        self, project_id: str, est_tokens: int, vkey: VirtualKeyContext | None, est_usd: float
    ) -> _Windows:
        """`_admit` in one transaction: the key's window, the key's budget reservation and the project's
        window, in that order. The project's window comes last (R1 of ciclo 7, G1-L3): its row is the one
        every request of the project updates, so it stays locked only for its own statement and the commit,
        not for the budget's `UPDATE` too. The refusals keep their order (key window, project window,
        budget): when the budget refuses, the project's window is read, without counting, and refuses first
        if it is full."""
        assert self.session_factory is not None
        limiter = self.rate_limiter
        window_start = limiter.window_start_now()
        key_window: int | None = None
        reserved: tuple[int, float] = (0, 0.0)
        if _only_the_project_window(vkey):
            reason = limiter.admit_alone(project_id, est_tokens, window_start)
            if reason is not None:
                raise HTTPException(status_code=429, detail=reason)
            self._cleanup_windows(window_start)
            return _Windows((window_start, None, reserved))
        with self.session_factory() as db:
            if vkey is not None and (vkey.rpm_limit is not None or vkey.tpm_limit is not None):
                limits = (
                    vkey.rpm_limit if vkey.rpm_limit is not None else 2**31 - 1,
                    vkey.tpm_limit if vkey.tpm_limit is not None else 2**62,
                )
                reason = limiter.acquire_in(
                    db, project_id, est_tokens, scope=vkey.rate_scope, limits=limits, window_start=window_start
                )
                if reason is not None:
                    db.rollback()
                    kind = "TPM" if reason.startswith("TPM") else "RPM"
                    raise HTTPException(
                        status_code=429,
                        detail={"code": "key_rate_limited", "message": f"{kind} limit of the virtual key exceeded."},
                    )
                key_window = window_start
            if vkey is not None and (vkey.budget_tokens is not None or vkey.budget_usd is not None):
                # one conditional UPDATE: concurrent calls cannot all pass a check made before any is paid
                if not virtual_keys.reserve_budget_in(db, vkey.id, tokens=est_tokens, usd=est_usd):
                    db.rollback()
                    reason = limiter.refusal_in(db, project_id, est_tokens, window_start=window_start)
                    if reason is not None:
                        raise HTTPException(status_code=429, detail=reason)
                    taken = virtual_keys.budget_refusal(db, vkey.id)
                    if taken == "gone":
                        raise HTTPException(status_code=401, detail=UNAUTHORIZED_DETAIL)
                    raise _budget_exceeded(taken)
                reserved = (est_tokens, est_usd)
            reason = limiter.acquire_in(db, project_id, est_tokens, window_start=window_start)
            if reason is not None:
                db.rollback()
                raise HTTPException(status_code=429, detail=reason)
            db.commit()
        self._cleanup_windows(window_start)
        return _Windows((window_start, key_window, reserved))

    def _cleanup_windows(self, window_start: int) -> None:
        try:
            self.rate_limiter.maybe_cleanup(window_start)
        except Exception:  # noqa: BLE001 - housekeeping; the reservation is already committed
            # Z1 do ciclo 6 (G1-L1): raising here would leave the committed reservation without anyone to give it back.
            _log.exception("gateway: rate-window cleanup failed")

    async def _settle(
        self,
        project_id: str,
        windows: _Windows,
        est_tokens: int,
        actual_tokens: int,
        vkey: VirtualKeyContext | None,
        *,
        cost_usd: float = 0.0,
        charge: bool = True,
        log: dict[str, Any] | None = None,
    ) -> None:
        """Reconcile reserved tokens with actual usage and settle the key's spend: the real cost
        replaces what `_admit` reserved (`charge`), or the reservation is given back. `log` (the
        fields of `_record_log`) writes the request's log row too: with a shared database the
        settlement and the row are one transaction (G1, R-10)."""
        if getattr(windows, "settled", False):
            if log is not None:
                await run_in_threadpool(self._record_log, **log)
            return
        if self._shared_db():
            await run_in_threadpool(
                self._settle_db, project_id, windows, est_tokens, actual_tokens, vkey, cost_usd, charge, log
            )
            if isinstance(windows, _Windows):
                windows.settled = True
            return
        window_start, key_window, (reserved_tokens, reserved_usd) = windows
        await run_in_threadpool(
            self.rate_limiter.reconcile_tokens,
            project_id=project_id,
            window_start=window_start,
            estimated_tokens=est_tokens,
            actual_tokens=actual_tokens,
        )
        if vkey is not None:
            if key_window is not None:
                await run_in_threadpool(
                    self.rate_limiter.reconcile_tokens,
                    project_id=project_id,
                    window_start=key_window,
                    estimated_tokens=est_tokens,
                    actual_tokens=actual_tokens,
                    scope=vkey.rate_scope,
                )
            if charge:
                await run_in_threadpool(
                    self._record_key_usage,
                    vkey.id,
                    actual_tokens - reserved_tokens,
                    cost_usd - reserved_usd,
                    1,
                )
            elif reserved_tokens or reserved_usd:
                await run_in_threadpool(self._record_key_usage, vkey.id, -reserved_tokens, -reserved_usd, 0)
        if isinstance(windows, _Windows):
            windows.settled = True
        if log is not None:
            await run_in_threadpool(self._record_log, **log)

    def _budget_max_tokens(self, vkey: VirtualKeyContext | None, max_tokens: int | None) -> int | None:
        """A key with a budget and a request without `max_tokens`: the provider is asked for at most
        `max_tokens_cap` and that is what `_admit` reserves, so the reservation is a true upper bound.
        Without it, the reservation was the prompt plus 256 tokens and N concurrent calls could each
        spend thousands of tokens past the budget (Z1 do ciclo 6, G1-M2)."""
        if max_tokens is not None or vkey is None:
            return max_tokens
        if vkey.budget_tokens is None and vkey.budget_usd is None:
            return None
        return self.max_tokens_cap

    def _settle_db(
        self,
        project_id: str,
        windows: _Windows,
        est_tokens: int,
        actual_tokens: int,
        vkey: VirtualKeyContext | None,
        cost_usd: float,
        charge: bool,
        log: dict[str, Any] | None,
    ) -> None:
        """`_settle` in one transaction: both windows, the key's spend and (with `log`) the log row. When the
        admission touched only the project's window, that window is settled after the commit, by a statement of
        its own, so the row all requests share is never locked while the log row goes to disk."""
        assert self.session_factory is not None
        limiter = self.rate_limiter
        window_start, key_window, (reserved_tokens, reserved_usd) = windows
        entry = self._log_entry(**log) if log is not None else None
        if vkey is None:
            if entry is not None:
                # A row nobody else writes: its INSERT commits by itself, on disk before the answer as always.
                with limiter.autocommit_engine().connect() as conn:
                    conn.execute(_INSERT_LOG, self._log_values(entry))
            self._settle_project_window(project_id, window_start, est_tokens, actual_tokens)
            if entry is not None:
                self._remember_log(entry)
                self._maybe_cleanup_requests()
            return
        alone = _only_the_project_window(vkey)
        with self.session_factory() as db:
            if entry is not None:
                # First (R1 of ciclo 7, G1-L3): the log row's INSERT locks no row another request updates.
                db.add(self._log_row(entry))
                db.flush()
            # Rows in the order `_admit_db` locks them (key window, key, project window), so two
            # transactions of the same key never wait on each other in a cycle on PostgreSQL; the project's
            # window, shared by every request of the project, last.
            if vkey is not None and key_window is not None:
                limiter.reconcile_in(db, project_id, key_window, est_tokens, actual_tokens, scope=vkey.rate_scope)
            if vkey is not None:
                if charge:
                    virtual_keys.record_usage_in(
                        db, vkey.id, cost_usd=cost_usd - reserved_usd, tokens=actual_tokens - reserved_tokens, requests=1
                    )
                elif reserved_tokens or reserved_usd:
                    virtual_keys.record_usage_in(db, vkey.id, cost_usd=-reserved_usd, tokens=-reserved_tokens, requests=0)
            if not alone:
                limiter.reconcile_in(db, project_id, window_start, est_tokens, actual_tokens)
            db.commit()
        if alone:
            self._settle_project_window(project_id, window_start, est_tokens, actual_tokens)
        if entry is not None:
            self._remember_log(entry)
            # Z1 do ciclo 6 (G1-M1): here, in the threadpool and after the commit, never on the event loop.
            self._maybe_cleanup_requests()

    def _settle_project_window(self, project_id: str, window_start: int, est_tokens: int, actual_tokens: int) -> None:
        """After the log row and the key's spend are committed: a failure here must not reach the caller, which
        would record them a second time. The window then keeps the estimate until its minute ends."""
        try:
            self.rate_limiter.reconcile_alone(project_id, window_start, est_tokens, actual_tokens)
        except Exception:  # noqa: BLE001 - see docstring
            _log.exception("gateway: the project's rate window kept the estimate of a settled call")

    async def _settle_best_effort(self, *args: Any, log: dict[str, Any] | None = None, **kwargs: Any) -> None:
        """`_settle` after the provider already answered: the answer is delivered whatever happens to
        the accounting (a 503 here would make the client pay another provider for the same call).
        With `log`, a failed joint transaction is retried as two: the settlement alone, then the log
        row alone, so neither is lost because of the other (as before G1)."""
        if log is None:
            try:
                await self._settle(*args, **kwargs)
            except Exception:  # noqa: BLE001 - see docstring
                _log.exception("gateway: the spend of a delivered answer could not be settled")
            return
        try:
            await self._settle(*args, log=log, **kwargs)
            return
        except Exception:  # noqa: BLE001 - see docstring
            _log.exception("gateway: settlement and log of a delivered answer failed together; retrying apart")
        try:
            await self._settle(*args, **kwargs)
        except Exception:  # noqa: BLE001 - see docstring
            _log.exception("gateway: the spend of a delivered answer could not be settled")
        await self._record_log_best_effort(**log)

    async def _record_attempt_error(
        self,
        project_id: str,
        route: str,
        explicit_provider: str | None,
        provider_name: str,
        upstream_model: str,
        prov: BaseProvider,
        started: float,
        sanitized_error: str,
        trace: CallTrace | None = None,
    ) -> None:
        """Logs one failed cascade attempt for its provider (`ATTEMPT_ERROR`, M1 review). With an
        explicit `provider` the request's own `ERROR` row already names that provider, so nothing is
        logged here (it would count the failure twice). The attempt is also an event on the call's span (X1)."""
        if explicit_provider is not None:
            return
        if trace is not None:
            trace.attempt(provider_name, upstream_model, sanitized_error)
        await self._record_log_best_effort(
            project_id=project_id,
            route=route,
            model=upstream_model,
            provider=provider_name,
            status=ATTEMPT_ERROR,
            latency_ms=(time.monotonic() - started) * 1000.0,
            prompt_tokens=0,
            completion_tokens=0,
            total_tokens=0,
            cost_usd=0.0,
            simulated=bool(prov.is_simulated or provider_name == "mock"),
            error_sanitized=sanitized_error[:500] or None,
        )

    async def _record_log_best_effort(self, **fields: Any) -> None:
        try:
            await run_in_threadpool(self._record_log, **fields)
        except Exception:  # noqa: BLE001 - the answer was delivered; the log is the lesser loss
            _log.exception("gateway: the request log of a delivered answer could not be written")

    async def _release_unsettled(
        self, project_id: str, windows: _Windows, est_tokens: int, vkey: VirtualKeyContext | None
    ) -> None:
        """A request that never reached its end (cancelled, or an unexpected error between admission and
        the provider): hand the reservation back, shielded so the cancellation cannot cut it short."""
        if windows.settled:
            return
        try:
            await asyncio.shield(self._settle(project_id, windows, est_tokens, 0, vkey, charge=False))
        except Exception:  # noqa: BLE001
            _log.exception("gateway: could not release the reservation of an interrupted request")

    def _record_key_usage(self, key_id: str, tokens: int, cost_usd: float, requests: int) -> None:
        virtual_keys.record_usage(self.session_factory, key_id, cost_usd=cost_usd, tokens=tokens, requests=requests)

    @staticmethod
    @contextmanager
    def _project_context(project_id: str):
        token = current_project_id.set(project_id)
        try:
            yield
        finally:
            current_project_id.reset(token)

    # --- chat completions --------------------------------------------------------------------------

    async def route_chat_completion(
        self,
        project_id: str,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float = 0.7,
        max_tokens: int | None = None,
        provider: str | None = None,
        stream: bool = False,
        route: str = "/api/v1/gateway/chat/completions",
        virtual_key: VirtualKeyContext | None = None,
        trace_parent: TraceParent | None = None,
        sticky_key: str | None = None,
        **kwargs: Any,
    ) -> tuple[dict[str, Any], Literal["HIT", "MISS", "SEMANTIC"], str]:
        """Routes a chat completion request through validation, rate limiter, cache, and providers.

        Returns: `(completion_response, cache_status, provider_used)`.
        `completion_response["x_matrix"]` includes `simulated`, `provider`, `cache`, and optional
        `warnings` / `usage_estimated`, and `trace` (`trace_id`, `span_id`) when the call is traced (X1).
        Streaming requests go through `open_chat_stream`. `trace_parent` is the caller's span (W3C
        `traceparent`): the call's span joins that trace. `sticky_key` (the caller's session) keeps the
        arm of an A/B route (`route/<name>`, G1 of ciclo 11).
        """
        trace = self._begin_trace(
            project_id, route, model, messages, virtual_key, trace_parent, stream=stream,
            params={"temperature": temperature, "max_tokens": max_tokens, **kwargs},
        )
        try:
            result, cache_status, provider_used = await self._route_chat_completion(
                project_id, model, messages, temperature, max_tokens, provider, stream, route, virtual_key, trace,
                trace_parent, sticky_key, kwargs,
            )
        except BaseException as exc:
            if trace is not None:
                status, message = _trace_error(exc)
                trace.finish(error_status=status, error_message=message)
            raise
        if trace is not None:
            trace.cache(cache_status, (result.get("x_matrix") or {}).get("cache_similarity"))
            trace.served((result.get("x_matrix") or {}).get("served"))
            trace.finish(output_text=completion_text(result), output_tool_calls=_tool_calls(result))
            result = {**result, "x_matrix": {**(result.get("x_matrix") or {}), "trace": _trace_ids(trace)}}
        return result, cache_status, provider_used

    def _begin_trace(
        self,
        project_id: str,
        route: str,
        model: str,
        messages: list[dict[str, Any]],
        virtual_key: VirtualKeyContext | None,
        parent: TraceParent | None,
        *,
        stream: bool,
        params: dict[str, Any],
    ) -> CallTrace | None:
        """The span of this call (X1), or None without a tracer or with a key whose trace is `off`. Never raises."""
        if self.tracer is None:
            return None
        try:
            return self.tracer.begin(
                project_id=project_id,
                route=route,
                model=model,
                messages=messages,
                params={**params, "stream": stream},
                stream=stream,
                parent=parent,
                virtual_key=virtual_key,
            )
        except Exception:  # noqa: BLE001 - tracing is best effort
            _log.exception("gateway: could not start the trace of a call")
            return None

    async def _route_chat_completion(
        self,
        project_id: str,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float,
        max_tokens: int | None,
        provider: str | None,
        stream: bool,
        route: str,
        virtual_key: VirtualKeyContext | None,
        trace: CallTrace | None,
        trace_parent: TraceParent | None,
        sticky_key: str | None,
        kwargs: dict[str, Any],
    ) -> tuple[dict[str, Any], Literal["HIT", "MISS", "SEMANTIC"], str]:
        # 0. Streaming & Caps validation
        if stream:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "stream_not_supported",
                    "message": "Use open_chat_stream for streaming (SSE) requests.",
                },
            )
        self._validate_caps(max_tokens, kwargs)
        target = await self._resolve_target(
            project_id, model, provider, virtual_key,
            route=route, messages=messages, sticky_key=sticky_key, trace_parent=trace_parent, trace=trace,
        )
        model, provider, candidates = target.model, target.provider, target.candidates
        self._check_key_pricing(virtual_key, candidates)
        log_model = candidates[0][1] if len(candidates) == 1 else model
        max_tokens = self._budget_max_tokens(virtual_key, max_tokens)

        # 1. Atomic Rate Limit Check & Reserve BEFORE calling provider (off event loop)
        prompt_est = estimate_messages_tokens(messages)
        completion_reserve = max_tokens or DEFAULT_COMPLETION_RESERVE
        est_tokens = prompt_est + completion_reserve
        windows = await self._admit(
            project_id, est_tokens, virtual_key, self._reserve_estimate(virtual_key, candidates, prompt_est, completion_reserve)
        )
        try:
            result, cache_status, provider_used = await self._chat_admitted(
                project_id=project_id,
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                provider=provider,
                route=route,
                virtual_key=virtual_key,
                kwargs=kwargs,
                candidates=candidates,
                log_model=log_model,
                prompt_est=prompt_est,
                est_tokens=est_tokens,
                windows=windows,
                trace=trace,
                pick=target.pick,
                served_digest=target.served.digest if target.served is not None else None,
            )
        except BaseException:
            # F-13: cancelled (or broken) between admission and the provider's answer
            await self._release_unsettled(project_id, windows, est_tokens, virtual_key)
            raise
        if extra := target.x_matrix():
            # a copy: the cached answer is shared by every reference and route that resolves to this tag
            result = {**result, "x_matrix": {**(result.get("x_matrix") or {}), **extra}}
        return result, cache_status, provider_used

    async def _chat_admitted(
        self,
        *,
        project_id: str,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float,
        max_tokens: int | None,
        provider: str | None,
        route: str,
        virtual_key: VirtualKeyContext | None,
        kwargs: dict[str, Any],
        candidates: list[tuple[str, str]],
        log_model: str,
        prompt_est: int,
        est_tokens: int,
        windows: _Windows,
        trace: CallTrace | None = None,
        pick: RoutePick | None = None,
        served_digest: str | None = None,
    ) -> tuple[dict[str, Any], Literal["HIT", "MISS", "SEMANTIC"], str]:
        req_start = time.monotonic()
        if provider:
            cache_model_key = f"{provider}:{log_model}"
        elif len(candidates) == 1 and candidates[0][0] == "ollama":
            cache_model_key = f"ollama:{log_model}"
        else:
            cache_model_key = model
        if served_digest:  # a tag recreated with other weights must not answer with the old ones' cached text (Z1)
            cache_model_key = f"{cache_model_key}@{served_digest}"

        # 2. Per-project Cache Lookup. `max_tokens`, `stop`, `seed`, `tools`... change the answer: part of the key (S-5).
        cache_params = {"max_tokens": max_tokens, **kwargs}
        cache_mode = getattr(virtual_key, "cache_mode", None) or "exact"  # G2: off, exact (default) or semantic
        accept = self._cache_filter(virtual_key, candidates)
        cached = None
        hit_kind: Literal["HIT", "SEMANTIC"] = "HIT"
        similarity: float | None = None
        embedding: tuple[float, ...] | None = None
        sem_text: str | None = None
        sem_ctx: str | None = None
        if cache_mode != "off":
            cached = self.cache.get(
                model=cache_model_key,
                messages=messages,
                temperature=temperature,
                project_id=project_id,
                params=cache_params,
                accept=accept,
            )
        if cached is None and cache_mode == "semantic" and self.semantic_cache is not None:
            sem = self.semantic_cache
            sem_text = eligible_text(messages, temperature, cache_params)
            if sem_text is None:
                sem.stats.skipped += 1
            else:
                sem_ctx = semantic_context_key(
                    project_id, cache_model_key, messages, temperature, cache_params,
                    scope=f"{getattr(virtual_key, 'id', '')}|{kwargs.get('user', '')}",
                )
                embedding = await sem.embed(sem_text, project_id)  # a failure is a counted cache error, never a 5xx
                if embedding is not None:
                    match = sem.find(
                        project_id, sem_ctx, embedding, sem_text,
                        usable=lambda k: self.cache.get_by_key(k, project_id, accept, count=False) is not None,
                    )
                    if match is not None:
                        cached = self.cache.get_by_key(match.key, project_id, accept)
                        if cached is not None:
                            hit_kind, similarity = "SEMANTIC", match.similarity
        if cached is not None:
            latency_ms = max(0.1, (time.monotonic() - req_start) * 1000.0)
            self._latencies.append(latency_ms)

            usage = cached.get("usage", {})
            p_tokens = usage.get("prompt_tokens", 0)
            c_tokens = usage.get("completion_tokens", 0)
            tot_tokens = usage.get("total_tokens", p_tokens + c_tokens)
            cost = compute_cost(log_model, input_tokens=p_tokens, output_tokens=c_tokens)

            was_simulated = bool((cached.get("x_matrix") or {}).get("simulated", False))
            cached["x_matrix"] = {
                "simulated": was_simulated,
                "provider": "cache",
                "cache": hit_kind,
            }
            if similarity is not None:
                cached["x_matrix"]["cache_similarity"] = similarity

            # Reconcile tokens to 0 for cache hit (counts against RPM, zero new tokens, no spend), and the log row
            hit_log = {
                "project_id": project_id,
                "route": route,
                "model": log_model,
                "provider": "cache",
                "status": "CACHE_HIT",
                "latency_ms": latency_ms,
                "prompt_tokens": p_tokens,
                "completion_tokens": c_tokens,
                "total_tokens": tot_tokens,
                "cost_usd": cost,
                "simulated": was_simulated,
                "cache_similarity": similarity,
                **_route_log(pick, trace),
            }
            if trace is not None:
                trace.record(hit_log)
            await self._settle(project_id, windows, est_tokens, 0, virtual_key, charge=False, log=hit_log)
            return cached, hit_kind, "cache"

        # 3. Provider Dispatch with Cascading Fallback (or explicit provider)
        not_configured_errors: list[ProviderNotConfiguredError] = []
        other_errors: list[str] = []
        busy_errors: list[ProviderBusyError] = []
        attempt = 0
        provider_failures = 0  # calls that reached a provider and failed (not busy, breaker or unconfigured)

        for provider_name, upstream_model in candidates:
            prov = self.providers.get(provider_name)
            if prov is None:
                continue

            # Project-isolated circuit breaker check
            cb = self.get_circuit_breaker(project_id, provider_name, upstream_model if pick is not None else None)
            if not cb.can_execute():
                other_errors.append(
                    f"{provider_name}: Circuit breaker is {cb.state} (blocked)"
                )
                continue

            filtered_kwargs, warnings = filter_provider_params(prov.allowed_params, kwargs)
            provider_start = time.monotonic()
            try:
                with self._project_context(project_id):
                    response = await prov.complete(
                        messages=messages,
                        model=upstream_model,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        **filtered_kwargs,
                    )
            except ProviderNotConfiguredError as exc:
                # Nothing was called: like an open breaker, it does not make the next provider a fallback
                # (Z1, ciclo 4: the default order without an OpenAI key marked every answer FALLBACK and hid
                # its latency from the M1 percentiles).
                not_configured_errors.append(exc)
                continue
            except ProviderExecutionError as exc:
                if exc.trips_circuit_breaker:
                    cb.record_failure()
                sanitized = sanitize_provider_error(exc)
                other_errors.append(f"{provider_name}: {sanitized}")
                attempt += 1
                if isinstance(exc, ProviderBusyError):
                    # Healthy but saturated (Z1-M7): not a failure of the provider, so no ATTEMPT_ERROR.
                    busy_errors.append(exc)
                    continue
                provider_failures += 1
                await self._record_attempt_error(
                    project_id, route, provider, provider_name, upstream_model, prov, provider_start, sanitized, trace
                )
                continue
            except Exception as exc:  # noqa: BLE001 - resilience layer catches provider failure to trigger fallback
                cb.record_failure()
                sanitized = sanitize_provider_error(exc)
                other_errors.append(f"{provider_name}: {sanitized}")
                attempt += 1
                provider_failures += 1
                await self._record_attempt_error(
                    project_id, route, provider, provider_name, upstream_model, prov, provider_start, sanitized, trace
                )
                continue

            call_latency_ms = (time.monotonic() - provider_start) * 1000.0
            total_latency_ms = (time.monotonic() - req_start) * 1000.0

            prov.record_latency(call_latency_ms)
            cb.record_success()
            self._latencies.append(total_latency_ms)

            p_tokens, c_tokens, tot_tokens, usage_estimated = usage_or_estimate(
                response.get("usage"), prompt_tokens=prompt_est, completion=completion_text(response)
            )
            if usage_estimated:
                response["usage"] = {
                    "prompt_tokens": p_tokens,
                    "completion_tokens": c_tokens,
                    "total_tokens": tot_tokens,
                }
            else:
                # Tolerant like usage_or_estimate: a provider's `total_tokens: null` (or junk) must not turn a
                # paid, successful call into a 500 with no log (Z1, ciclo 4; F-4 residue).
                raw_total = (response.get("usage") or {}).get("total_tokens")
                try:
                    tot_tokens = max(0, int(raw_total)) if raw_total is not None else p_tokens + c_tokens
                except (TypeError, ValueError):
                    tot_tokens = p_tokens + c_tokens
            cost = compute_cost(
                billing_model(provider_name, upstream_model), input_tokens=p_tokens, output_tokens=c_tokens
            )

            is_simulated = bool(prov.is_simulated or provider_name == "mock")
            x_matrix: dict[str, Any] = {
                "simulated": is_simulated,
                "provider": provider_name,
                "cache": "MISS",
            }
            if usage_estimated:
                x_matrix["usage_estimated"] = True
            if warnings:
                x_matrix["warnings"] = warnings
            response["x_matrix"] = x_matrix

            # Store in project-isolated cache (`cache_mode: off` keys neither read nor write it)
            try:
                stored_key = None if cache_mode == "off" else self.cache.set(
                    model=cache_model_key,
                    messages=messages,
                    temperature=temperature,
                    response=response,
                    prompt_tokens=p_tokens,
                    completion_tokens=c_tokens,
                    project_id=project_id,
                    params=cache_params,
                    origin_provider=provider_name,
                    origin_model=upstream_model,
                )
                if stored_key is not None and embedding is not None and sem_text and sem_ctx and self.semantic_cache:
                    self.semantic_cache.add(project_id, sem_ctx, embedding, sem_text, stored_key)
            except Exception:  # noqa: BLE001 - a cache that cannot store is not a failed call
                _log.exception("gateway: the answer could not be stored in the cache")

            # Reconcile actual tokens in shared rate-limit windows, charge the key, log (off event loop)
            status: Literal["DIRECT", "FALLBACK"] = "DIRECT" if attempt == 0 else "FALLBACK"
            answer_log = {
                "project_id": project_id,
                "route": route,
                "model": upstream_model,
                "provider": provider_name,
                "status": status,
                "latency_ms": total_latency_ms,
                "prompt_tokens": p_tokens,
                "completion_tokens": c_tokens,
                "total_tokens": tot_tokens,
                "cost_usd": cost,
                "simulated": is_simulated,
                **_route_log(pick, trace),
            }
            if trace is not None:
                trace.record(answer_log)
            await self._settle_best_effort(
                project_id, windows, est_tokens, tot_tokens, virtual_key, cost_usd=cost, log=answer_log
            )

            return response, "MISS", provider_name

        # All providers failed: the reservation goes back (the RPM count stays) with the ERROR row
        total_latency_ms = (time.monotonic() - req_start) * 1000.0
        await self._raise_all_failed(
            project_id=project_id,
            route=route,
            model=log_model,
            provider=provider,
            not_configured_errors=not_configured_errors,
            other_errors=other_errors,
            latency_ms=total_latency_ms,
            busy_errors=busy_errors,
            provider_failures=provider_failures,
            release=(windows, est_tokens, virtual_key),
            trace=trace,
            pick=pick,
        )
        raise AssertionError("unreachable")  # pragma: no cover

    async def _raise_all_failed(
        self,
        *,
        project_id: str,
        route: str,
        model: str,
        provider: str | None,
        not_configured_errors: list[ProviderNotConfiguredError],
        other_errors: list[str],
        latency_ms: float,
        busy_errors: list[ProviderBusyError] | None = None,
        provider_failures: int = 0,
        release: tuple[_Windows, int, VirtualKeyContext | None] | None = None,
        trace: CallTrace | None = None,
        pick: RoutePick | None = None,
    ) -> None:
        """Log the failure and raise 503 (`provider_not_configured` when nothing is configured), or
        429 with `Retry-After` when every provider that was tried only said it is saturated (R-1).

        The `ERROR` row names the explicit `provider` only when a call reached it and failed
        (`provider_failures > 0`). Blocked by an open breaker, not configured or only saturated
        (`ProviderBusyError`), nothing failed at the provider: the row goes to `provider="none"`, like a
        cascade, so the M1 availability of a healthy provider does not drop (Z1-M7).

        `release` (`windows, est_tokens, virtual_key`) hands the admission's reservation back in the same
        transaction as the `ERROR` row (R1 of ciclo 7, G1-L2: before, the release and the row were two)."""
        provider = provider if provider is not None and provider_failures > 0 else None
        exc: HTTPException
        if not_configured_errors and not other_errors:
            missing_vars = [e.env_var for e in not_configured_errors]
            err_msg = "; ".join(str(e) for e in not_configured_errors)
            error_sanitized = f"provider_not_configured: {err_msg}"[:500]
            exc = HTTPException(
                status_code=503,
                detail={
                    "code": "provider_not_configured",
                    "message": (
                        f"No configured LLM provider available ({err_msg}). "
                        "Set the required provider API key environment variable or explicitly request provider='mock'."
                    ),
                    "missing_env_vars": missing_vars,
                },
            )
        else:
            all_errs = [str(e) for e in not_configured_errors] + other_errors
            err_msg = "All LLM providers unavailable: " + "; ".join(all_errs)
            error_sanitized = sanitize_provider_error(err_msg)[:500]
            busy = busy_errors or []
            if busy and len(busy) == len(other_errors):
                retry_after = max(e.retry_after for e in busy)
                exc = HTTPException(
                    status_code=429,
                    detail={"code": "local_model_busy", "message": str(busy[0]), "retry_after": retry_after},
                    headers={"Retry-After": str(retry_after)},
                )
            else:
                exc = HTTPException(status_code=503, detail=err_msg)
        log = {
            "project_id": project_id,
            "route": route,
            "model": model,
            "provider": provider or "none",
            "status": "ERROR",
            "latency_ms": latency_ms,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "cost_usd": 0.0,
            "simulated": False,
            "error_sanitized": error_sanitized,
            **_route_log(pick, trace),
        }
        if trace is not None:
            trace.record(log)
        if release is None:
            await run_in_threadpool(self._record_log, **log)
        else:
            windows, est_tokens, virtual_key = release
            await self._settle(project_id, windows, est_tokens, 0, virtual_key, charge=False, log=log)
        raise exc

    # --- streaming -------------------------------------------------------------------------------

    async def open_chat_stream(
        self,
        project_id: str,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float = 0.7,
        max_tokens: int | None = None,
        provider: str | None = None,
        route: str = "/api/v1/gateway/chat/completions",
        virtual_key: VirtualKeyContext | None = None,
        trace_parent: TraceParent | None = None,
        sticky_key: str | None = None,
        **kwargs: Any,
    ) -> GatewayStream:
        """Admit the request and open the upstream stream of the first provider that answers 2xx.

        Fallback happens only before the first byte. The cache is bypassed (`x-matrix-cache: BYPASS`).
        The returned stream finalizes (rate-limit reconciliation, request log, key spend, circuit
        breaker, and the call's span with its TTFT, X1) once, after it ends, without holding a DB
        connection while it is open."""
        trace = self._begin_trace(
            project_id, route, model, messages, virtual_key, trace_parent, stream=True,
            params={"temperature": temperature, "max_tokens": max_tokens, **kwargs},
        )
        try:
            stream = await self._open_chat_stream(
                project_id, model, messages, temperature, max_tokens, provider, route, virtual_key, trace,
                trace_parent, sticky_key, kwargs,
            )
        except BaseException as exc:
            if trace is not None:
                status, message = _trace_error(exc)
                trace.finish(error_status=status, error_message=message)
            raise
        if trace is not None:
            trace.cache("BYPASS")
            trace.served(stream.served)
            stream.trace = _trace_ids(trace)
        return stream

    async def _open_chat_stream(
        self,
        project_id: str,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float,
        max_tokens: int | None,
        provider: str | None,
        route: str,
        virtual_key: VirtualKeyContext | None,
        trace: CallTrace | None,
        trace_parent: TraceParent | None,
        sticky_key: str | None,
        kwargs: dict[str, Any],
    ) -> GatewayStream:
        self._validate_caps(max_tokens, kwargs)
        target = await self._resolve_target(
            project_id, model, provider, virtual_key,
            route=route, messages=messages, sticky_key=sticky_key, trace_parent=trace_parent, trace=trace,
        )
        model, provider, candidates = target.model, target.provider, target.candidates
        log_model = candidates[0][1] if len(candidates) == 1 else model
        streamable = [(p, m) for p, m in candidates if p in self.providers and self.providers[p].supports_stream]
        if not streamable:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "stream_not_supported",
                    "message": f"Streaming (SSE) is not supported by provider '{candidates[0][0] if candidates else provider}'.",
                },
            )

        self._check_key_pricing(virtual_key, streamable)
        max_tokens = self._budget_max_tokens(virtual_key, max_tokens)
        prompt_est = estimate_messages_tokens(messages)
        completion_reserve = max_tokens or DEFAULT_COMPLETION_RESERVE
        est_tokens = prompt_est + completion_reserve
        windows = await self._admit(
            project_id, est_tokens, virtual_key, self._reserve_estimate(virtual_key, streamable, prompt_est, completion_reserve)
        )
        try:
            stream = await self._open_stream_admitted(
                project_id=project_id,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                provider=provider,
                route=route,
                virtual_key=virtual_key,
                kwargs=kwargs,
                streamable=streamable,
                log_model=log_model,
                prompt_est=prompt_est,
                est_tokens=est_tokens,
                windows=windows,
                trace=trace,
                pick=target.pick,
            )
        except BaseException:
            await self._release_unsettled(project_id, windows, est_tokens, virtual_key)  # F-13
            raise
        extra = target.x_matrix()
        stream.served, stream.route = extra.get("served"), extra.get("route")
        return stream

    async def _open_stream_admitted(
        self,
        *,
        project_id: str,
        messages: list[dict[str, Any]],
        temperature: float,
        max_tokens: int | None,
        provider: str | None,
        route: str,
        virtual_key: VirtualKeyContext | None,
        kwargs: dict[str, Any],
        streamable: list[tuple[str, str]],
        log_model: str,
        prompt_est: int,
        est_tokens: int,
        windows: _Windows,
        trace: CallTrace | None = None,
        pick: RoutePick | None = None,
    ) -> GatewayStream:
        req_start = time.monotonic()

        not_configured_errors: list[ProviderNotConfiguredError] = []
        other_errors: list[str] = []
        busy_errors: list[ProviderBusyError] = []
        attempt = 0
        provider_failures = 0  # calls that reached a provider and failed (not busy, breaker or unconfigured)
        for provider_name, upstream_model in streamable:
            prov = self.providers[provider_name]
            cb = self.get_circuit_breaker(project_id, provider_name, upstream_model if pick is not None else None)
            if not cb.can_execute():
                other_errors.append(f"{provider_name}: Circuit breaker is {cb.state} (blocked)")
                continue
            filtered_kwargs, warnings = filter_provider_params(prov.allowed_params, kwargs)
            provider_start = time.monotonic()
            try:
                with self._project_context(project_id):
                    upstream = await prov.open_stream(
                        messages=messages,
                        model=upstream_model,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        **filtered_kwargs,
                    )
            except ProviderNotConfiguredError as exc:
                # Nothing was called: like an open breaker, it does not make the next provider a fallback
                # (Z1, ciclo 4: the default order without an OpenAI key marked every answer FALLBACK and hid
                # its latency from the M1 percentiles).
                not_configured_errors.append(exc)
                continue
            except Exception as exc:  # noqa: BLE001 - fallback to the next provider
                if not isinstance(exc, ProviderExecutionError) or exc.trips_circuit_breaker:
                    cb.record_failure()
                sanitized = sanitize_provider_error(exc)
                other_errors.append(f"{provider_name}: {sanitized}")
                attempt += 1
                if isinstance(exc, ProviderBusyError):  # the local gate is full (D2): 429, not 503
                    busy_errors.append(exc)  # healthy, only saturated: no ATTEMPT_ERROR (Z1-M7)
                    continue
                provider_failures += 1
                await self._record_attempt_error(
                    project_id, route, provider, provider_name, upstream_model, prov, provider_start, sanitized, trace
                )
                continue

            is_simulated = bool(prov.is_simulated or provider_name == "mock")
            fallback = attempt > 0
            finalize = self._stream_finalizer(
                project_id=project_id,
                route=route,
                model=upstream_model,
                provider_name=provider_name,
                simulated=is_simulated,
                fallback=fallback,
                windows=windows,
                est_tokens=est_tokens,
                virtual_key=virtual_key,
                circuit_breaker=cb,
                provider=prov,
                trace=trace,
                pick=pick,
            )
            return GatewayStream(
                upstream,
                provider_name=provider_name,
                model=upstream_model,
                simulated=is_simulated,
                prompt_tokens_estimate=prompt_est,
                finalize=finalize,
                sanitize=lambda exc: sanitize_provider_error(exc),
                warnings=warnings,
                fallback=fallback,
                started_at=req_start,
            )

        await self._raise_all_failed(
            project_id=project_id,
            route=route,
            model=log_model,
            provider=provider,
            not_configured_errors=not_configured_errors,
            other_errors=other_errors,
            latency_ms=(time.monotonic() - req_start) * 1000.0,
            busy_errors=busy_errors,
            provider_failures=provider_failures,
            release=(windows, est_tokens, virtual_key),
            trace=trace,
            pick=pick,
        )
        raise AssertionError("unreachable")  # pragma: no cover

    def _stream_finalizer(
        self,
        *,
        project_id: str,
        route: str,
        model: str,
        provider_name: str,
        simulated: bool,
        fallback: bool,
        windows: _Windows,
        est_tokens: int,
        virtual_key: VirtualKeyContext | None,
        circuit_breaker: CircuitBreaker,
        provider: BaseProvider,
        trace: CallTrace | None = None,
        pick: RoutePick | None = None,
    ):
        async def finalize(out: StreamOutcome) -> None:
            if out.outcome == "ok":
                circuit_breaker.record_success()
                provider.record_latency(out.latency_ms)
                status: LogStatus = "FALLBACK" if fallback else "DIRECT"
            elif out.outcome == "error":
                if out.trips_circuit_breaker:
                    circuit_breaker.record_failure()
                status = "ERROR"
            else:
                status = "CANCELLED"
            self._latencies.append(out.latency_ms)
            cost = compute_cost(
                billing_model(provider_name, model), input_tokens=out.prompt_tokens, output_tokens=out.completion_tokens
            )
            stream_log = {
                "project_id": project_id,
                "route": route,
                "model": model,
                "provider": provider_name,
                "status": status,
                "latency_ms": out.latency_ms,
                "prompt_tokens": out.prompt_tokens,
                "completion_tokens": out.completion_tokens,
                "total_tokens": out.total_tokens,
                "cost_usd": cost,
                "simulated": simulated,
                "error_sanitized": (out.error or "")[:500] or None,
                "ttft_ms": out.ttft_ms,
                **_route_log(pick, trace),
            }
            if trace is not None:
                # Queued before the settlement: the span never waits on the database (X1).
                trace.record(stream_log)
                trace.finish(output_text=out.output_text, output_tool_calls=out.output_tool_calls, ttft_ms=out.ttft_ms)
            # Tokens produced before an error or a disconnect still count (and are charged).
            await self._settle_best_effort(
                project_id, windows, est_tokens, out.total_tokens, virtual_key, cost_usd=cost, log=stream_log
            )

        return finalize

    # --- embeddings ------------------------------------------------------------------------------

    async def route_embeddings(
        self,
        project_id: str,
        model: str,
        inputs: list[str],
        provider: str | None = None,
        route: str = "/api/v1/gateway/embeddings",
        virtual_key: VirtualKeyContext | None = None,
        **kwargs: Any,
    ) -> tuple[dict[str, Any], str]:
        """OpenAI-compatible embeddings: local models go to `ollama`, others to `openai`
        (explicit `provider` wins). No cache and no cross-provider fallback (vectors of different
        models are not interchangeable)."""
        if not inputs or len(inputs) > MAX_EMBEDDING_INPUTS:
            raise HTTPException(
                status_code=422,
                detail={"code": "invalid_input", "message": f"input must have 1 to {MAX_EMBEDDING_INPUTS} items."},
            )
        served = await self._resolve_served(project_id, model, provider)
        if served is None and provider is None and not ("ollama" in self.providers and is_local_model_request(model)):
            provider = "openai"
        candidates = self._candidates(model, provider, kind="embedding", served=served)
        candidates = self._check_key_model(virtual_key, model, candidates)
        provider_name, upstream_model = candidates[0]
        prov = self.providers[provider_name]
        if not prov.supports_embeddings:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "embeddings_not_supported",
                    "message": f"Provider '{provider_name}' does not serve embeddings.",
                },
            )
        self._check_key_pricing(virtual_key, candidates)
        est_tokens = estimate_input_tokens(inputs)
        windows = await self._admit(
            project_id, est_tokens, virtual_key, self._reserve_estimate(virtual_key, candidates, est_tokens, 0)
        )
        try:
            result, provider_used = await self._embed_admitted(
                project_id=project_id,
                inputs=inputs,
                route=route,
                virtual_key=virtual_key,
                kwargs=kwargs,
                prov=prov,
                provider_name=provider_name,
                upstream_model=upstream_model,
                est_tokens=est_tokens,
                windows=windows,
            )
        except BaseException:
            await self._release_unsettled(project_id, windows, est_tokens, virtual_key)  # F-13
            raise
        if served is not None:
            result["x_matrix"] = {**(result.get("x_matrix") or {}), "served": served_info(model, served)}
        return result, provider_used

    async def _embed_admitted(
        self,
        *,
        project_id: str,
        inputs: list[str],
        route: str,
        virtual_key: VirtualKeyContext | None,
        kwargs: dict[str, Any],
        prov: BaseProvider,
        provider_name: str,
        upstream_model: str,
        est_tokens: int,
        windows: _Windows,
    ) -> tuple[dict[str, Any], str]:
        req_start = time.monotonic()
        cb = self.get_circuit_breaker(project_id, provider_name)
        errors: list[ProviderNotConfiguredError] = []
        other: list[str] = []
        busy: list[ProviderBusyError] = []
        failed = 0
        if not cb.can_execute():
            other.append(f"{provider_name}: Circuit breaker is {cb.state} (blocked)")
        else:
            filtered, warnings = filter_provider_params(EMBEDDING_ALLOWED_PARAMS, kwargs)
            try:
                with self._project_context(project_id):
                    data = await prov.embed(upstream_model, inputs, **filtered)
            except ProviderNotConfiguredError as exc:
                errors.append(exc)
            except ProviderExecutionError as exc:
                if exc.trips_circuit_breaker:
                    cb.record_failure()
                if isinstance(exc, ProviderBusyError):
                    busy.append(exc)
                else:
                    failed += 1
                other.append(f"{provider_name}: {sanitize_provider_error(exc)}")
            except Exception as exc:  # noqa: BLE001
                cb.record_failure()
                failed += 1
                other.append(f"{provider_name}: {sanitize_provider_error(exc)}")
            else:
                cb.record_success()
                latency_ms = (time.monotonic() - req_start) * 1000.0
                prov.record_latency(latency_ms)
                usage = data.get("usage") or {}
                p_tokens = int(usage.get("prompt_tokens") or 0)
                estimated = False
                if p_tokens <= 0:
                    p_tokens = est_tokens
                    estimated = True
                data["usage"] = {"prompt_tokens": p_tokens, "total_tokens": p_tokens}
                cost = compute_cost(upstream_model, input_tokens=p_tokens, output_tokens=0)
                is_simulated = bool(prov.is_simulated or provider_name == "mock")
                x_matrix: dict[str, Any] = {"simulated": is_simulated, "provider": provider_name, "cache": "BYPASS"}
                if estimated:
                    x_matrix["usage_estimated"] = True
                if warnings:
                    x_matrix["warnings"] = warnings
                data["x_matrix"] = x_matrix
                data.setdefault("object", "list")
                data["model"] = upstream_model
                await self._settle_best_effort(
                    project_id,
                    windows,
                    est_tokens,
                    p_tokens,
                    virtual_key,
                    cost_usd=cost,
                    log={
                        "project_id": project_id,
                        "route": route,
                        "model": upstream_model,
                        "provider": provider_name,
                        "status": "DIRECT",
                        "latency_ms": latency_ms,
                        "prompt_tokens": p_tokens,
                        "completion_tokens": 0,
                        "total_tokens": p_tokens,
                        "cost_usd": cost,
                        "simulated": is_simulated,
                    },
                )
                return data, provider_name
        await self._raise_all_failed(
            project_id=project_id,
            route=route,
            model=upstream_model,
            provider=provider_name,
            not_configured_errors=errors,
            other_errors=other,
            latency_ms=(time.monotonic() - req_start) * 1000.0,
            busy_errors=busy,
            provider_failures=failed,
            release=(windows, est_tokens, virtual_key),
        )
        raise AssertionError("unreachable")  # pragma: no cover

    def _log_entry(
        self,
        *,
        project_id: str,
        route: str,
        model: str,
        provider: str,
        status: LogStatus,
        latency_ms: float,
        prompt_tokens: int,
        completion_tokens: int,
        total_tokens: int,
        cost_usd: float,
        simulated: bool = False,
        error_sanitized: str | None = None,
        ttft_ms: float | None = None,
        route_name: str | None = None,
        route_arm: str | None = None,
        trace_id: str | None = None,
        cache_similarity: float | None = None,
        log_id: str | None = None,  # the id its span already carries (`CallTrace.record`)
    ) -> GatewayRequestLog:
        now_dt = datetime.now(UTC)
        return GatewayRequestLog(
            id=log_id or f"gw-{uuid.uuid4().hex[:12]}",
            timestamp=now_dt.isoformat().replace("+00:00", "Z"),
            project_id=project_id,
            route=route,
            model=model,
            provider=provider,
            status=status,
            latency_ms=latency_ms,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            cost_usd=cost_usd,
            simulated=simulated,
            error_sanitized=error_sanitized,
            ttft_ms=ttft_ms,
            route_name=route_name,
            route_arm=route_arm,
            trace_id=trace_id,
            cache_similarity=cache_similarity,
        )

    @staticmethod
    def _log_values(log: GatewayRequestLog) -> dict[str, Any]:
        return {
            "id": log.id,
            "project_id": log.project_id,
            "ts": _parse_iso_utc(log.timestamp),
            "route": log.route,
            "model": log.model,
            "provider": log.provider,
            "status": log.status,
            "latency_ms": log.latency_ms,
            "input_tokens": log.prompt_tokens,
            "output_tokens": log.completion_tokens,
            "cost_usd": log.cost_usd,
            "cache_hit": (log.status == "CACHE_HIT"),
            "simulated": log.simulated,
            "error_sanitized": log.error_sanitized,
            "ttft_ms": log.ttft_ms,
            "route_name": log.route_name,
            "route_arm": log.route_arm,
            "trace_id": log.trace_id,
            "cache_similarity": log.cache_similarity,
        }

    @classmethod
    def _log_row(cls, log: GatewayRequestLog) -> GatewayRequest:
        return GatewayRequest(**cls._log_values(log))

    def _remember_log(self, log: GatewayRequestLog) -> None:
        with self._logs_lock:
            (self._attempt_logs if log.status == ATTEMPT_ERROR else self._logs).append(log)
        # Every request and every failed cascade attempt passes here once (M1, ciclo 7): no project or model.
        metrics.record_gateway_log(log.route, log.provider, log.status, log.latency_ms)

    def _record_log(self, **fields: Any) -> None:
        """Keeps the log in memory and, with a database, writes its row in a transaction of its own."""
        log = self._log_entry(**fields)
        self._remember_log(log)
        if self.session_factory is not None:
            with self.session_factory() as db:
                db.add(self._log_row(log))
                db.commit()
            self._maybe_cleanup_requests()

    def _maybe_cleanup_requests(self) -> None:
        if self.session_factory is None:
            return
        with self._cleanup_lock:
            self._write_counter += 1
            should_clean = (self._write_counter % max(1, self.cleanup_interval_requests)) == 0
        if should_clean:
            try:
                self.cleanup_expired_requests()
            except Exception:  # noqa: BLE001 - housekeeping must never fail (or re-log) a request already written
                _log.exception("gateway: cleanup of expired request logs failed")

    def cleanup_expired_requests(self) -> int:
        """Bounded opportunistic cleanup of `gateway_requests` older than `retention_days`."""
        if self.session_factory is None or self.retention_days <= 0:
            return 0
        cutoff = datetime.now(UTC) - timedelta(days=self.retention_days)
        with self.session_factory() as db:
            stale_ids = db.scalars(
                select(GatewayRequest.id)
                .where(GatewayRequest.ts < cutoff)
                .limit(self.cleanup_batch_size)
            ).all()
            if not stale_ids:
                return 0
            res = db.execute(delete(GatewayRequest).where(GatewayRequest.id.in_(stale_ids)))
            db.commit()
            return int(res.rowcount or 0)

    def get_stats(self, project_id: str | None = None) -> dict[str, Any]:
        """Returns aggregate gateway telemetry, strictly scoped to `project_id` when provided."""
        active_providers = len(self.providers)
        if project_id is not None:
            healthy_providers = sum(
                1
                for p in self.providers.values()
                if (cb := self._peek_circuit_breaker(project_id, p.name)) is None
                or cb.state != CircuitState.OPEN.value
            )
        else:
            healthy_providers = sum(
                1 for p in self.providers.values() if p.circuit_breaker.state != CircuitState.OPEN.value
            )

        if self.session_factory is not None:
            now_dt = datetime.now(UTC)
            cutoff_24h = now_dt - timedelta(hours=24)
            filters = [_REQUEST_ROW]
            if project_id is not None:
                filters.append(GatewayRequest.project_id == project_id)
            if self.retention_days > 0:
                filters.append(GatewayRequest.ts >= (now_dt - timedelta(days=self.retention_days)))

            with self.session_factory() as db:
                dialect = db.bind.dialect.name if db.bind is not None else "sqlite"
                agg_cols: list[Any] = [
                    func.count(GatewayRequest.id),
                    func.coalesce(
                        func.sum(case((GatewayRequest.cache_hit.is_(True), 1), else_=0)),
                        0,
                    ),
                    func.coalesce(
                        func.sum(
                            case(
                                (
                                    GatewayRequest.cache_hit.is_(True),
                                    GatewayRequest.input_tokens + GatewayRequest.output_tokens,
                                ),
                                else_=0,
                            )
                        ),
                        0,
                    ),
                    func.coalesce(
                        func.sum(
                            case(
                                (GatewayRequest.cache_hit.is_(True), GatewayRequest.cost_usd),
                                else_=0.0,
                            )
                        ),
                        0.0,
                    ),
                    func.coalesce(
                        func.sum(
                            case(
                                (
                                    and_(
                                        GatewayRequest.cache_hit.is_(False),
                                        GatewayRequest.status != "ERROR",
                                    ),
                                    GatewayRequest.cost_usd,
                                ),
                                else_=0.0,
                            )
                        ),
                        0.0,
                    ),
                    func.coalesce(func.avg(GatewayRequest.latency_ms), 0.0),
                    func.coalesce(
                        func.sum(
                            case(
                                (
                                    and_(
                                        GatewayRequest.status == "FALLBACK",
                                        GatewayRequest.ts >= cutoff_24h,
                                    ),
                                    1,
                                ),
                                else_=0,
                            )
                        ),
                        0,
                    ),
                ]
                if dialect == "postgresql":
                    agg_cols.extend(
                        [
                            func.coalesce(
                                func.percentile_cont(0.50).within_group(GatewayRequest.latency_ms),
                                0.0,
                            ),
                            func.coalesce(
                                func.percentile_cont(0.99).within_group(GatewayRequest.latency_ms),
                                0.0,
                            ),
                        ]
                    )

                agg_stmt = select(*agg_cols)
                if filters:
                    agg_stmt = agg_stmt.where(*filters)
                agg_row = db.execute(agg_stmt).one()

                total_requests = int(agg_row[0] or 0)
                cache_hits = int(agg_row[1] or 0)
                tokens_saved = int(agg_row[2] or 0)
                cost_saved = round(float(agg_row[3] or 0.0), 6)
                total_cost = round(float(agg_row[4] or 0.0), 6)
                avg_latency = round(float(agg_row[5] or 0.0), 2)
                fallback_events = int(agg_row[6] or 0)
                hit_rate = round(cache_hits / total_requests, 4) if total_requests > 0 else 0.0

                if dialect == "postgresql":
                    p50_latency = round(float(agg_row[7] or 0.0), 2)
                    p99_latency = round(float(agg_row[8] or 0.0), 2)
                elif total_requests > 0:
                    lat_stmt = select(GatewayRequest.latency_ms)
                    if filters:
                        lat_stmt = lat_stmt.where(*filters)
                    lat_stmt = lat_stmt.order_by(GatewayRequest.ts.desc()).limit(
                        max(1, int(self.stats_percentile_sample_size))
                    )
                    sample_latencies = sorted(float(v) for v in db.scalars(lat_stmt).all())
                    p50_latency = round(_percentile_from_sorted(sample_latencies, 0.50), 2)
                    p99_latency = round(_percentile_from_sorted(sample_latencies, 0.99), 2)
                else:
                    p50_latency = 0.0
                    p99_latency = 0.0
        else:
            now_dt = datetime.now(UTC)
            cutoff_24h = now_dt - timedelta(hours=24)
            with self._logs_lock:
                logs = [log for log in self._logs if project_id is None or log.project_id == project_id]
            total_requests = len(logs)
            cache_hits = sum(1 for log in logs if log.status == "CACHE_HIT")
            tokens_saved = sum(log.total_tokens for log in logs if log.status == "CACHE_HIT")
            cost_saved = round(sum(log.cost_usd for log in logs if log.status == "CACHE_HIT"), 6)
            total_cost = round(
                sum(log.cost_usd for log in logs if log.status not in ("CACHE_HIT", "ERROR")), 6
            )
            latencies = sorted(log.latency_ms for log in logs)
            fallback_events = sum(
                1
                for log in logs
                if log.status == "FALLBACK" and _parse_iso_utc(log.timestamp) >= cutoff_24h
            )
            hit_rate = round(cache_hits / total_requests, 4) if total_requests > 0 else 0.0
            avg_latency = round(sum(latencies) / len(latencies), 2) if latencies else 0.0
            p50_latency = round(_percentile_from_sorted(latencies, 0.50), 2) if latencies else 0.0
            p99_latency = round(_percentile_from_sorted(latencies, 0.99), 2) if latencies else 0.0

        return {
            "total_requests": total_requests,
            "cache_hits": cache_hits,
            "cache_hit_rate": hit_rate,
            "tokens_saved": tokens_saved,
            "cost_saved_usd": cost_saved,
            "saved_cost_usd": cost_saved,
            "total_cost_usd": total_cost,
            "avg_latency_ms": avg_latency,
            "latency_p50_ms": p50_latency,
            "latency_p99_ms": p99_latency,
            "active_providers": active_providers,
            "healthy_providers": healthy_providers,
            "fallback_events_24h": fallback_events,
        }

    def get_providers_status(self, project_id: str | None = None) -> list[dict[str, Any]]:
        """Returns health and per-project performance status of registered providers."""
        if project_id is None:
            return [provider.to_dict() for provider in self.providers.values()]

        # Compute per-project request counts and latencies in SQL so tenants never see each other's metrics
        counts: dict[str, int] = {}
        avg_latencies: dict[str, float] = {}
        if self.session_factory is not None:
            stmt = select(
                GatewayRequest.provider,
                func.count(GatewayRequest.id),
                func.coalesce(func.avg(GatewayRequest.latency_ms), 0.0),
            ).where(GatewayRequest.project_id == project_id, _REQUEST_ROW)
            if self.retention_days > 0:
                cutoff = datetime.now(UTC) - timedelta(days=self.retention_days)
                stmt = stmt.where(GatewayRequest.ts >= cutoff)
            stmt = stmt.group_by(GatewayRequest.provider)
            with self.session_factory() as db:
                for prov_name, cnt, avg_lat in db.execute(stmt).all():
                    counts[str(prov_name)] = int(cnt or 0)
                    avg_latencies[str(prov_name)] = float(avg_lat or 0.0)
        else:
            latency_sums: dict[str, float] = {}
            with self._logs_lock:
                logs_snapshot = list(self._logs)
            for log in logs_snapshot:
                if log.project_id == project_id:
                    counts[log.provider] = counts.get(log.provider, 0) + 1
                    latency_sums[log.provider] = latency_sums.get(log.provider, 0.0) + log.latency_ms
            for prov_name, cnt in counts.items():
                avg_latencies[prov_name] = (latency_sums[prov_name] / cnt) if cnt > 0 else 0.0

        result: list[dict[str, Any]] = []
        for provider in self.providers.values():
            c = counts.get(provider.name, 0)
            avg_lat = avg_latencies.get(provider.name, 0.0)
            cb = self._peek_circuit_breaker(project_id, provider.name)
            result.append(
                provider.to_dict(
                    total_requests=c,
                    avg_latency_ms=avg_lat,
                    circuit_breaker=cb,
                    scoped=True,
                )
            )
        return result

    def get_rules(self, project_id: str | None = None) -> list[dict[str, Any]]:
        """Returns active gateway routing rules scoped to the project's rate limits."""
        rpm_limit = (
            self.rate_limiter.get_limits(project_id)[0]
            if project_id is not None
            else self.rate_limiter.default_rpm
        )
        return [
            {
                "id": "rule-tier-frontier",
                "name": "Frontier Production Cascade",
                "description": (
                    "Primary OpenAI GPT-4o routing with automatic Anthropic Claude 3.5 Sonnet "
                    "failover and project-isolated caching."
                ),
                "match_pattern": "gpt-4*",
                "primary_provider": "openai",
                "primary_model": "gpt-4o",
                "fallback_chain": ["anthropic/claude-3-5-sonnet-20241022"],
                "normalized_cache_enabled": self.cache.enable_normalized_cache,
                "cache_similarity_threshold": 0.95,
                "rate_limit_rpm": rpm_limit,
                "retry_count": 2,
                "timeout_ms": 30000,
                "is_active": True,
            },
            {
                "id": "rule-tier-claude",
                "name": "Anthropic Direct & Failover",
                "description": (
                    "Routes Claude model family requests to Anthropic with OpenAI GPT-4o "
                    "cascading fallback."
                ),
                "match_pattern": "claude-*",
                "primary_provider": "anthropic",
                "primary_model": "claude-3-5-sonnet-20241022",
                "fallback_chain": ["openai/gpt-4o"],
                "normalized_cache_enabled": self.cache.enable_normalized_cache,
                "cache_similarity_threshold": 0.95,
                "rate_limit_rpm": rpm_limit,
                "retry_count": 2,
                "timeout_ms": 30000,
                "is_active": True,
            },
            {
                "id": "rule-local-ollama",
                "name": "Local models (Ollama)",
                "description": (
                    "Local model names (ollama/<name>, 'local', or a model the operator allows locally) "
                    "go to the local server only, never to a paid API; no cross-provider fallback."
                ),
                "match_pattern": "ollama/*",
                "primary_provider": "ollama",
                "primary_model": get_local_model_settings().local_chat_model,
                "fallback_chain": [],
                "normalized_cache_enabled": self.cache.enable_normalized_cache,
                "cache_similarity_threshold": 0.95,
                "rate_limit_rpm": rpm_limit,
                "retry_count": 0,
                "timeout_ms": 300000,
                "is_active": "ollama" in self.providers,
            },
        ]

    def get_logs(
        self, limit: int = 50, project_id: str | None = None, request_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Returns the most recent request audit logs (strictly filtered by project_id), or only the one asked for."""
        safe_limit = max(1, min(int(limit), 1000))
        if self.session_factory is not None:
            with self.session_factory() as db:
                stmt = select(GatewayRequest).where(_REQUEST_ROW)
                if project_id is not None:
                    stmt = stmt.where(GatewayRequest.project_id == project_id)
                if request_id is not None:
                    stmt = stmt.where(GatewayRequest.id == request_id)
                stmt = stmt.order_by(GatewayRequest.ts.desc()).limit(safe_limit)
                rows = db.scalars(stmt).all()
            return [_row_to_log_dict(r) for r in rows]

        with self._logs_lock:
            all_logs = list(self._logs)
        if project_id is not None:
            all_logs = [log for log in all_logs if log.project_id == project_id]
        if request_id is not None:
            all_logs = [log for log in all_logs if log.id == request_id]
        all_logs.reverse()
        return [log.to_dict() for log in all_logs[:safe_limit]]

    def reset(self) -> None:
        """Resets telemetry, cache, rate limits, and provider states (for testing)."""
        self.cache.clear()
        self.cache.reset_stats()
        self.rate_limiter.reset()
        with self._logs_lock:
            self._logs.clear()
            self._attempt_logs.clear()
        self._latencies.clear()
        with self._cb_lock:
            self._circuit_breakers.clear()
        for p in self.providers.values():
            p.circuit_breaker.reset()
            p._latencies.clear()
            p._total_requests = 0
            p._successful_requests = 0
            p._failed_requests = 0
        if self.session_factory is not None:
            with self.session_factory() as db:
                db.execute(delete(GatewayRequest))
                db.commit()


# Global router instance for default injection
_default_router: GatewayRouter | None = None


def get_default_gateway_router() -> GatewayRouter:
    global _default_router
    if _default_router is None:
        _default_router = GatewayRouter()
    return _default_router
