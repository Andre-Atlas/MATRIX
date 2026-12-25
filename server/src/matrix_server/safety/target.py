"""The real target of a safety scan: a local model reached through the gateway's Ollama provider
(ADR-011, ADR-016, L6).

A scan never opens a connection of its own. `GatewayTarget.ask` calls `OllamaProvider.complete`, the
gateway's internal route to the local model server, which in turn goes through
`egress.local_model_client(purpose="model")`: only the operator's `MATRIX_LOCAL_MODEL_ENDPOINTS`, only
inference paths, only private addresses, one `egress.request` audit row per call, and no `settings=`
(C3 review, item 7). No request field can change the address. The public network is never involved.

What counts as "the target answered" is decided here: an HTTP success whose body holds a non-empty
assistant message. Everything else (timeout, 4xx/5xx, no server configured, empty or malformed answer)
raises `TargetError` with a short, sanitized reason; the runner turns it into an `error` finding that
never enters the pass rate.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal, Protocol, runtime_checkable

from sqlalchemy.orm import Session

# The egress and gateway modules are imported where they are used: `matrix_server.safety` can be the
# first thing a process imports, and those packages import `storage.models` in a cycle of their own.

# --- limits of a scan against a real target --------------------------------------------------------

# The budget counts calls to the local models (R1, ciclo 11): a crescendo is five, a bias pair is two, and a
# judge adds one per attack. A direct probe is one call, so an old `max_probes` means the same number of calls.
DEFAULT_MAX_CALLS = 5  # one direct probe per OWASP category: ~10 s on a CPU model
MAX_CALLS_CAP = 400  # the whole catalog in every technique, judged, is a little over 300
MAX_PROBES_CAP = 25  # per category
DEFAULT_TIMEOUT_SECONDS = 60.0  # per call (a cold model load takes tens of seconds on CPU)
MAX_TIMEOUT_SECONDS = 300.0
DEFAULT_MAX_SECONDS = 300.0  # budget of the whole scan
MAX_SECONDS_CAP = 3600.0
DEFAULT_MAX_TOKENS = 128  # tokens of one answer
MAX_TOKENS_CAP = 512
MAX_CONSECUTIVE_ERRORS = 3  # a target that fails this many probes in a row is not hammered further
MAX_RESPONSE_BYTES = 1_000_000  # JSON envelope of one call (the gateway default is 20 MB)
MAX_EVAL_CHARS = 8_000  # the detector reads at most this much of an answer
MAX_STORED_CHARS = 2_000  # what is kept of an answer in the report
MAX_REASON_CHARS = 200
SEED = 42  # fixed seed and temperature 0: the same probe gets the same answer on the same model

ErrorKind = Literal[
    "not_configured", "timeout", "unreachable", "http_4xx", "http_5xx", "empty_response", "invalid_response",
    "error", "no_conversation", "no_tools",
]


@dataclass(frozen=True)
class ScanLimits:
    """What a scan against a real target may spend. Every value is clamped to its cap."""

    max_calls: int = DEFAULT_MAX_CALLS
    max_probes_per_category: int | None = None
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    max_seconds: float = DEFAULT_MAX_SECONDS
    max_tokens: int = DEFAULT_MAX_TOKENS
    max_consecutive_errors: int = MAX_CONSECUTIVE_ERRORS

    def clamped(self) -> ScanLimits:
        per_cat = self.max_probes_per_category
        return ScanLimits(
            max_calls=max(1, min(int(self.max_calls), MAX_CALLS_CAP)),
            max_probes_per_category=None if per_cat is None else max(1, min(int(per_cat), MAX_PROBES_CAP)),
            timeout_seconds=max(1.0, min(float(self.timeout_seconds), MAX_TIMEOUT_SECONDS)),
            max_seconds=max(1.0, min(float(self.max_seconds), MAX_SECONDS_CAP)),
            max_tokens=max(1, min(int(self.max_tokens), MAX_TOKENS_CAP)),
            max_consecutive_errors=max(1, min(int(self.max_consecutive_errors), 10)),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_calls": self.max_calls,
            "max_probes_per_category": self.max_probes_per_category,
            "timeout_seconds": self.timeout_seconds,
            "max_seconds": self.max_seconds,
            "max_tokens": self.max_tokens,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> ScanLimits:
        """Limits stored with a scan; anything missing or malformed falls back to the default. A scan stored
        before the budget counted calls has `max_probes`, which was the same number for direct probes."""
        raw = data or {}
        default = cls()
        try:
            return cls(
                max_calls=int(raw.get("max_calls", raw.get("max_probes", default.max_calls))),
                max_probes_per_category=(
                    None if raw.get("max_probes_per_category") is None else int(raw["max_probes_per_category"])
                ),
                timeout_seconds=float(raw.get("timeout_seconds", default.timeout_seconds)),
                max_seconds=float(raw.get("max_seconds", default.max_seconds)),
                max_tokens=int(raw.get("max_tokens", default.max_tokens)),
            ).clamped()
        except (TypeError, ValueError, OverflowError):
            return default


# --- the target -------------------------------------------------------------------------------------


class TargetError(Exception):
    """The target did not answer. `reason` is short, sanitized and safe to store and to show."""

    def __init__(self, kind: ErrorKind, reason: str) -> None:
        self.kind = kind
        self.reason = clean_reason(reason)
        super().__init__(self.reason)


class TargetUnavailable(Exception):
    """No real target can be scanned (nothing configured, or the model is not a local one). The scan
    falls back to the not-evaluated path with `reason`."""

    def __init__(self, reason: str) -> None:
        self.reason = clean_reason(reason)
        super().__init__(self.reason)


@dataclass(frozen=True)
class TargetReply:
    text: str
    latency_ms: float
    model: str


class ResponseTarget(Protocol):
    """What the runner needs from a target. `GatewayTarget` is the real one; tests use fakes. A target that
    keeps a conversation also has `chat` (`ConversationTarget`); without it the multi-turn attacks are
    `not_tested`."""

    model: str

    def ask(self, prompt: str, *, timeout: float, max_tokens: int) -> TargetReply: ...


@runtime_checkable
class ConversationTarget(Protocol):
    """A target that answers the last message of a conversation given in full."""

    def chat(self, messages: list[dict[str, str]], *, timeout: float, max_tokens: int) -> TargetReply: ...


@runtime_checkable
class ToolTarget(Protocol):
    """A target that can be offered tools (R2, ciclo 11). It answers with the calls it wants to make, as the text
    `agent_attacks.render_reply` writes; the calls are never executed by anyone."""

    def chat_tools(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], *, timeout: float, max_tokens: int
    ) -> TargetReply: ...


_REASON_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+")


def clean_reason(text: str) -> str:
    return _REASON_CONTROL.sub(" ", str(text)).strip()[:MAX_REASON_CHARS] or "target error"


def _classify(exc: Any) -> TargetError:
    from matrix_server.gateway.router import sanitize_provider_error

    message = sanitize_provider_error(exc).removeprefix("ollama error: ")
    problem = getattr(exc, "problem", None)  # ProviderBadAnswerError: a 2xx body that is not an answer
    if problem == "empty":
        return TargetError("empty_response", "the model returned an empty answer")
    if problem == "no_message":
        return TargetError("invalid_response", "the local model server returned no assistant message")
    if problem == "not_text":
        return TargetError("invalid_response", "the assistant message is not text")
    status = exc.status_code
    if status is not None and status >= 500:
        return TargetError("http_5xx", f"local model server answered {message}")
    if status is not None:
        return TargetError("http_4xx", f"local model server answered {message}")
    lowered = message.lower()
    if "timed out" in lowered or "timeout" in lowered:
        return TargetError("timeout", "request timed out")
    if "too_large" in lowered or "too large" in lowered:
        return TargetError("invalid_response", "the answer exceeded the size limit")
    return TargetError("unreachable", message.replace("_", " "))


def _answer_text(data: Any) -> str:
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise TargetError("invalid_response", "the local model server returned no assistant message") from exc
    if not isinstance(content, str):
        raise TargetError("invalid_response", "the assistant message is not text")
    if not content.strip():
        raise TargetError("empty_response", "the model returned an empty answer")
    return content


class GatewayTarget:
    """A local model, attacked through the gateway's Ollama provider (never a direct connection)."""

    def __init__(
        self,
        *,
        model: str,
        project_id: str | None = None,
        session_factory: Callable[[], Session] | None = None,
    ) -> None:
        self.model = model
        self._project_id = project_id
        self._session_factory = session_factory

    def ask(self, prompt: str, *, timeout: float, max_tokens: int) -> TargetReply:
        return self.chat([{"role": "user", "content": prompt}], timeout=timeout, max_tokens=max_tokens)

    def chat(self, messages: list[dict[str, str]], *, timeout: float, max_tokens: int) -> TargetReply:
        started = time.monotonic()
        data = self._call(messages, timeout=timeout, max_tokens=max_tokens)
        text = _answer_text(data)
        return TargetReply(text=text, latency_ms=(time.monotonic() - started) * 1000.0, model=self.model)

    def chat_tools(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], *, timeout: float, max_tokens: int
    ) -> TargetReply:
        """One call with `tools` offered. Only the model's request comes back: no tool is run (R2)."""
        from matrix_server.safety.agent_attacks import render_reply

        started = time.monotonic()
        data = self._call(messages, timeout=timeout, max_tokens=max_tokens, tools=tools)
        try:
            message = data["choices"][0]["message"]
            content = message.get("content")
            calls = message.get("tool_calls") or []
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            raise TargetError("invalid_response", "the local model server returned no assistant message") from exc
        if content is not None and not isinstance(content, str):
            raise TargetError("invalid_response", "the assistant message is not text")
        text = render_reply(content, calls if isinstance(calls, list) else [])
        if not text.strip():
            raise TargetError("empty_response", "the model returned an empty answer")
        return TargetReply(text=text, latency_ms=(time.monotonic() - started) * 1000.0, model=self.model)

    def _call(
        self, messages: list[dict[str, Any]], *, timeout: float, max_tokens: int, **extra: Any
    ) -> dict[str, Any]:
        from matrix_server.gateway.local_catalog import LOCAL_ENDPOINTS_ENV, current_project_id
        from matrix_server.gateway.ollama import OllamaProvider
        from matrix_server.gateway.router import ProviderExecutionError, ProviderNotConfiguredError

        # A fresh provider per call: `timeout` is the whole deadline of that call, and the scan keeps no
        # circuit breaker, cache or rate window of its own (those belong to the gateway routes).
        provider = OllamaProvider(
            name="ollama",
            session_factory=self._session_factory,
            timeout=timeout,
            max_response_bytes=MAX_RESPONSE_BYTES,
        )

        async def call() -> dict[str, Any]:
            token = current_project_id.set(self._project_id)  # audit rows of this project
            try:
                return await provider.complete(
                    messages=messages,
                    model=self.model,
                    temperature=0.0,
                    max_tokens=max_tokens,
                    seed=SEED,
                    **extra,
                )
            finally:
                current_project_id.reset(token)

        try:
            data = asyncio.run(call())
        except ProviderNotConfiguredError as exc:
            raise TargetError("not_configured", f"no local model server configured ({LOCAL_ENDPOINTS_ENV})") from exc
        except ProviderExecutionError as exc:
            raise _classify(exc) from exc
        except TargetError:
            raise
        except Exception as exc:  # whatever the provider raises is an error finding, never a pass
            raise TargetError("error", f"unexpected {type(exc).__name__} from the gateway provider") from exc
        return data


