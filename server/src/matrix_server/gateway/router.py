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

The parts live beside this file: `errors.py`, `providers.py`, `targets.py` (what a call calls), `admission.py` (limits and
budgets), `request_log.py` and `router_stats.py`. This one keeps the flow of a call: chat, stream and embeddings. The names
other modules import from here are still here (`__all__`).
"""

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict, deque
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Literal

from fastapi import HTTPException
from sqlalchemy import delete
from sqlalchemy.orm import Session, sessionmaker
from starlette.concurrency import run_in_threadpool

from matrix_server.gateway.admission import DEFAULT_COMPLETION_RESERVE, AdmissionMixin, _Windows
from matrix_server.gateway.cache import GatewayCache
from matrix_server.gateway.circuit_breaker import CircuitBreaker
from matrix_server.gateway.errors import (
    ProviderBadAnswerError,
    ProviderBusyError,
    ProviderExecutionError,
    ProviderNotConfiguredError,
    _trace_error,
    sanitize_provider_error,
)
from matrix_server.gateway.local_catalog import current_project_id, is_local_model_request
from matrix_server.gateway.models import GatewayRequest
from matrix_server.gateway.providers import (
    EMBEDDING_ALLOWED_PARAMS,
    OPENAI_ALLOWED_PARAMS,
    AnthropicProvider,
    BaseProvider,
    MockProvider,
    OpenAIProvider,
    billing_model,
    filter_provider_params,
)
from matrix_server.gateway.rate_limiter import GatewayRateLimiter
from matrix_server.gateway.request_log import (
    ATTEMPT_ERROR,
    GatewayRequestLog,
    LogStatus,
    RequestLogMixin,
    _parse_iso_utc,
)
from matrix_server.gateway.router_stats import RouterStatsMixin
from matrix_server.gateway.routes import RoutePick
from matrix_server.gateway.semantic_cache import SemanticCache, eligible_text
from matrix_server.gateway.semantic_cache import context_key as semantic_context_key
from matrix_server.gateway.served import served_info
from matrix_server.gateway.streaming import GatewayStream, StreamOutcome
from matrix_server.gateway.targets import TargetsMixin, _route_log
from matrix_server.gateway.tokens import (
    completion_text,
    estimate_input_tokens,
    estimate_messages_tokens,
    usage_or_estimate,
)
from matrix_server.gateway.tracing import CallTrace, GatewayTracer, TraceParent
from matrix_server.gateway.virtual_keys import VirtualKeyContext
from matrix_server.pricing import compute_cost

__all__ = [
    "ATTEMPT_ERROR",
    "OPENAI_ALLOWED_PARAMS",
    "AnthropicProvider",
    "BaseProvider",
    "GatewayRequestLog",
    "GatewayRouter",
    "MockProvider",
    "OpenAIProvider",
    "ProviderBadAnswerError",
    "ProviderBusyError",
    "ProviderExecutionError",
    "ProviderNotConfiguredError",
    "_parse_iso_utc",
    "filter_provider_params",
    "get_default_gateway_router",
    "sanitize_provider_error",
]

MAX_EMBEDDING_INPUTS = 256
_log = logging.getLogger(__name__)


def _trace_ids(trace: CallTrace) -> dict[str, str]:
    return {"trace_id": trace.trace_id, "span_id": trace.span_id}


def _tool_calls(response: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        calls = ((response.get("choices") or [{}])[0].get("message") or {}).get("tool_calls")
    except (AttributeError, IndexError, TypeError):
        return []
    return [c for c in calls if isinstance(c, dict)] if isinstance(calls, list) else []


@dataclass
class GatewayRouter(TargetsMixin, AdmissionMixin, RequestLogMixin, RouterStatsMixin):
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
