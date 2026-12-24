"""Side-by-side playground (P1, ciclo 10; plan `docs/atlas/2026-12-19-ciclo10/plan.md`).

One request (the messages of a real span, a prompt version rendered with variables, or messages given as they
are) runs on up to four models through the gateway, and each answer comes back with its output, tokens, latency
and time to first token. The web part is W1 (AND-126); the API is `api/playground.py`.

Local only (rule of 2026-12-19: everything runs on the Mac, at no cost): a model is accepted when the gateway
sends it to the local model server (an Ollama tag the operator allows, `ollama/<name>`, `local`, or a registry
reference `matrix/<model>@<alias>`), or to a provider labelled simulated (the `mock` provider, and the fake
providers of the tests), whose answers come back with `simulated: true`. A paid provider (`openai`,
`anthropic`, or a model name that would fall back to them) is refused with 422 before anything is called.

Calls go one model at a time by default: the local model server answers one request at a time on the Mac
(measured in ciclo 7), so running four at once only makes each wait and the timings meaningless. The operator
may raise it with `MATRIX_PLAYGROUND_MAX_PARALLEL`. Each model has its own time limit; a model that fails, times
out or is refused by the gateway gets `status: "error"` or `"timeout"` with a sanitized message, and the others
still run.

Each call goes through the gateway's normal path (admission, rate limits, the request log with the route
`/api/v1/playground/runs`, circuit breakers), streamed so the time to first token is measured where the model
answers; a provider that cannot stream is called buffered and has no TTFT.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any

import anyio
from fastapi import HTTPException
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from matrix_server.domain.spans import Span
from matrix_server.gateway.local_catalog import is_local_model_request, resolve_local_model
from matrix_server.gateway.router import GatewayRouter, sanitize_provider_error
from matrix_server.gateway.served import is_served_ref

ROUTE = "/api/v1/playground/runs"
MAX_MODELS = 4
MAX_TIMEOUT_SECONDS = 600.0
MAX_ERROR_CHARS = 500
# Span attribute where OpenInference instrumentations record the variables a prompt template was filled with.
SPAN_VARIABLES_ATTRIBUTE = "llm.prompt_template.variables"


class PlaygroundSettings(BaseSettings):
    """Operator settings of the playground. Never derived from request data."""

    model_config = SettingsConfigDict(env_prefix="MATRIX_PLAYGROUND_")

    # The local model server answers one request at a time on the Mac (ciclo 7): one model at a time.
    max_parallel: int = Field(default=1, ge=1, le=MAX_MODELS)
    timeout_seconds: float = Field(default=120.0, gt=0, le=MAX_TIMEOUT_SECONDS)


@dataclass(frozen=True)
class Target:
    """One model of a run, after the local-only check."""

    model: str
    provider: str | None  # as requested (None: the gateway picks the local server by the model name)
    label: str | None
    streams: bool


def _refuse(code: str, message: str) -> HTTPException:
    return HTTPException(status_code=422, detail={"code": code, "message": message})


def resolve_targets(gateway: GatewayRouter, specs: list[dict[str, Any]]) -> list[Target]:
    """Check that every model runs locally (or on a simulated provider); 422 for the first one that does not."""
    targets: list[Target] = []
    for i, spec in enumerate(specs):
        model = spec["model"].strip()
        provider = spec.get("provider")
        if provider is None:
            if is_served_ref(model) or "ollama" in gateway.providers and is_local_model_request(model):
                chosen = "ollama"
            else:
                raise _refuse(
                    "model_not_local",
                    f"models[{i}]: '{model[:200]}' is not a local model. The playground calls only local models: "
                    "an Ollama tag the operator allows, 'ollama/<name>' or 'matrix/<model>@<alias>'.",
                )
        else:
            prov = gateway.providers.get(provider)
            if prov is None:
                raise _refuse("unknown_provider", f"models[{i}]: unknown provider '{provider[:50]}'.")
            if provider != "ollama" and not prov.is_simulated:
                raise _refuse(
                    "paid_provider_not_allowed",
                    f"models[{i}]: provider '{provider}' is a paid API; the playground calls only local models.",
                )
            chosen = provider
        if chosen == "ollama" and not is_served_ref(model):
            try:
                resolve_local_model(model)  # a name the operator does not allow fails here, before any call
            except HTTPException as exc:
                raise HTTPException(status_code=422, detail=exc.detail) from exc
        targets.append(
            Target(model=model, provider=provider, label=spec.get("label"), streams=gateway.providers[chosen].supports_stream)
        )
    return targets


# --- the request from its source ------------------------------------------------------------------------------


def span_messages(span: Span) -> list[dict[str, Any]]:
    """The messages a span sent to its model: `input_messages`, else `input` as a JSON `{"messages": [...]}` or
    as one user message. Empty when the span has none."""
    if span.input_messages:
        return [{"role": m.role, "content": m.content} for m in span.input_messages]
    if not span.input:
        return []
    try:
        parsed = json.loads(span.input)
    except ValueError:
        parsed = None
    if isinstance(parsed, dict) and isinstance(parsed.get("messages"), list):
        out = [
            {"role": str(m["role"]), "content": m["content"]}
            for m in parsed["messages"]
            if isinstance(m, dict) and isinstance(m.get("role"), str) and isinstance(m.get("content"), str)
        ]
        if out:
            return out
    return [{"role": "user", "content": span.input}]


def span_variables(span: Span) -> dict[str, Any]:
    """The prompt variables recorded on the span (`llm.prompt_template.variables`, an object or its JSON)."""
    raw = span.attributes.get(SPAN_VARIABLES_ATTRIBUTE)
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    if not isinstance(raw, dict):
        return {}
    return {str(k): v for k, v in raw.items() if isinstance(v, (str, int, float, bool))}


def number_param(*candidates: Any) -> float | None:
    for value in candidates:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return None


# --- calling the models ---------------------------------------------------------------------------------------


def _http_error(exc: HTTPException) -> str:
    detail = exc.detail
    if isinstance(detail, dict):
        code, message = detail.get("code"), detail.get("message")
        text = f"{code}: {message}" if code and message else str(message or code or detail)
    else:
        text = str(detail)
    return sanitize_provider_error(text)[:MAX_ERROR_CHARS]


def _empty_result(index: int, target: Target) -> dict[str, Any]:
    return {
        "index": index,
        "model": target.model,
        "provider": target.provider,
        "label": target.label,
        "status": "error",
        "output": "",
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "usage_estimated": False,
        "latency_ms": 0.0,
        "ttft_ms": None,
        "simulated": False,
        "served": None,
        "error": None,
        "error_status": None,
    }


async def _call(
    gateway: GatewayRouter,
    project_id: str,
    index: int,
    target: Target,
    messages: list[dict[str, Any]],
    temperature: float,
    max_tokens: int | None,
    timeout_seconds: float,
) -> dict[str, Any]:
    out = _empty_result(index, target)
    started = time.monotonic()
    stream = None
    common = {
        "project_id": project_id,
        "model": target.model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "provider": target.provider,
        "route": ROUTE,
    }
    try:
        with anyio.fail_after(timeout_seconds):
            if target.streams:
                stream = await gateway.open_chat_stream(**common)
                async for _event in stream.events():
                    pass
            else:
                result, _cache, provider_used = await gateway.route_chat_completion(**common)
    except TimeoutError:
        out.update(status="timeout", error=f"no answer within {timeout_seconds:g} s")
        if stream is not None:
            await stream.aclose()  # already closed by the cancelled relay; idempotent
            out.update(output=stream.text, provider=stream.provider_name, simulated=stream.simulated)
        out["latency_ms"] = round((time.monotonic() - started) * 1000.0, 2)
        return out
    except HTTPException as exc:
        out.update(error=_http_error(exc), error_status=exc.status_code)
        out["latency_ms"] = round((time.monotonic() - started) * 1000.0, 2)
        return out
    except Exception as exc:  # noqa: BLE001 - one model's failure never stops the others
        out["error"] = sanitize_provider_error(str(exc) or type(exc).__name__)[:MAX_ERROR_CHARS]
        out["latency_ms"] = round((time.monotonic() - started) * 1000.0, 2)
        return out

    if stream is not None:
        outcome = stream.outcome
        out.update(
            provider=stream.provider_name,
            simulated=stream.simulated,
            served=stream.served,
            output=stream.text,
        )
        if outcome is not None:
            out.update(
                status="ok" if outcome.outcome == "ok" else "error",
                prompt_tokens=outcome.prompt_tokens,
                completion_tokens=outcome.completion_tokens,
                total_tokens=outcome.total_tokens,
                usage_estimated=outcome.usage_estimated,
                latency_ms=round(outcome.latency_ms, 2),
                ttft_ms=None if outcome.ttft_ms is None else round(outcome.ttft_ms, 2),
                error=None if outcome.outcome == "ok" else (outcome.error or "the stream ended without an answer"),
            )
        return out

    x_matrix = result.get("x_matrix") or {}
    usage = result.get("usage") or {}
    choices = result.get("choices") or [{}]
    content = ((choices[0] or {}).get("message") or {}).get("content")
    out.update(
        status="ok",
        provider=provider_used,
        output=content if isinstance(content, str) else "",
        prompt_tokens=int(usage.get("prompt_tokens") or 0),
        completion_tokens=int(usage.get("completion_tokens") or 0),
        total_tokens=int(usage.get("total_tokens") or 0),
        usage_estimated=bool(x_matrix.get("usage_estimated", False)),
        latency_ms=round((time.monotonic() - started) * 1000.0, 2),
        simulated=bool(x_matrix.get("simulated", False)),
        served=x_matrix.get("served"),
    )
    return out


async def run_models(
    gateway: GatewayRouter,
    project_id: str,
    targets: list[Target],
    messages: list[dict[str, Any]],
    *,
    temperature: float,
    max_tokens: int | None,
    timeout_seconds: float,
    max_parallel: int,
) -> list[dict[str, Any]]:
    """One result per target, in the order given. One at a time unless `max_parallel` > 1."""

    async def call(i: int) -> dict[str, Any]:
        return await _call(gateway, project_id, i, targets[i], messages, temperature, max_tokens, timeout_seconds)

    if max_parallel <= 1:
        return [await call(i) for i in range(len(targets))]

    results: list[dict[str, Any] | None] = [None] * len(targets)
    limiter = anyio.CapacityLimiter(max_parallel)

    async def slot(i: int) -> None:
        async with limiter:
            results[i] = await call(i)

    async with anyio.create_task_group() as tg:
        for i in range(len(targets)):
            tg.start_soon(slot, i)
    return [r for r in results if r is not None]
