"""Operator-trusted local model endpoints (ADR-016, exception to ADR-012).

The egress policy blocks private and loopback addresses, but the local model server (Ollama, or
llama.cpp/vLLM with an OpenAI-compatible API) lives on `127.0.0.1` or on the compose network. The
operator lists those servers in `MATRIX_LOCAL_MODEL_ENDPOINTS`; `local_model_client(...)` may then
reach them even when they resolve to a private address, under these rules:

- only for the purposes in `LOCAL_MODEL_PURPOSES` (`model`, `embedding`);
- scheme, host and port must match a listed endpoint exactly;
- only inference paths (`LOCAL_MODEL_PATHS`) and GET/HEAD/POST: the model server's admin API
  (Ollama pull/push/create/delete/copy/blobs, llama.cpp slots/props) stays out of reach;
- every hop of a redirect is checked against the same list (anything else is refused);
- every resolved address must be private or loopback: a listed name that resolves to a public
  address (NXDOMAIN hijacking, search domains) is refused, so prompts never leave the machine;
- link-local, metadata, multicast and unspecified addresses stay refused even if listed;
- the list comes only from the operator's environment, never from request data, and is frozen
  when the client is built.

`egress_client(...)` (user URLs) never consults this list.
"""

from __future__ import annotations

import contextlib
import contextvars
import ipaddress
import logging
import os
import re
import ssl
import threading
from collections import OrderedDict
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.orm import Session

from matrix_server.egress import client as _client_mod
from matrix_server.egress.client import EgressClient, _PinnedTransport
from matrix_server.egress.policy import (
    _DEFAULT_PORTS,
    _FORBIDDEN_URL_CHARS,
    FORBIDDEN,
    MAX_URL_CHARS,
    PRIVATE,
    EgressError,
    EgressSettings,
    EgressTarget,
    _resolve,
    classify_ip,
    normalize_host,
)
from matrix_server.net import no_cookie_jar

logger = logging.getLogger("matrix_server.egress.local_models")

LOCAL_MODEL_PURPOSES = frozenset({"model", "embedding"})
LOCAL_MODEL_METHODS = frozenset({"GET", "HEAD", "POST"})
# Inference API only (exact match on the normalized path, query ignored): Ollama native, OpenAI-
# compatible (Ollama /v1, vLLM, llama.cpp) and llama.cpp native. No percent-encoding is accepted.
LOCAL_MODEL_PATHS = frozenset(
    {
        "/", "/health", "/version",
        "/api/version", "/api/tags", "/api/ps", "/api/show",
        "/api/chat", "/api/generate", "/api/embed", "/api/embeddings",
        "/v1/models", "/v1/chat/completions", "/v1/completions", "/v1/embeddings",
        "/completion", "/completions", "/embedding", "/embeddings", "/tokenize", "/detokenize",
    }
)
_MODEL_INFO_PATH_RE = re.compile(r"^/v1/models/[A-Za-z0-9._:-]+$")


class LocalModelSettings(BaseSettings):
    """Operator configuration for local model servers. Never derived from request data."""

    model_config = SettingsConfigDict(env_prefix="MATRIX_")

    # Comma-separated base URLs, e.g. "http://ollama:11434,http://127.0.0.1:11434". Empty = none.
    local_model_endpoints: str = ""
    # Base URL the engines use; honoured only if it is one of `local_model_endpoints`.
    local_llm_url: str = "http://127.0.0.1:11434"
    local_chat_model: str = "qwen2.5:0.5b"
    local_embed_model: str = "all-minilm"
    local_vision_model: str = "moondream"


@dataclass(frozen=True)
class LocalEndpoint:
    scheme: str
    host: str  # normalized: lowercase hostname, "localhost", or IP without brackets
    port: int

    @property
    def base_url(self) -> str:
        netloc = f"[{self.host}]" if ":" in self.host else self.host
        return f"{self.scheme}://{netloc}:{self.port}"


def _normalize_local_host(raw: str) -> str:
    host = raw.strip().lower().removesuffix(".")
    if host == "localhost":
        return host
    norm = normalize_host(raw)
    return str(norm)


