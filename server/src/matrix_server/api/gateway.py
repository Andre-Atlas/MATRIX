"""API endpoints for AI Gateway (MATRIX Layer 2 Blueprint SOTA / T8, L2).

Inference (`POST /chat/completions`, `POST /embeddings`) accepts a member session or write key, or
a gateway virtual key `mxv_...` of the project (`Authorization: Bearer`). `stream: true` answers
`text/event-stream` (OpenAI chunk format, then a usage chunk with `x_matrix`, then `[DONE]`).
Virtual keys are managed by project admins under `/keys` (the secret is returned once).
The inference routes hold no DB session while waiting for the model: authentication, rate limits,
logs and spend each use a short session of their own.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from matrix_server import audit
from matrix_server.api.auth import request_detail
from matrix_server.auth import (
    PROJECT_HEADER,
    UNAUTHORIZED_DETAIL,
    Principal,
    RbacSpec,
    Role,
    require,
)
from matrix_server.gateway import stats as gateway_stats
from matrix_server.gateway import virtual_keys
from matrix_server.gateway.router import GatewayRouter, get_default_gateway_router
from matrix_server.gateway.streaming import GatewaySSEResponse
from matrix_server.gateway.tracing import parse_traceparent
from matrix_server.gateway.virtual_keys import VirtualKeyContext
from matrix_server.storage.db import as_utc, get_db, utcnow

router = APIRouter(prefix="/api/v1/gateway", tags=["gateway"])

# Names that end up in `gateway_requests` (varchar) and in headers/logs: no control characters (PostgreSQL
# refuses NUL, so a hostile name used to fail with a 500 after the provider had already answered).
_NO_CONTROL = r"^[^\x00-\x1f\x7f-\x9f]*$"


def _reject_non_finite(value: Any) -> Any:
    """`NaN`/`Infinity` pass Python's JSON parser, but the 422 that echoes them cannot be serialised
    (a 500): turn them into text so the validation error stays printable."""
    if isinstance(value, float) and not math.isfinite(value):
        return "not a finite number"
    return value


FiniteFloat = Annotated[float, BeforeValidator(_reject_non_finite)]
FiniteInt = Annotated[int, BeforeValidator(_reject_non_finite)]  # `1e400` parses as inf and reaches int fields

ViewerAuth = Annotated[Principal, Depends(require(Role.VIEWER))]
MemberAuth = Annotated[Principal, Depends(require(Role.MEMBER))]
AdminAuth = Annotated[Principal, Depends(require(Role.ADMIN))]
DbSession = Annotated[Session, Depends(get_db)]


@dataclass(frozen=True)
class GatewayCaller:
    """Who calls an inference route: a project principal (member+) or a virtual key."""

    project_id: str
    principal: Principal | None = None
    virtual_key: VirtualKeyContext | None = None


def _bearer(request: Request) -> str | None:
    scheme, _, value = (request.headers.get("authorization") or "").partition(" ")
    value = value.strip()
    return value if scheme.lower() == "bearer" and value else None


def _authenticate_virtual_key(request: Request, raw: str) -> GatewayCaller:
    """Without a transaction of its own (R1 of ciclo 7, G1-L2): the lookup is one `SELECT` in autocommit, so
    PostgreSQL sees one round trip instead of `BEGIN`, `SELECT` and `COMMIT`. The `last_used_at` update (at
    most once a minute per key) is a single statement and commits by itself. The connection goes back to the
    pool with its isolation level restored."""
    db: Session = request.app.state.session_factory()
    try:
        db.connection(execution_options={"isolation_level": "AUTOCOMMIT"})
        ctx = virtual_keys.authenticate_virtual_key(db, raw)
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
    if ctx is None:
        raise HTTPException(status_code=401, detail=UNAUTHORIZED_DETAIL, headers={"WWW-Authenticate": "Bearer"})
    requested = (request.headers.get(PROJECT_HEADER) or "").strip()
    if requested and requested != ctx.project_id:
        raise HTTPException(status_code=404, detail="project not found")
    return GatewayCaller(project_id=ctx.project_id, virtual_key=ctx)


def gateway_caller(request: Request) -> GatewayCaller:
    """`mxv_` virtual key of the project, else `require(Role.MEMBER)` (session or write key)."""
    raw = _bearer(request)
    if raw is not None and virtual_keys.is_virtual_key(raw):
        return _authenticate_virtual_key(request, raw)
    principal = require(Role.MEMBER)(request)
    return GatewayCaller(project_id=principal.project_id, principal=principal)


gateway_caller.rbac = RbacSpec(Role.MEMBER, None, "project")  # type: ignore[attr-defined]
CallerAuth = Annotated[GatewayCaller, Depends(gateway_caller)]


def get_gateway(request: Request) -> GatewayRouter:
    """Dependency provider for GatewayRouter instance, binding the app's DB session_factory."""
    if hasattr(request.app.state, "gateway_router") and request.app.state.gateway_router is not None:
        gw: GatewayRouter = request.app.state.gateway_router
    else:
        gw = get_default_gateway_router()

    session_factory = getattr(request.app.state, "session_factory", None)
    if session_factory is not None and (
        gw.session_factory is None or gw.rate_limiter.session_factory is None
    ):
        gw.bind_session_factory(session_factory)
    return gw


