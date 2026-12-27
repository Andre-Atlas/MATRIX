"""Errors of the gateway and what of them may be shown: provider errors without secrets or full URLs."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterable
from typing import Literal

import httpx
from fastapi import HTTPException

# ServingError code -> (HTTP status, error code) for `matrix/<model>@<alias>` in the gateway (G1, ciclo 9).
_SERVED_REF_ERRORS: dict[str, tuple[int, str]] = {
    "invalid": (400, "invalid_model_ref"),
    "not_found": (404, "model_ref_not_found"),
    "not_served": (409, "model_version_not_served"),
    "changed": (409, "model_version_changed"),
}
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


class ProviderNotConfiguredError(GatewayError):
    """Raised when a provider's required operator API key environment variable is not set."""

    def __init__(self, provider: str, env_var: str) -> None:
        self.provider = provider
        self.env_var = env_var
        super().__init__(f"{provider}: {env_var} not configured")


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


def _budget_exceeded(kind: str) -> HTTPException:
    return HTTPException(
        status_code=429,
        detail={
            "code": "budget_exceeded",
            "message": f"The virtual key's {kind} budget is exhausted.",
            "budget": kind,
        },
    )