def _split(url: str) -> tuple[str, str, int, Any]:
    """(scheme, normalized host, port, SplitResult) of an http(s) URL without credentials."""
    if not isinstance(url, str) or not url or len(url) > MAX_URL_CHARS:
        raise EgressError("invalid_url", "invalid or too long URL")
    if _FORBIDDEN_URL_CHARS.search(url):
        raise EgressError("invalid_url", "URL contains forbidden characters")
    try:
        parts = urlsplit(url)
        port = parts.port
        raw_host = parts.hostname
    except ValueError as exc:
        raise EgressError("invalid_url", "invalid URL") from exc
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS:
        raise EgressError("scheme_not_allowed", "only http and https are allowed")
    if "@" in parts.netloc or parts.username is not None or parts.password is not None:
        raise EgressError("userinfo_not_allowed", "credentials in the URL are not allowed")
    if not raw_host:
        raise EgressError("invalid_host", "missing host")
    host = _normalize_local_host(raw_host)
    return scheme, host, port if port is not None else _DEFAULT_PORTS[scheme], parts


def parse_local_endpoints(raw: str, variable: str = "MATRIX_LOCAL_MODEL_ENDPOINTS") -> tuple[LocalEndpoint, ...]:
    """Parse an endpoint list (`variable`, for the log). Invalid entries are skipped with a warning (fail closed)."""
    out: list[LocalEndpoint] = []
    for entry in (raw or "").split(","):
        entry = entry.strip()
        if not entry:
            continue
        try:
            scheme, host, port, _ = _split(entry)
        except EgressError as exc:
            logger.warning("ignoring invalid %s entry (%s)", variable, exc.reason)
            continue
        ep = LocalEndpoint(scheme, host, port)
        if ep not in out:
            out.append(ep)
    return tuple(out)