class ChatMessage(BaseModel):
    role: str
    content: str
    name: str | None = None

    model_config = ConfigDict(extra="allow")


class ChatCompletionRequest(BaseModel):
    model: str = Field(
        default="gpt-4o",
        max_length=200,
        pattern=_NO_CONTROL,
        description="LLM model identifier; 'matrix/<registered model>@<alias>' calls the version the alias points to",
    )
    messages: list[ChatMessage] = Field(..., min_length=1, description="List of messages")
    temperature: FiniteFloat = Field(default=0.7, ge=0.0, le=2.0)
    max_tokens: FiniteInt | None = Field(default=None, ge=1)
    stream: bool = Field(default=False)
    stream_options: dict[str, Any] | None = Field(
        default=None, description="Accepted for OpenAI compatibility; the gateway always sends usage."
    )
    provider: str | None = Field(
        default=None,
        max_length=64,
        pattern=_NO_CONTROL,
        description="Optional explicit provider override ('openai', 'anthropic', 'ollama', 'mock')",
    )

    model_config = ConfigDict(extra="allow")


class EmbeddingsRequest(BaseModel):
    model: str = Field(
        default="local", max_length=200, pattern=_NO_CONTROL, description="'local', 'ollama/<name>', 'matrix/<registered model>@<alias>' or a remote model"
    )
    input: str | list[str] = Field(..., description="Text or list of texts (1 to 256)")
    provider: str | None = Field(
        default=None, max_length=64, pattern=_NO_CONTROL, description="Optional explicit provider ('ollama', 'openai', 'mock')"
    )
    dimensions: FiniteInt | None = Field(default=None, ge=1, le=8192)
    encoding_format: Literal["float"] | None = None
    user: str | None = Field(default=None, max_length=256)

    model_config = ConfigDict(extra="forbid")

    @field_validator("input")
    @classmethod
    def _bounded(cls, v: str | list[str]) -> str | list[str]:
        items = [v] if isinstance(v, str) else v
        if not items or len(items) > 256:
            raise ValueError("input must have 1 to 256 items")
        if any(len(x) > 100_000 for x in items):
            raise ValueError("each input must have at most 100000 characters")
        return v


class VirtualKeyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200, pattern=_NO_CONTROL)
    rpm_limit: FiniteInt | None = Field(default=None, ge=1, le=1_000_000)
    tpm_limit: FiniteInt | None = Field(default=None, ge=1, le=1_000_000_000)
    budget_usd: FiniteFloat | None = Field(default=None, ge=0, le=1_000_000_000)
    budget_tokens: FiniteInt | None = Field(default=None, ge=1, le=10**15)
    allowed_models: list[str] | None = Field(default=None, max_length=50)
    expires_at: datetime | None = None
    # X1, ciclo 10: what the automatic trace keeps of this key's calls.
    trace_mode: Literal["full", "metadata", "off"] = "full"

    @field_validator("allowed_models")
    @classmethod
    def _models(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        if any(not m.strip() or len(m) > 200 or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in m) for m in v):
            raise ValueError("model names must be 1 to 200 characters")
        return v


class VirtualKeyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trace_mode: Literal["full", "metadata", "off"]


class GatewayProviderStats(BaseModel):
    name: str
    requests: int
    successes: int
    errors: int
    error_rate: float | None
    availability: float | None
    latency_p50_ms: float | None
    latency_p99_ms: float | None
    latency_samples: int
    latency_sampled: bool
    simulated: bool | None
    simulated_requests: int
    circuit_breaker: str | None


