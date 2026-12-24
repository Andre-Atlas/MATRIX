"""Model providers and embedders used by experiments and LLM judges.

Security rules (calls to external APIs):
- API keys are read from the environment at call time and never stored on objects.
- Errors raise `ProviderError` with a sanitized message: no headers, no key, and at most
  200 chars of the provider's error text (with anything that looks like a key redacted).
"""

from __future__ import annotations

import hashlib
import logging
import math
import os
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

import httpx

from matrix_server.domain.conversation import clean_tool_calls
from matrix_server.egress.local_models import local_model_client, resolve_local_model_base_url
from matrix_server.egress.policy import EgressError
from matrix_server.evals.budget import call_timeout
from matrix_server.net import client_kwargs
from matrix_server.pricing import compute_cost

__all__ = [
    "DEFAULT_LOCAL_JUDGE_MODEL",
    "AnthropicProvider",
    "Completion",
    "Embedder",
    "FakeProvider",
    "HashingEmbedder",
    "LLMProvider",
    "OllamaEmbedder",
    "OllamaProvider",
    "OpenAICompatibleProvider",
    "OpenAIEmbedder",
    "ProviderError",
    "get_provider",
    "register_provider",
]

# Default local judge model (ADR-018, ADR-020): qwen2.5:7b agrees far better with human labels than
# qwen2.5:1.5b (J2 calibration); the 0.5b chat model does not follow strict JSON reliably.
DEFAULT_LOCAL_JUDGE_MODEL = "qwen2.5:7b"

logger = logging.getLogger(__name__)

OPENAI_BASE_URL = "https://api.openai.com/v1"
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"
_MAX_ERROR_CHARS = 200
_KEY_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_\-*.]{4,}"),
    re.compile(r"(?i)bearer\s+\S+"),
    re.compile(r"(?i)(api[_-]?key[\"'=:\s]+)\S+"),
)


@dataclass
class Completion:
    text: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    cost_usd: float
    model: str
    raw: dict | None = None
    # The tools the model asked to call (`domain.conversation` shape): `[]` when the answer has none, None when
    # the provider cannot tell (N2, cycle 10).
    tool_calls: list[dict] | None = None


class ProviderError(RuntimeError):
    """Sanitized provider failure. Never carries keys, headers or full response bodies."""

    def __init__(self, status: int | None, provider: str, message: str = "") -> None:
        self.status = status
        self.provider = provider
        self.message = message
        super().__init__(f"{provider} request failed (status {status if status is not None else 'n/a'})"
                         + (f": {message}" if message else ""))


@runtime_checkable
class LLMProvider(Protocol):
    def complete(self, messages: list[dict], model: str, params: dict | None = None) -> Completion: ...


@runtime_checkable
class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...


# --------------------------------------------------------------------------- helpers


def _sanitize(text: str, key: str | None) -> str:
    out = str(text or "")
    if key:
        out = out.replace(key, "[REDACTED]")
    for rx in _KEY_PATTERNS:
        out = rx.sub(lambda m: (m.group(1) if m.re.groups else "") + "[REDACTED]", out)
    out = " ".join(out.split())
    return out[:_MAX_ERROR_CHARS]


def _error_text(resp: httpx.Response) -> str:
    try:
        data = resp.json()
    except ValueError:
        return resp.text[:1000]
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict) and isinstance(err.get("message"), str):
            return err["message"]
        if isinstance(err, str):
            return err
        if isinstance(data.get("message"), str):
            return data["message"]
    return str(data)[:1000]


def _read_key(env_name: str | None) -> str | None:
    if not env_name:
        return None
    val = os.environ.get(env_name)
    return val.strip() if val and val.strip() else None