def _is_loopback(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.scope_id:
            return False
        if addr.ipv4_mapped is not None:
            addr = addr.ipv4_mapped
    return addr.is_loopback


def _loopback_only(ips: list[str], host: str) -> list[str]:
    """Resolved addresses of a listed `localhost` endpoint, cut to loopback ones, IPv4 first (Ciclo 5, S1).

    macOS resolves `localhost` to `::1` before `127.0.0.1`, and some systems also list `fe80::1%lo0`.
    The connection is pinned to a loopback address, so the other answers are dropped instead of failing
    the whole endpoint; a `localhost` with no loopback answer at all (a tampered hosts file) is refused.
    IPv4 comes first because Ollama listens on `127.0.0.1` by default, not on `::1`."""
    loop = [ip for ip in ips if _is_loopback(ip)]
    if not loop:
        raise EgressError("forbidden_address", f"host {host} resolves to no loopback address", host=host)
    return sorted(loop, key=lambda ip: ":" in ip)  # stable: keeps the resolver's order within a family


def pin_local_target(
    url: str, *, endpoints: tuple[LocalEndpoint, ...], what: str = "a local model endpoint"
) -> tuple[EgressTarget, httpx.URL]:
    """`url` pinned to one resolved private/loopback IP, and the URL as httpx puts it on the wire.

    Shared by the clients of operator-listed local servers (models here, rule webhooks in `local_webhooks`):
    the endpoint must be listed (`what` names the list in the refusal) and every resolved address must be local."""
    scheme, host, port, parts = _split(url)
    if LocalEndpoint(scheme, host, port) not in endpoints:
        raise EgressError("local_endpoint_not_allowed", f"host {host} is not {what}", host=host)
    try:
        ips = [str(ipaddress.ip_address(host))]
    except ValueError:
        ips = _resolve(host, port)
        if host == "localhost":
            ips = _loopback_only(ips, host)
    for ip in ips:
        try:
            verdict = classify_ip(ip)
        except ValueError:
            verdict = FORBIDDEN
        if verdict == FORBIDDEN:  # link-local/metadata/multicast stay refused even when listed
            raise EgressError(verdict, f"host {host} resolves to a blocked address", host=host)
        if verdict != PRIVATE:  # a "local" endpoint that resolves to a public address is not local
            raise EgressError("public_address", f"host {host} resolves to a public address", host=host)
    netloc_host = f"[{host}]" if ":" in host else host
    netloc = netloc_host if parts.port is None else f"{netloc_host}:{port}"
    normalized = urlunsplit((scheme, netloc, parts.path or "/", parts.query, ""))
    try:
        parsed = httpx.URL(normalized)
    except httpx.InvalidURL as exc:
        raise EgressError("invalid_url", "invalid URL", host=host) from exc
    if parsed.raw_host.decode("ascii").lower() != host or (parsed.port or _DEFAULT_PORTS[scheme]) != port:
        raise EgressError("invalid_url", "ambiguous URL", host=host)
    if parsed.userinfo:
        raise EgressError("userinfo_not_allowed", "credentials in the URL are not allowed", host=host)
    return EgressTarget(url=normalized, host=host, ip=ips[0], port=port), parsed


def check_local_url(url: str, *, endpoints: tuple[LocalEndpoint, ...], purpose: str) -> EgressTarget:
    """Validate `url` against the operator's local endpoints and pin it to one resolved IP."""
    if purpose not in LOCAL_MODEL_PURPOSES:
        raise EgressError("purpose_not_allowed", "local model endpoints serve only model/embedding")
    target, parsed = pin_local_target(url, endpoints=endpoints)
    # httpx has removed dot segments: this is the path on the wire. Percent-encoding is refused
    # because the server decodes it before routing (`/api/%70ull` is `/api/pull`).
    wire_path = parsed.raw_path.split(b"?", 1)[0].decode("ascii")
    if "%" in wire_path or not (wire_path in LOCAL_MODEL_PATHS or _MODEL_INFO_PATH_RE.match(wire_path)):
        raise EgressError("local_path_not_allowed", "path is not a model inference endpoint", host=target.host)
    return target


@dataclass
class SuccessTally:
    """Successful local-model requests counted instead of audited one by one (see `aggregate_success_audit`)."""

    requests: int = 0


_SUCCESS_TALLY: contextvars.ContextVar[SuccessTally | None] = contextvars.ContextVar("local_success_tally", default=None)


@contextlib.contextmanager
def aggregate_success_audit() -> Iterator[SuccessTally]:
    """Within the block (this thread/context), a 2xx answer from a local model server is counted in the
    yielded tally and gets no `egress.request` audit row; refusals, errors and non-2xx answers are still
    audited one by one. For read-only routes (`/vectors/*`, audit S-4) whose caller writes one summary row
    from the tally, so a GET that embeds 200 texts does not leave 7 rows."""
    tally = SuccessTally()
    token = _SUCCESS_TALLY.set(tally)
    try:
        yield tally
    finally:
        _SUCCESS_TALLY.reset(token)


def log_unrecorded_successes(
    requests: int,
    *,
    action: str,
    project_id: str | None,
    route: str | None = None,
    error: BaseException | None = None,
) -> None:
    """Z1-L2: the summary row for a tally could not be written. Those calls got no `egress.request` row
    either, so they are now in no audit table: say so at ERROR, with how many went unrecorded."""
    logger.error(
        "audit summary %s NOT recorded: %d successful local-model call(s) left without an audit row "
        "(project=%s route=%s)",
        action,
        requests,
        project_id,
        route,
        exc_info=error,
    )


# Pooled connections to the operator's local model servers (audit R-10). No cap on open connections
# (the local model gate caps the callers); a few idle ones are kept briefly for the next call.
LOCAL_POOL_LIMITS = httpx.Limits(max_connections=None, max_keepalive_connections=8, keepalive_expiry=5.0)
_MAX_POOLED_TARGETS = 32


class _LocalClientPool:
    """One `httpx.Client` per pinned local endpoint (scheme, host, validated IP, port, TLS context).

    The key holds the IP that `check_local_url` validated for this request, so pooling never widens the
    policy: a client only ever dials that IP, and a DNS change yields a new key (a new pinned client).
    httpx clients are thread-safe; the pool is shared by every thread and every project of the process,
    so its clients keep no cookies (`net.no_cookie_jar`, Z1 of cycle 5): a `Set-Cookie` answered to one
    project's call is never sent with another's.

    Callers hold a client with `acquire` and give it back with `release`. Past `_MAX_POOLED_TARGETS`
    endpoints the oldest entry leaves the pool: it is closed at once when no request uses it, otherwise
    when its last request releases it (Z1 of cycle 5), so its sockets never outlive their use."""

    def __init__(self) -> None:
        self._clients: OrderedDict[tuple[Any, ...], httpx.Client] = OrderedDict()
        self._in_use: dict[httpx.Client, int] = {}  # requests holding each client (acquire/release)
        self._lock = threading.Lock()
        self.created = 0  # clients built since start (tests assert reuse)

    def get(self, target: EgressTarget, ssl_context: ssl.SSLContext) -> httpx.Client:
        """The pooled client for `target` without holding it (tests; requests use `acquire`)."""
        client, evicted = self._get(target, ssl_context, hold=False)
        self._close(evicted)
        return client

    def acquire(self, target: EgressTarget, ssl_context: ssl.SSLContext) -> httpx.Client:
        """The pooled client for `target`, held until `release(client)`."""
        client, evicted = self._get(target, ssl_context, hold=True)
        self._close(evicted)
        return client

    def release(self, client: httpx.Client) -> None:
        """Gives back a client from `acquire`; closes it if it left the pool and nobody else holds it."""
        with self._lock:
            left = self._in_use.get(client, 0) - 1
            if left > 0:
                self._in_use[client] = left
                return
            self._in_use.pop(client, None)
            retired = not any(c is client for c in self._clients.values())
        if retired:
            client.close()

    def _get(
        self, target: EgressTarget, ssl_context: ssl.SSLContext, *, hold: bool
    ) -> tuple[httpx.Client, list[httpx.Client]]:
        scheme = target.url.split(":", 1)[0]
        # The test dialer (`set_dialer_for_tests`) changes where the IP is dialed: part of the key, so a
        # kept connection is never reused for another mapping. None in production.
        dialer = _client_mod._dialer
        dialed = dialer(target.ip, target.port) if dialer is not None else None
        key = (scheme, target.host, target.ip, target.port, dialed, ssl_context)
        evicted: list[httpx.Client] = []
        with self._lock:
            client = self._clients.get(key)
            if client is not None and not client.is_closed:
                self._clients.move_to_end(key)
            else:
                transport = _PinnedTransport(target, ssl_context, limits=LOCAL_POOL_LIMITS)
                client = httpx.Client(
                    transport=transport, trust_env=False, follow_redirects=False, cookies=no_cookie_jar()
                )
                self._clients[key] = client
                self.created += 1
                while len(self._clients) > _MAX_POOLED_TARGETS:
                    _, old = self._clients.popitem(last=False)
                    if not self._in_use.get(old):
                        evicted.append(old)  # idle: closed now; a held one is closed by its last release
            if hold:
                self._in_use[client] = self._in_use.get(client, 0) + 1
            return client, evicted

    @staticmethod
    def _close(clients: list[httpx.Client]) -> None:
        for client in clients:  # outside the lock: closing drains the client's connection pool
            client.close()

    def _forget_after_fork(self) -> None:
        # A forked child must not share its parent's sockets: it starts with an empty pool.
        self._clients = OrderedDict()
        self._in_use = {}
        self._lock = threading.Lock()


_LOCAL_POOL = _LocalClientPool()
if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_LOCAL_POOL._forget_after_fork)