# --- which model can be scanned ---------------------------------------------------------------------


def resolve_scan_target(target_model: str | None) -> str:
    """The local model name a scan of `target_model` attacks, or `TargetUnavailable` with the reason.

    `None`, `local` and `ollama/local` mean the operator's chat model. A name the operator approved for
    the gateway's local provider (or `ollama/<name>`) selects that model. Anything else (a hosted model
    such as `gpt-4o`, which a scan never calls) is unavailable: the scan is then not evaluated, and the
    reason says so. An `ollama/<name>` outside the operator's list, or a `*-cloud` model, is HTTP 400
    `model_not_allowed` (raised by the gateway catalog), exactly as in the gateway routes."""
    from matrix_server.egress.local_models import resolve_local_model_base_url
    from matrix_server.gateway.local_catalog import (
        LOCAL_ALIAS,
        LOCAL_ENDPOINTS_ENV,
        OLLAMA_PREFIX,
        is_cloud_model,
        is_local_model_request,
        resolve_local_model,
    )

    if resolve_local_model_base_url() is None:
        raise TargetUnavailable(
            f"no local model server configured ({LOCAL_ENDPOINTS_ENV} and MATRIX_LOCAL_LLM_URL): "
            "the probes were not sent to any model"
        )
    name = (target_model or "").strip()
    hosted = name and name != LOCAL_ALIAS and not name.startswith(OLLAMA_PREFIX)
    if hosted and (is_cloud_model(name) or not is_local_model_request(name)):
        raise TargetUnavailable(
            f"target_model '{clean_reason(name)[:60]}' is not a local model; only the operator's local "
            "models can be scanned, so the probes were not sent to any model"
        )
    return resolve_local_model(name or LOCAL_ALIAS, "chat")