def _content_text(content: Any) -> str:
    """Flatten OpenAI/Anthropic style content (str or list of parts) into text."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for p in content:
            if isinstance(p, str):
                parts.append(p)
            elif isinstance(p, dict) and isinstance(p.get("text"), str):
                parts.append(p["text"])
        return "\n".join(parts)
    return str(content)


class _HTTPBase:
    provider_name = "http"

    def __init__(
        self,
        api_key_env: str | None,
        timeout: float = 60,
        max_retries: int = 2,
        backoff: float = 0.5,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.api_key_env = api_key_env
        self.timeout = timeout
        self.max_retries = max(int(max_retries), 0)
        self.backoff = backoff
        self._transport = transport
        self._sleep = sleep
        self._client: httpx.Client | None = None
        self._client_lock = threading.Lock()
        self.clients_built = 0  # tests assert that calls and retries reuse one client

    def _http(self) -> httpx.Client:
        """The provider's own `httpx.Client`, built on first use and kept for every call and retry (Z1 of
        cycle 5): keep-alive connections and the TLS context are reused instead of rebuilt per call. It
        keeps no cookies (`net.no_cookie_jar` via `client_kwargs`), so nothing a server sets is replayed
        on a later call. httpx clients are thread-safe."""
        with self._client_lock:
            if self._client is None or self._client.is_closed:
                self._client = httpx.Client(timeout=self.timeout, **client_kwargs(self._transport))
                self.clients_built += 1
            return self._client

    def close(self) -> None:
        """Closes the kept client (a later call builds a new one)."""
        with self._client_lock:
            client, self._client = self._client, None
        if client is not None:
            client.close()

    def _post(self, url: str, headers: dict, payload: dict, key: str | None) -> dict:
        attempt = 0
        while True:
            try:
                resp = self._http().post(url, headers=headers, json=payload, timeout=self.timeout)
            except httpx.HTTPError as exc:
                if attempt < self.max_retries and isinstance(exc, httpx.TransportError):
                    self._wait(attempt, None)
                    attempt += 1
                    continue
                raise ProviderError(None, self.provider_name, f"network error: {type(exc).__name__}") from None
            if (resp.status_code == 429 or resp.status_code >= 500) and attempt < self.max_retries:
                self._wait(attempt, resp.headers.get("retry-after"))
                attempt += 1
                continue
            if resp.status_code >= 400:
                raise ProviderError(resp.status_code, self.provider_name, _sanitize(_error_text(resp), key))
            try:
                data = resp.json()
            except ValueError:
                raise ProviderError(resp.status_code, self.provider_name, "invalid JSON response") from None
            if not isinstance(data, dict):
                raise ProviderError(resp.status_code, self.provider_name, "unexpected response shape")
            return data

    def _wait(self, attempt: int, retry_after: str | None) -> None:
        delay = self.backoff * (2**attempt)
        if retry_after:
            try:
                delay = max(delay, min(float(retry_after), 10.0))
            except ValueError:
                pass
        self._sleep(delay)

    def __repr__(self) -> str:
        return f"{type(self).__name__}(api_key_env={self.api_key_env!r})"


# --------------------------------------------------------------------------- OpenAI


class OpenAICompatibleProvider(_HTTPBase):
    """OpenAI Chat Completions API and compatibles (vLLM, Ollama, ...) via `base_url`.

    With a custom `base_url` the key is optional (local servers); with the default
    OpenAI URL a missing key raises `ProviderError`.
    """

    provider_name = "openai"

    def __init__(
        self,
        base_url: str | None = None,
        api_key_env: str = "OPENAI_API_KEY",
        timeout: float = 60,
        **kw: Any,
    ) -> None:
        super().__init__(api_key_env, timeout, **kw)
        self.base_url = (base_url or OPENAI_BASE_URL).rstrip("/")
        self._custom_url = base_url is not None

    def __repr__(self) -> str:
        return f"OpenAICompatibleProvider(base_url={self.base_url!r}, api_key_env={self.api_key_env!r})"

    def _headers(self) -> tuple[dict, str | None]:
        key = _read_key(self.api_key_env)
        if key is None and not self._custom_url:
            raise ProviderError(None, self.provider_name, f"missing API key (set {self.api_key_env})")
        headers = {"content-type": "application/json"}
        if key:
            headers["authorization"] = f"Bearer {key}"
        return headers, key

    def complete(self, messages: list[dict], model: str, params: dict | None = None) -> Completion:
        headers, key = self._headers()
        payload: dict[str, Any] = {"model": model, "messages": messages}
        payload.update(params or {})
        t0 = time.perf_counter()
        data = self._post(f"{self.base_url}/chat/completions", headers, payload, key)
        latency = (time.perf_counter() - t0) * 1000
        try:
            choice = data["choices"][0]
            text = _content_text(choice["message"].get("content"))
            tool_calls = clean_tool_calls(choice["message"].get("tool_calls")) or []
        except (KeyError, IndexError, TypeError, AttributeError):
            raise ProviderError(200, self.provider_name, "unexpected response shape") from None
        usage = data.get("usage") or {}
        inp = int(usage.get("prompt_tokens") or 0)
        out = int(usage.get("completion_tokens") or 0)
        cached = int(((usage.get("prompt_tokens_details") or {}).get("cached_tokens")) or 0)
        resolved = str(data.get("model") or model)
        return Completion(
            text=text,
            input_tokens=inp,
            output_tokens=out,
            latency_ms=round(latency, 3),
            cost_usd=compute_cost(resolved, inp, out, cached),
            model=resolved,
            raw=data,
            tool_calls=tool_calls,
        )


# --------------------------------------------------------------------------- Anthropic


class AnthropicProvider(_HTTPBase):
    """Anthropic Messages API. System messages are moved to the top-level `system` field."""

    provider_name = "anthropic"
    default_max_tokens = 1024

    def __init__(self, api_key_env: str = "ANTHROPIC_API_KEY", timeout: float = 60, **kw: Any) -> None:
        super().__init__(api_key_env, timeout, **kw)
        self.url = ANTHROPIC_URL

    def complete(self, messages: list[dict], model: str, params: dict | None = None) -> Completion:
        key = _read_key(self.api_key_env)
        if key is None:
            raise ProviderError(None, self.provider_name, f"missing API key (set {self.api_key_env})")
        headers = {
            "x-api-key": key,
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
        }
        system_parts: list[str] = []
        msgs: list[dict] = []
        for m in messages:
            role = m.get("role")
            if role == "system":
                system_parts.append(_content_text(m.get("content")))
            else:
                msgs.append({"role": "assistant" if role == "assistant" else "user",
                             "content": m.get("content") if m.get("content") is not None else ""})
        p = dict(params or {})
        # OpenAI-only knobs the Messages API rejects.
        for k in ("logprobs", "top_logprobs", "n", "response_format", "seed",
                  "frequency_penalty", "presence_penalty"):
            p.pop(k, None)
        if "stop" in p:
            stop = p.pop("stop")
            p["stop_sequences"] = [stop] if isinstance(stop, str) else list(stop or [])
        if "max_completion_tokens" in p:
            p.setdefault("max_tokens", p.pop("max_completion_tokens"))
        payload: dict[str, Any] = {"model": model, "messages": msgs,
                                   "max_tokens": p.pop("max_tokens", self.default_max_tokens)}
        if system_parts:
            payload["system"] = "\n\n".join(system_parts)
        payload.update(p)
        t0 = time.perf_counter()
        data = self._post(self.url, headers, payload, key)
        latency = (time.perf_counter() - t0) * 1000
        blocks = data.get("content")
        if not isinstance(blocks, list):
            raise ProviderError(200, self.provider_name, "unexpected response shape")
        text = "".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")
        usage = data.get("usage") or {}
        base_in = int(usage.get("input_tokens") or 0)
        cr = int(usage.get("cache_read_input_tokens") or 0)
        cw = int(usage.get("cache_creation_input_tokens") or 0)
        out = int(usage.get("output_tokens") or 0)
        resolved = str(data.get("model") or model)
        return Completion(
            text=text,
            input_tokens=base_in + cr + cw,
            output_tokens=out,
            latency_ms=round(latency, 3),
            # compute_cost expects cache reads and writes both included in input_tokens.
            cost_usd=compute_cost(resolved, base_in + cr + cw, out, cr, cw),
            model=resolved,
            raw=data,
            tool_calls=clean_tool_calls([{"name": b.get("name"), "arguments": b.get("input")} for b in blocks
                                         if isinstance(b, dict) and b.get("type") == "tool_use"]),
        )


# --------------------------------------------------------------------------- Fake


def _stable_hash(s: str) -> int:
    return int.from_bytes(hashlib.sha256(s.encode("utf-8")).digest()[:8], "big")


_FAKE_PREFIXES = ("Answer", "Response", "Reply", "Result", "Output", "Solution", "Verdict", "Outcome")


class FakeProvider:
    """Deterministic offline provider for tests and demos (no network, no key).

    Output = "<Prefix>: <last user message>", where the prefix depends on (seed, model),
    so two models usually differ. Tokens are word counts; latency is derived from the hash.
    """

    provider_name = "fake"

    def __init__(self, seed: int = 0) -> None:
        self.seed = seed

    def __repr__(self) -> str:
        return f"FakeProvider(seed={self.seed})"

    def complete(self, messages: list[dict], model: str, params: dict | None = None) -> Completion:
        last_user = ""
        for m in reversed(messages):
            if m.get("role", "user") == "user":
                last_user = _content_text(m.get("content"))
                break
        h = _stable_hash(f"{self.seed}:{model}")
        text = f"{_FAKE_PREFIXES[h % len(_FAKE_PREFIXES)]}: {last_user.strip()}"
        inp = sum(len(_content_text(m.get("content")).split()) for m in messages)
        out = len(text.split())
        latency = float(20 + (h >> 8) % 180 + out * 2)
        return Completion(
            text=text,
            input_tokens=inp,
            output_tokens=out,
            latency_ms=latency,
            cost_usd=compute_cost(model, inp, out),
            model=model,
            raw=None,
            tool_calls=[],
        )


# --------------------------------------------------------------------------- Ollama (local)

_OLLAMA_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}$")
# Caller params the native chat API receives, as `options` (OpenAI names mapped to Ollama's).
_OLLAMA_OPTIONS = {
    "temperature": "temperature",
    "top_p": "top_p",
    "top_k": "top_k",
    "seed": "seed",
    "stop": "stop",
    "num_predict": "num_predict",
    "max_tokens": "num_predict",
    "max_completion_tokens": "num_predict",
}
# Ceilings on caller-supplied generation options: experiment variant params come from API requests
# and the local model server is shared, so no call may ask for unbounded generation.
OLLAMA_MAX_PREDICT = 2048
_OLLAMA_MAX_STOP = 4
_OLLAMA_MAX_STOP_LEN = 64
_OLLAMA_MAX_TOOLS = 32


def _ollama_option(name: str, value: Any) -> Any:
    """Validate and clamp one caller option; an invalid value is a ProviderError, never forwarded."""
    try:
        if name == "num_predict":
            if isinstance(value, bool):
                raise TypeError
            return min(max(int(value), 1), OLLAMA_MAX_PREDICT)
        if name in ("top_k", "seed"):
            if isinstance(value, bool) or not isinstance(value, int):
                raise TypeError
            return value
        if name in ("temperature", "top_p"):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise TypeError
            return float(value)
        if name == "stop":
            stops = [value] if isinstance(value, str) else value
            if (
                not isinstance(stops, list)
                or len(stops) > _OLLAMA_MAX_STOP
                or not all(isinstance(x, str) and len(x) <= _OLLAMA_MAX_STOP_LEN for x in stops)
            ):
                raise TypeError
            return list(stops)
    except (TypeError, ValueError, OverflowError):
        raise ProviderError(None, "ollama", f"invalid generation option {name!r}") from None
    raise ProviderError(None, "ollama", f"unsupported generation option {name!r}")


def _ollama_tools(tools: Any) -> list[dict]:
    """The caller's `tools`, checked for shape: a list of `{"type": "function", "function": {"name", ...}}`."""
    ok = isinstance(tools, list) and len(tools) <= _OLLAMA_MAX_TOOLS and all(
        isinstance(t, dict) and t.get("type") == "function" and isinstance(t.get("function"), dict)
        and isinstance(t["function"].get("name"), str) and t["function"]["name"].strip() for t in tools
    )
    if not ok:
        raise ProviderError(None, "ollama", "invalid generation option 'tools'")
    return tools