class LocalModelClient(EgressClient):
    """`EgressClient` whose every hop is checked by `check_local_url` against a frozen endpoint list.

    Same pinning, caps, redirect handling and audit rows as the user-URL client (`trust_env=False`,
    no proxy), restricted to GET/HEAD/POST. Without a `session_factory` (health probes) attempts are
    logged instead of audited. The object itself is cheap (it freezes the endpoint list when built);
    the HTTP connections behind it come from a process-wide pool per pinned endpoint (R-10).
    """

    allowed_methods = LOCAL_MODEL_METHODS

    def __init__(
        self,
        *,
        project_id: str | None,
        session_factory: Callable[[], Session] | None,
        purpose: str,
        timeout: float,
        max_response_bytes: int,
        max_redirects: int,
        settings: LocalModelSettings,
    ) -> None:
        if purpose not in LOCAL_MODEL_PURPOSES:
            raise ValueError(f"purpose must be one of {sorted(LOCAL_MODEL_PURPOSES)}")
        super().__init__(
            project_id=project_id or "",
            session_factory=session_factory,  # type: ignore[arg-type]
            purpose=purpose,
            timeout=timeout,
            max_response_bytes=max_response_bytes,
            max_redirects=max_redirects,
            # Ports are governed by the endpoint list; the request-size cap is shared with ADR-012.
            settings=EgressSettings(),
        )
        self.project_id = project_id  # type: ignore[assignment]
        self._endpoints: tuple[LocalEndpoint, ...] = parse_local_endpoints(settings.local_model_endpoints)

    @property
    def endpoints(self) -> tuple[LocalEndpoint, ...]:
        return self._endpoints

    def _check(self, url: str) -> EgressTarget:
        return check_local_url(url, endpoints=self._endpoints, purpose=self.purpose)

    def _http_client(self, target: EgressTarget, deadline: float | None = None) -> tuple[httpx.Client, bool]:
        # Shared and kept open: the TCP connection and the TLS context are reused across calls (R-10).
        # Held until `_release_http_client`, so an endpoint pushed out of the pool meanwhile is closed
        # only once this hop is done.
        return _LOCAL_POOL.acquire(target, self._ssl_context), False

    def _release_http_client(self, client: httpx.Client, owned: bool) -> None:
        _LOCAL_POOL.release(client)

    def _audit(self, host: str | None, **detail: Any) -> None:
        if self.session_factory is None:
            logger.info("egress.request local host=%s purpose=%s %s", host, self.purpose, detail)
            return
        tally = _SUCCESS_TALLY.get()
        status = detail.get("status")
        if tally is not None and isinstance(status, int) and 200 <= status < 300 and "reason" not in detail:
            tally.requests += 1
            return
        super()._audit(host, **{"local": True, **detail})