class GatewayCacheStats(BaseModel):
    hits: int
    requests: int
    hit_rate: float | None
    latency_p50_ms: float | None
    latency_p99_ms: float | None
    latency_samples: int
    latency_sampled: bool
    simulated: bool | None = None
    simulated_requests: int = 0


class GatewayStatsResponse(BaseModel):
    total_requests: int
    cache_hits: int
    cache_hit_rate: float
    tokens_saved: int
    cost_saved_usd: float
    saved_cost_usd: float
    total_cost_usd: float
    avg_latency_ms: float
    latency_p50_ms: float
    latency_p99_ms: float
    active_providers: int
    healthy_providers: int
    fallback_events_24h: int
    # M1 (additive): real metrics, see docs/api/gateway-stats.md
    window_hours: int
    window_start: str
    generated_at: str
    simulated_requests: int
    unattributed_errors: int
    provider_errors_scope: str = "all_attempts"
    cache: GatewayCacheStats
    providers: list[GatewayProviderStats]


class ProviderStatusItem(BaseModel):
    name: str
    circuit_breaker: str
    failure_count: int
    failure_threshold: int
    avg_latency_ms: float
    total_requests: int
    models: list[str]
    simulated: bool = False
    supports_stream: bool = False
    supports_embeddings: bool = False
    # M1 (additive): the same window metrics as `GET /gateway/stats` providers[] (null = no data)
    metrics: GatewayProviderStats | None = None


class GatewayProvidersResponse(BaseModel):
    providers: list[ProviderStatusItem]
    window_hours: int | None = None
    window_start: str | None = None
    generated_at: str | None = None


class GatewayRoutingRuleItem(BaseModel):
    id: str
    name: str
    description: str
    match_pattern: str
    primary_provider: str
    primary_model: str
    fallback_chain: list[str]
    semantic_cache_enabled: bool
    cache_similarity_threshold: float
    rate_limit_rpm: int
    retry_count: int
    timeout_ms: int
    is_active: bool


class GatewayRulesResponse(BaseModel):
    rules: list[GatewayRoutingRuleItem]
    total: int


class RequestLogItem(BaseModel):
    id: str
    request_id: str
    timestamp: str
    project_id: str
    route: str = "/api/v1/gateway/chat/completions"
    model: str
    provider: str
    status: str  # CACHE_HIT, DIRECT, FALLBACK, ERROR
    status_code: int
    latency_ms: float
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    tokens: dict[str, int]
    cost_usd: float
    saved_cost_usd: float
    cache_hit: bool
    fallback_triggered: bool
    simulated: bool = False
    error_sanitized: str | None = None


class GatewayLogsResponse(BaseModel):
    logs: list[RequestLogItem]
    total: int


def _routing_headers(
    response_headers: Any,
    *,
    cache: str,
    provider: str,
    simulated: bool,
    warnings: list,
    served: dict[str, Any] | None = None,
    trace: dict[str, str] | None = None,
) -> None:
    response_headers["x-matrix-cache"] = cache
    response_headers["x-matrix-provider"] = provider
    response_headers["x-matrix-simulated"] = "true" if simulated else "false"
    if warnings:
        # warnings carry client-supplied parameter names: printable ASCII only, bounded
        text = ", ".join(str(w) for w in warnings)
        response_headers["x-matrix-warnings"] = "".join(ch for ch in text if 32 <= ord(ch) < 127)[:1000]
    if served:
        # `matrix/<model>@<alias>` (G1, ciclo 9): the version and the local tag that answered (ASCII by
        # construction: an int and an Ollama model name)
        response_headers["x-matrix-served-version"] = str(served.get("version"))
        response_headers["x-matrix-served-model"] = str(served.get("model"))[:200]
    if trace:
        # the call's span (X1, ciclo 10): hex ids generated by the gateway or taken from a validated `traceparent`
        response_headers["x-matrix-trace-id"] = str(trace.get("trace_id"))[:32]
        response_headers["x-matrix-span-id"] = str(trace.get("span_id"))[:16]