def _not_configured() -> ProviderError:
    return ProviderError(
        None,
        "ollama",
        "no local model endpoint configured (MATRIX_LOCAL_LLM_URL must be listed in MATRIX_LOCAL_MODEL_ENDPOINTS)",
    )


def allowed_local_judge_models() -> list[str]:
    """Local model names an experiment or judge may call: the operator's local models (chat,
    embedding, vision, `MATRIX_GATEWAY_LOCAL_MODELS`) plus `MATRIX_JUDGE_MODEL` (default
    `DEFAULT_LOCAL_JUDGE_MODEL`). Names come only from the operator's environment."""
    # Imported here: the gateway package loads lazily and must not load with the evals library.
    from matrix_server.gateway.local_catalog import is_cloud_model, local_model_names

    judge = (os.environ.get("MATRIX_JUDGE_MODEL") or "").strip() or DEFAULT_LOCAL_JUDGE_MODEL
    out = list(local_model_names())
    if _OLLAMA_MODEL_RE.match(judge) and not is_cloud_model(judge) and judge not in out:
        out.append(judge)
    return out


class OllamaProvider:
    """Local model server through the ADR-016 exception: native Ollama `POST /api/chat`.

    The URL is never an argument: it is `MATRIX_LOCAL_LLM_URL`, honoured only when listed in
    `MATRIX_LOCAL_MODEL_ENDPOINTS`, read at call time; every request goes through
    `egress.local_model_client(purpose="model")` (listed host, inference paths only, every
    redirect hop checked, private addresses only). Model names must be operator-approved
    (`allowed_local_judge_models`) and Ollama `*-cloud` models are refused, so prompts and datasets
    never leave the machine. `format: "json"` is the only accepted format (the judge asks for it). `tools`
    (function definitions, the OpenAI form) are offered to the model as they are; nothing here runs them.
    Local inference has no price: `cost_usd` is 0.
    """

    provider_name = "ollama"

    def __init__(
        self,
        timeout: float = 120.0,
        max_response_bytes: int = 5_000_000,
        served_models: tuple[str, ...] = (),
    ) -> None:
        self.timeout = float(timeout)
        self.max_response_bytes = int(max_response_bytes)
        # A1: tags that serve a registry version of the calling experiment's project (checked by the caller
        # against the binding), accepted beside the operator-approved models. Cloud models stay refused.
        self.served_models = tuple(m.removesuffix(":latest") for m in served_models if isinstance(m, str))

    def __repr__(self) -> str:
        return f"OllamaProvider(timeout={self.timeout!r})"

    def _check_model(self, model: str) -> None:
        from matrix_server.gateway.local_catalog import is_cloud_model

        if not isinstance(model, str) or not _OLLAMA_MODEL_RE.match(model):
            raise ProviderError(None, "ollama", "invalid model name")
        if is_cloud_model(model):
            raise ProviderError(None, "ollama", "Ollama cloud models are refused (prompts would leave the machine)")
        allowed = {m.removesuffix(":latest") for m in allowed_local_judge_models()} | set(self.served_models)
        if model.removesuffix(":latest") not in allowed:
            # Generic to the caller (the text lands in experiment cells); details stay in the log.
            logger.warning("ollama judge model %r refused; operator-approved: %s", model, sorted(allowed))
            raise ProviderError(None, "ollama", "model is not allowed (not in the operator-approved local models)")

    def complete(self, messages: list[dict], model: str, params: dict | None = None) -> Completion:
        self._check_model(model)
        base = resolve_local_model_base_url()
        if base is None:
            raise _not_configured()
        url = f"{base.removesuffix('/v1')}/api/chat"
        options: dict[str, Any] = {}
        p = dict(params or {})
        for key, target in _OLLAMA_OPTIONS.items():
            if key in p and p[key] is not None:
                options.setdefault(target, _ollama_option(target, p[key]))
        options["num_predict"] = options.get("num_predict", OLLAMA_MAX_PREDICT)
        payload: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": str(m.get("role") or "user"), "content": _content_text(m.get("content"))}
                for m in messages
            ],
            "stream": False,
        }
        if p.get("format") == "json":
            payload["format"] = "json"
        if p.get("tools"):
            payload["tools"] = _ollama_tools(p["tools"])
        if options:
            payload["options"] = options
        client = local_model_client(
            purpose="model", timeout=call_timeout(self.timeout), max_response_bytes=self.max_response_bytes
        )
        t0 = time.perf_counter()
        try:
            resp = client.post(url, json=payload)
        except EgressError as exc:
            raise ProviderError(None, self.provider_name, f"local model request refused or failed: {exc.reason}") \
                from None
        latency = (time.perf_counter() - t0) * 1000
        if resp.status_code >= 400:
            try:
                text = _error_text_of(resp.json(), resp.text)
            except ValueError:
                text = resp.text[:1000]
            raise ProviderError(resp.status_code, self.provider_name, _sanitize(text, None))
        if not resp.is_success:
            raise ProviderError(resp.status_code, self.provider_name, "unexpected response status")
        try:
            data = resp.json()
            text = _content_text(data["message"].get("content"))
            tool_calls = clean_tool_calls(data["message"].get("tool_calls")) or []
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ProviderError(resp.status_code, self.provider_name, "unexpected response shape") from None
        inp = int(data.get("prompt_eval_count") or 0)
        out = int(data.get("eval_count") or 0)
        return Completion(
            text=text,
            input_tokens=inp,
            output_tokens=out,
            latency_ms=round(latency, 3),
            cost_usd=0.0,
            model=str(data.get("model") or model),
            raw=data,
            tool_calls=tool_calls,
        )