def get_local_model_settings() -> LocalModelSettings:
    """Fresh read of the operator's environment (not cached, so tests and reloads see changes)."""
    return LocalModelSettings()


def local_model_client(
    *,
    purpose: str,
    project_id: str | None = None,
    session_factory: Callable[[], Session] | None = None,
    timeout: float = 120.0,
    max_response_bytes: int = 20_000_000,
    max_redirects: int = 3,
    settings: LocalModelSettings | None = None,
) -> LocalModelClient:
    """Client for the operator's local model servers (`purpose` must be `model` or `embedding`)."""
    return LocalModelClient(
        project_id=project_id,
        session_factory=session_factory,
        purpose=purpose,
        timeout=timeout,
        max_response_bytes=max_response_bytes,
        max_redirects=max_redirects,
        settings=settings or get_local_model_settings(),
    )


def resolve_local_model_base_url(settings: LocalModelSettings | None = None) -> str | None:
    """`MATRIX_LOCAL_LLM_URL` normalized (no trailing slash) if it is a listed endpoint, else None."""
    settings = settings or get_local_model_settings()
    endpoints = parse_local_endpoints(settings.local_model_endpoints)
    try:
        scheme, host, port, parts = _split(settings.local_llm_url.strip())
    except EgressError:
        return None
    ep = LocalEndpoint(scheme, host, port)
    if ep not in endpoints:
        return None
    return ep.base_url + parts.path.rstrip("/")


def local_llm_available(timeout: float = 2.0, settings: LocalModelSettings | None = None) -> bool:
    """True if the configured local model server answers `GET /api/tags` (Ollama) or `/v1/models`."""
    settings = settings or get_local_model_settings()
    base = resolve_local_model_base_url(settings)
    if base is None:
        return False
    client = local_model_client(purpose="model", timeout=timeout, max_response_bytes=5_000_000, settings=settings)
    for path in ("/api/tags", "/v1/models"):
        try:
            if client.get(base + path).is_success:
                return True
        except EgressError:
            continue
    return False


__all__ = [
    "LOCAL_MODEL_METHODS",
    "LOCAL_MODEL_PATHS",
    "LOCAL_MODEL_PURPOSES",
    "LocalEndpoint",
    "LocalModelClient",
    "LocalModelSettings",
    "check_local_url",
    "get_local_model_settings",
    "local_llm_available",
    "local_model_client",
    "parse_local_endpoints",
    "pin_local_target",
    "resolve_local_model_base_url",
]