@router.post("/chat/completions", response_model=None)
async def chat_completions(
    payload: ChatCompletionRequest,
    request: Request,
    response: Response,
    caller: CallerAuth,
    gateway: Annotated[GatewayRouter, Depends(get_gateway)],
) -> dict[str, Any] | GatewaySSEResponse:
    """OpenAI-compatible chat completions with caching, rate limiting and fallback; `stream: true`
    answers server-sent events relayed from the provider as they arrive.

    Each call is also an LLM span in the project's traces (X1, ciclo 10): with a W3C `traceparent` header
    the span joins the caller's trace; `x-matrix-trace-id` and `x-matrix-span-id` name it."""
    serialized_messages = [m.model_dump(exclude_none=True) for m in payload.messages]
    extra_params = dict(payload.model_extra or {})
    trace_parent = parse_traceparent(request.headers.get("traceparent"))

    if payload.stream:
        stream = await gateway.open_chat_stream(
            project_id=caller.project_id,
            model=payload.model,
            messages=serialized_messages,
            temperature=payload.temperature,
            max_tokens=payload.max_tokens,
            provider=payload.provider,
            virtual_key=caller.virtual_key,
            trace_parent=trace_parent,
            **extra_params,
        )
        headers: dict[str, str] = {}
        _routing_headers(
            headers,
            cache="BYPASS",
            provider=stream.provider_name,
            simulated=stream.simulated,
            warnings=stream.warnings,
            served=stream.served,
            trace=stream.trace,
        )
        return GatewaySSEResponse(stream, headers=headers)

    result, cache_status, provider_name = await gateway.route_chat_completion(
        project_id=caller.project_id,
        model=payload.model,
        messages=serialized_messages,
        temperature=payload.temperature,
        max_tokens=payload.max_tokens,
        provider=payload.provider,
        stream=False,
        virtual_key=caller.virtual_key,
        trace_parent=trace_parent,
        **extra_params,
    )

    x_matrix = result.get("x_matrix") or {}
    _routing_headers(
        response.headers,
        cache=cache_status,
        provider=provider_name,
        simulated=bool(x_matrix.get("simulated", False)),
        warnings=x_matrix.get("warnings") or [],
        served=x_matrix.get("served"),
        trace=x_matrix.get("trace"),
    )
    return result


@router.post("/embeddings")
async def embeddings(
    payload: EmbeddingsRequest,
    response: Response,
    caller: CallerAuth,
    gateway: Annotated[GatewayRouter, Depends(get_gateway)],
) -> dict[str, Any]:
    """OpenAI-compatible embeddings (`local` / `ollama/<name>` / `matrix/<model>@<alias>` -> local server,
    else `openai`)."""
    inputs = [payload.input] if isinstance(payload.input, str) else list(payload.input)
    extra = {k: v for k, v in (("dimensions", payload.dimensions), ("encoding_format", payload.encoding_format),
                               ("user", payload.user)) if v is not None}
    result, provider_name = await gateway.route_embeddings(
        project_id=caller.project_id,
        model=payload.model,
        inputs=inputs,
        provider=payload.provider,
        virtual_key=caller.virtual_key,
        **extra,
    )
    x_matrix = result.get("x_matrix") or {}
    _routing_headers(
        response.headers,
        cache="BYPASS",
        provider=provider_name,
        simulated=bool(x_matrix.get("simulated", False)),
        warnings=x_matrix.get("warnings") or [],
        served=x_matrix.get("served"),
    )
    return result


# --- virtual keys ----------------------------------------------------------------------------------


def _actor(principal: Principal) -> dict[str, Any]:
    return {"actor_kind": principal.actor_kind, "actor_id": principal.actor_id}


@router.get("/keys")
def list_virtual_keys(principal: AdminAuth, db: DbSession) -> dict[str, Any]:
    """Virtual keys of the project (never the secret nor its hash)."""
    rows = virtual_keys.list_virtual_keys(db, principal.project_id)
    return {"items": [virtual_keys.key_out(r) for r in rows], "total": len(rows)}