def _error_text_of(data: Any, fallback: str) -> str:
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict) and isinstance(err.get("message"), str):
            return err["message"]
        if isinstance(err, str):
            return err
    return fallback[:1000]


# --------------------------------------------------------------------------- registry

_PROVIDERS: dict[str, Callable[..., LLMProvider]] = {
    "openai": OpenAICompatibleProvider,
    "anthropic": AnthropicProvider,
    "ollama": OllamaProvider,
    "fake": FakeProvider,
}


def register_provider(name: str, factory: Callable[..., LLMProvider]) -> None:
    _PROVIDERS[name.strip().lower()] = factory


def get_provider(name: str, **opts: Any) -> LLMProvider:
    key = (name or "").strip().lower()
    if key not in _PROVIDERS:
        raise ValueError(f"unknown provider {name!r}; available: {sorted(_PROVIDERS)}")
    return _PROVIDERS[key](**opts)


# --------------------------------------------------------------------------- embedders


class OpenAIEmbedder(_HTTPBase):
    provider_name = "openai"

    def __init__(
        self,
        model: str = "text-embedding-3-small",
        base_url: str | None = None,
        api_key_env: str = "OPENAI_API_KEY",
        timeout: float = 60,
        **kw: Any,
    ) -> None:
        super().__init__(api_key_env, timeout, **kw)
        self.model = model
        self.base_url = (base_url or OPENAI_BASE_URL).rstrip("/")
        self._custom_url = base_url is not None

    def __repr__(self) -> str:
        return f"OpenAIEmbedder(model={self.model!r}, base_url={self.base_url!r}, api_key_env={self.api_key_env!r})"

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        key = _read_key(self.api_key_env)
        if key is None and not self._custom_url:
            raise ProviderError(None, self.provider_name, f"missing API key (set {self.api_key_env})")
        headers = {"content-type": "application/json"}
        if key:
            headers["authorization"] = f"Bearer {key}"
        data = self._post(f"{self.base_url}/embeddings", headers, {"model": self.model, "input": list(texts)}, key)
        try:
            rows = sorted(data["data"], key=lambda r: r.get("index", 0))
            vecs = [[float(x) for x in r["embedding"]] for r in rows]
        except (KeyError, TypeError, ValueError):
            raise ProviderError(200, self.provider_name, "unexpected response shape") from None
        if len(vecs) != len(texts):
            raise ProviderError(200, self.provider_name, "embedding count mismatch")
        return vecs


