"""AI Gateway (Layer 2 Blueprint SOTA / T8) for MATRIX.

Components:
- CircuitBreaker: Provider failure isolation with CLOSED/OPEN/HALF_OPEN transitions
- GatewayCache: Project-isolated exact and normalized prompt caching (the embedding match is `semantic_cache.py`, opt-in per key) with token and USD cost tracking
- GatewayRateLimiter: Shared DB-backed fixed-60s RPM and TPM quotas per project
- GatewayRouter: OpenAI-compatible router with explicit mock policy, allowlist, caps, and DB audit log
- GatewayRateWindow / GatewayRequest: SQLAlchemy models for shared worker state
"""

from importlib import import_module
from typing import Any

# Loaded on first use: `storage.models` imports `gateway.models`, and importing the router here would
# close a cycle through `auth` and `egress` (audit T-1).
_EXPORTS = {
    "cache": ("GatewayCache", "compute_cache_key"),
    "circuit_breaker": ("CircuitBreaker", "CircuitBreakerOpenError", "CircuitState"),
    "models": ("GatewayRateWindow", "GatewayRequest"),
    "rate_limiter": ("GatewayRateLimiter",),
    "router": (
        "AnthropicProvider",
        "BaseProvider",
        "GatewayRequestLog",
        "GatewayRouter",
        "MockProvider",
        "OpenAIProvider",
        "ProviderExecutionError",
        "ProviderNotConfiguredError",
        "filter_provider_params",
        "get_default_gateway_router",
        "sanitize_provider_error",
    ),
}
_SOURCES = {name: module for module, names in _EXPORTS.items() for name in names}


def __getattr__(name: str) -> Any:
    if name not in _SOURCES:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(import_module(f"{__name__}.{_SOURCES[name]}"), name)


__all__ = [
    "AnthropicProvider",
    "BaseProvider",
    "CircuitBreaker",
    "CircuitBreakerOpenError",
    "CircuitState",
    "GatewayCache",
    "GatewayRateLimiter",
    "GatewayRateWindow",
    "GatewayRequest",
    "GatewayRequestLog",
    "GatewayRouter",
    "MockProvider",
    "OpenAIProvider",
    "ProviderExecutionError",
    "ProviderNotConfiguredError",
    "compute_cache_key",
    "filter_provider_params",
    "get_default_gateway_router",
    "sanitize_provider_error",
]