@router.post("/keys", status_code=201)
def create_virtual_key(
    payload: VirtualKeyCreate, request: Request, principal: AdminAuth, db: DbSession
) -> dict[str, Any]:
    """Create a key; the `secret` (`mxv_...`) is in this response only."""
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="name must not be blank")
    expires = as_utc(payload.expires_at)
    if expires is not None and expires <= utcnow():
        raise HTTPException(status_code=422, detail="expires_at must be in the future")
    try:
        row, secret = virtual_keys.issue_virtual_key(
            db,
            principal.project_id,
            name=name,
            created_by=principal.user_id,
            rpm_limit=payload.rpm_limit,
            tpm_limit=payload.tpm_limit,
            budget_usd=payload.budget_usd,
            budget_tokens=payload.budget_tokens,
            allowed_models=payload.allowed_models,
            expires_at=expires,
            trace_mode=payload.trace_mode,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    out = virtual_keys.key_out(row)
    audit.record(
        db,
        action="gateway_key.create",
        project_id=principal.project_id,
        target=row.id,
        detail={"prefix": row.prefix, "name": name, "limits": out["limits"], **request_detail(request)},
        **_actor(principal),
    )
    return {"key": out, "secret": secret}


@router.patch("/keys/{key_id}")
def update_virtual_key(
    key_id: str, payload: VirtualKeyUpdate, request: Request, principal: AdminAuth, db: DbSession
) -> dict[str, Any]:
    """Change a key's `trace_mode` (X1, ciclo 10): `full`, `metadata` or `off`. Revoked keys too (harmless)."""
    row = virtual_keys.get_virtual_key(db, principal.project_id, key_id)
    if row is None:
        raise HTTPException(status_code=404, detail="key not found")
    before = row.trace_mode or "full"
    if virtual_keys.set_trace_mode(db, row, payload.trace_mode):
        audit.record(
            db,
            action="gateway_key.update",
            project_id=principal.project_id,
            target=row.id,
            detail={"prefix": row.prefix, "trace_mode": {"from": before, "to": payload.trace_mode},
                    **request_detail(request)},
            **_actor(principal),
        )
    return {"key": virtual_keys.key_out(row)}


@router.delete("/keys/{key_id}", status_code=204)
def revoke_virtual_key(key_id: str, request: Request, principal: AdminAuth, db: DbSession) -> Response:
    """Revoke a key (idempotent). Requests with it get 401 from then on."""
    row = virtual_keys.get_virtual_key(db, principal.project_id, key_id)
    if row is None:
        raise HTTPException(status_code=404, detail="key not found")
    if virtual_keys.revoke_virtual_key(db, row):
        audit.record(
            db,
            action="gateway_key.revoke",
            project_id=principal.project_id,
            target=row.id,
            detail={"prefix": row.prefix, **request_detail(request)},
            **_actor(principal),
        )
    return Response(status_code=204)


@router.get("/stats", response_model=GatewayStatsResponse)
def get_gateway_stats(
    principal: ViewerAuth,
    gateway: Annotated[GatewayRouter, Depends(get_gateway)],
    window_hours: Annotated[int, Query(ge=1, le=gateway_stats.MAX_WINDOW_HOURS)] = gateway_stats.DEFAULT_WINDOW_HOURS,
) -> dict[str, Any]:
    """Project-scoped statistics over the last `window_hours` (default 24, max 720), with real
    per-provider latency percentiles, error rate and availability. Cached for a few seconds."""
    return gateway_stats.get_gateway_stats(gateway, principal.project_id, window_hours)


@router.get("/providers", response_model=GatewayProvidersResponse)
def get_gateway_providers(
    principal: ViewerAuth,
    gateway: Annotated[GatewayRouter, Depends(get_gateway)],
    window_hours: Annotated[int, Query(ge=1, le=gateway_stats.MAX_WINDOW_HOURS)] = gateway_stats.DEFAULT_WINDOW_HOURS,
) -> dict[str, Any]:
    """Returns provider health and project-scoped request metrics. Each item's `metrics` holds the
    window metrics of `GET /gateway/stats` providers[] (p50/p99, error rate, availability, simulated)."""
    stats = gateway_stats.get_gateway_stats(gateway, principal.project_id, window_hours)
    by_name = {p["name"]: p for p in stats["providers"]}
    providers = [
        {**item, "metrics": by_name.get(item["name"])}
        for item in gateway.get_providers_status(project_id=principal.project_id)
    ]
    return {
        "providers": providers,
        "window_hours": stats["window_hours"],
        "window_start": stats["window_start"],
        "generated_at": stats["generated_at"],
    }


@router.get("/rules", response_model=GatewayRulesResponse)
def get_gateway_rules(
    principal: ViewerAuth,
    gateway: Annotated[GatewayRouter, Depends(get_gateway)],
) -> dict[str, Any]:
    """Returns active gateway routing rules scoped to the current project."""
    rules = gateway.get_rules(project_id=principal.project_id)
    return {"rules": rules, "total": len(rules)}


@router.get("/logs", response_model=GatewayLogsResponse)
def get_gateway_logs(
    principal: ViewerAuth,
    gateway: Annotated[GatewayRouter, Depends(get_gateway)],
    limit: int = Query(default=50, ge=1, le=1000),
) -> dict[str, Any]:
    """Returns recent project-scoped request audit logs."""
    logs = gateway.get_logs(limit=limit, project_id=principal.project_id)
    return {"logs": logs, "total": len(logs)}