class OllamaEmbedder:
    """Embeddings from the local model server, reusing the Vectors client (`embed_texts_ollama`):
    `egress.local_model_client(purpose="embedding")`, same operator-only endpoint rules as
    `OllamaProvider`. `model=None` means `MATRIX_LOCAL_EMBED_MODEL` (default `all-minilm`)."""

    provider_name = "ollama"

    def __init__(self, model: str | None = None, timeout: float = 60.0) -> None:
        self.model = model
        self.timeout = float(timeout)

    def __repr__(self) -> str:
        return f"OllamaEmbedder(model={self.model!r})"

    def resolved_model(self) -> str:
        """The model asked for: `model`, else the operator's `MATRIX_LOCAL_EMBED_MODEL`."""
        if self.model:
            return self.model
        from matrix_server.egress.local_models import get_local_model_settings

        return get_local_model_settings().local_embed_model

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        # Imported here: the vectors package must not load with the evals library.
        from matrix_server.vectors.embeddings import embed_texts_ollama
        from matrix_server.vectors.projection import EngineUnavailable

        model = self.resolved_model()
        OllamaProvider()._check_model(model)  # operator-approved, never `*-cloud` (J3, E1 LOW 6)
        try:
            return embed_texts_ollama(list(texts), model=model, timeout=call_timeout(self.timeout))
        except EngineUnavailable as exc:
            raise ProviderError(None, self.provider_name, _sanitize(str(exc), None)) from None


_TOKEN_RX = re.compile(r"\w+", re.UNICODE)


class HashingEmbedder:
    """Offline bag-of-words embedder (signed feature hashing, L2-normalized).

    Deterministic across processes; captures lexical overlap only. For tests/demo.
    """

    def __init__(self, dim: int = 256) -> None:
        if dim < 1:
            raise ValueError("dim must be >= 1")
        self.dim = dim

    def __repr__(self) -> str:
        return f"HashingEmbedder(dim={self.dim})"

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for t in texts:
            vec = [0.0] * self.dim
            for tok in _TOKEN_RX.findall((t or "").lower()):
                h = int.from_bytes(hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest(), "big")
                vec[h % self.dim] += 1.0 if (h >> 63) & 1 else -1.0
            norm = math.sqrt(sum(v * v for v in vec))
            out.append([v / norm for v in vec] if norm > 0 else vec)
        return out
