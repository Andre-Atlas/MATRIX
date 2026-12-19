"""Streaming POST to an operator-listed local model server (ADR-016) for the gateway SSE proxy (L2).

`egress.local_model_client` reads whole responses, which is right for engines but not for SSE. This
module streams with the same policy and without widening it:

- the client is built by `local_model_client(purpose=...)` (never with `settings=`), so the endpoint
  list is the operator's, read once and frozen, and the purpose is `model` or `embedding` only;
- the URL is validated by `egress.local_models.check_local_url` against that frozen list: scheme,
  host and port of a listed endpoint, inference paths only, resolved addresses private/loopback;
- the TCP connection is pinned to the validated IP (the `Host` header and TLS use the name), so a
  DNS answer that changes between the check and the connect cannot redirect the stream;
- only POST, no redirects at all (a 3xx is refused, stricter than the buffered client), no proxy
  (`trust_env=False`), `accept-encoding: identity`, a total byte cap, a per-line cap, an idle read
  timeout and a total deadline;
- every attempt writes the same `egress.request` audit row (`local: true`) through the client, in a
  short session of its own: no DB connection is held while the stream is open;
- the async client is shared per event loop and pinned endpoint (scheme, host, validated IP, port) with
  the process's TLS context, so a stream opens no new client and loads no CA bundle (audit R-10). A
  stream closed before its end closes its own connection; only finished ones go back to the pool.
"""

from __future__ import annotations

import asyncio
import ssl
import threading
import time
import weakref
from collections import OrderedDict
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import anyio
import httpcore
import httpx
from sqlalchemy.orm import Session

from matrix_server.egress.client import ONE_SHOT_LIMITS
from matrix_server.egress.local_models import (
    LOCAL_POOL_LIMITS,
    LocalModelClient,
    check_local_url,
    local_model_client,
)
from matrix_server.egress.policy import EgressError, EgressTarget
from matrix_server.net import no_cookie_jar

MAX_LINE_BYTES = 1_000_000


class _PinnedAsyncBackend(httpcore.AsyncNetworkBackend):
    """Dials the validated IP for the validated host only."""

    def __init__(self, host: str, ip: str) -> None:
        self._host = host
        self._ip = ip
        self._inner = httpcore.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> httpcore.AsyncNetworkStream:
        if host.lower() != self._host:
            raise httpcore.ConnectError("unexpected host for pinned connection")
        return await self._inner.connect_tcp(
            self._ip, port, timeout=timeout, local_address=local_address, socket_options=socket_options
        )

    async def connect_unix_socket(self, path: str, timeout: float | None = None, socket_options: Any = None):
        raise httpcore.ConnectError("unix sockets are not allowed")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class _PinnedAsyncTransport(httpx.AsyncHTTPTransport):
    def __init__(
        self, target: EgressTarget, ssl_context: ssl.SSLContext, *, limits: httpx.Limits = ONE_SHOT_LIMITS
    ) -> None:
        super().__init__(verify=ssl_context, trust_env=False)
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=ssl_context,
            max_connections=limits.max_connections,
            max_keepalive_connections=limits.max_keepalive_connections,
            keepalive_expiry=limits.keepalive_expiry,
            network_backend=_PinnedAsyncBackend(target.host, target.ip),
        )


# Pinned endpoints kept per event loop; past it the least recently used one leaves the pool (Z1 of cycle 5).
_MAX_STREAM_TARGETS = 32


class _StreamClientPool:
    """One `httpx.AsyncClient` per running event loop and pinned endpoint (R-10).

    Connections belong to the loop that opened them, so each loop has its own clients (tests start a
    loop per test; the API process has one). The key holds the validated IP, as in the buffered pool.
    The clients keep no cookies (`net.no_cookie_jar`): they carry every project's streams.

    A stream holds its client from `acquire` to `release`. Each loop keeps at most `_MAX_STREAM_TARGETS`
    endpoints; the least recently used one leaves the pool and is closed at once when idle, otherwise by
    the release of its last stream (Z1 of cycle 5)."""

    def __init__(self) -> None:
        self._clients: weakref.WeakKeyDictionary[
            asyncio.AbstractEventLoop, OrderedDict[tuple[Any, ...], httpx.AsyncClient]
        ] = weakref.WeakKeyDictionary()
        self._in_use: dict[httpx.AsyncClient, int] = {}
        self._lock = threading.Lock()
        self.created = 0  # clients built since start (tests assert reuse)

    async def acquire(self, target: EgressTarget, ssl_context: ssl.SSLContext) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        key = (target.url.split(":", 1)[0], target.host, target.ip, target.port, ssl_context)
        evicted: list[httpx.AsyncClient] = []
        with self._lock:
            clients = self._clients.get(loop)
            if clients is None:
                clients = self._clients[loop] = OrderedDict()
            client = clients.get(key)
            if client is not None and not client.is_closed:
                clients.move_to_end(key)
            else:
                client = httpx.AsyncClient(
                    transport=_PinnedAsyncTransport(target, ssl_context, limits=LOCAL_POOL_LIMITS),
                    trust_env=False,
                    follow_redirects=False,
                    cookies=no_cookie_jar(),
                )
                clients[key] = client
                self.created += 1
                while len(clients) > _MAX_STREAM_TARGETS:
                    _, old = clients.popitem(last=False)
                    if not self._in_use.get(old):
                        evicted.append(old)
            self._in_use[client] = self._in_use.get(client, 0) + 1
        for old in evicted:
            with anyio.CancelScope(shield=True):
                await old.aclose()
        return client

    async def release(self, client: httpx.AsyncClient) -> None:
        """Gives back a client from `acquire`; closes it if it left the pool and no stream holds it."""
        loop = asyncio.get_running_loop()
        with self._lock:
            left = self._in_use.get(client, 0) - 1
            if left > 0:
                self._in_use[client] = left
                return
            self._in_use.pop(client, None)
            clients = self._clients.get(loop) or {}
            retired = not any(c is client for c in clients.values())
        if retired:
            with anyio.CancelScope(shield=True):
                await client.aclose()


_STREAM_POOL = _StreamClientPool()


class LocalStreamError(Exception):
    """The local server answered with a non-2xx status (body already read, capped)."""

    def __init__(self, status_code: int, body: str) -> None:
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code
        self.body = body


class LocalStream:
    """An open streamed response. Iterate `lines()` once, then `aclose()` (idempotent). The client is
    closed with the stream only when `owns_client` (a one-off client); a pooled one is given back
    through `release` (which closes it only if it left the pool meanwhile)."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        response: httpx.Response,
        *,
        max_bytes: int,
        deadline: float,
        host: str,
        owns_client: bool = True,
        release: Callable[[httpx.AsyncClient], Awaitable[None]] | None = None,
    ) -> None:
        self._client = client
        self._owns_client = owns_client
        self._release = release
        self._response = response
        self._max_bytes = max_bytes
        self._deadline = deadline
        self.deadline = deadline  # `time.monotonic()` instant the whole stream must end by
        self.host = host
        self.closed = False

    async def lines(self) -> AsyncIterator[str]:
        total = 0
        buf = bytearray()  # consumed in place: no copy of the rest of the buffer per line (R-10)
        try:
            async for chunk in self._response.aiter_raw():
                total += len(chunk)
                if total > self._max_bytes:
                    raise EgressError("response_too_large", "response exceeds the size limit", host=self.host)
                if time.monotonic() > self._deadline:
                    raise EgressError("timeout", "request timed out", host=self.host)
                buf += chunk
                start = 0
                while True:
                    idx = buf.find(b"\n", start)
                    if idx < 0:
                        break
                    line = bytes(buf[start:idx])
                    start = idx + 1
                    yield line.rstrip(b"\r").decode("utf-8", errors="replace")
                if start:
                    del buf[:start]
                if len(buf) > MAX_LINE_BYTES:
                    raise EgressError("response_too_large", "stream line exceeds the size limit", host=self.host)
        except httpx.TimeoutException as exc:  # idle timeout between two chunks (its text is empty)
            raise EgressError("timeout", "no data from the model server before the idle timeout", host=self.host) from exc
        except (httpx.HTTPError, ssl.SSLError, OSError) as exc:
            raise EgressError("connection_error", "connection to the model server was lost", host=self.host) from exc
        if buf:
            yield buf.rstrip(b"\r").decode("utf-8", errors="replace")

    async def aclose(self) -> None:
        if self.closed:
            return
        self.closed = True
        with anyio.CancelScope(shield=True):
            try:
                await self._response.aclose()
            finally:
                if self._owns_client:
                    await self._client.aclose()
                elif self._release is not None:
                    await self._release(self._client)


async def open_local_stream(
    url: str,
    payload: dict[str, Any],
    *,
    purpose: str,
    project_id: str | None,
    session_factory: Callable[[], Session] | None,
    timeout: float = 600.0,
    idle_timeout: float = 120.0,
    max_bytes: int = 20_000_000,
) -> LocalStream:
    """POST `payload` to `url` on a listed local endpoint and return the open stream (status 2xx).

    Raises `EgressError` (policy, connection, timeout) or `LocalStreamError` (non-2xx answer)."""
    client: LocalModelClient = local_model_client(
        purpose=purpose,
        project_id=project_id,
        session_factory=session_factory,
        timeout=timeout,
        max_response_bytes=max_bytes,
        max_redirects=0,
    )
    audit = client._audit  # same `egress.request` row as the buffered client (local: true)
    body = httpx.Request("POST", "http://x/", json=payload).read()
    try:
        if len(body) > client.settings.max_request_bytes:
            raise EgressError("request_too_large", "request body exceeds the size limit")
        # DNS resolution and the policy check are blocking: off the event loop.
        target = await anyio.to_thread.run_sync(
            lambda: check_local_url(url, endpoints=client.endpoints, purpose=client.purpose)
        )
    except EgressError as exc:
        host, reason = exc.host, exc.reason
        await anyio.to_thread.run_sync(lambda: audit(host, reason=reason))
        raise

    deadline = time.monotonic() + timeout
    # Pooled client and the process's TLS context: nothing is built per stream (R-10). The idle timeout
    # goes on the request, since the client is shared.
    aclient = await _STREAM_POOL.acquire(target, client._ssl_context)
    try:
        return await _send_stream(aclient, target, body, audit, idle_timeout, timeout, deadline, max_bytes, client)
    except BaseException:
        # The stream never reached the caller: give the pooled client back (closed if it left the pool).
        with anyio.CancelScope(shield=True):
            await _STREAM_POOL.release(aclient)
        raise


async def _send_stream(
    aclient: httpx.AsyncClient,
    target: EgressTarget,
    body: bytes,
    audit: Callable[..., None],
    idle_timeout: float,
    timeout: float,
    deadline: float,
    max_bytes: int,
    client: LocalModelClient,
) -> LocalStream:
    request_timeout = httpx.Timeout(idle_timeout, connect=min(client.settings.connect_timeout, timeout), pool=1.0)
    headers = {"content-type": "application/json", "accept": "text/event-stream", "accept-encoding": "identity"}
    try:
        request = aclient.build_request("POST", target.url, headers=headers, content=body, timeout=request_timeout)
        response = await aclient.send(request, stream=True)
    except httpx.TimeoutException as exc:
        await anyio.to_thread.run_sync(lambda: audit(target.host, reason="timeout"))
        raise EgressError("timeout", "request timed out", host=target.host) from exc
    except (httpx.HTTPError, ssl.SSLError, OSError) as exc:
        await anyio.to_thread.run_sync(lambda: audit(target.host, reason="connection_error"))
        raise EgressError("connection_error", "connection failed", host=target.host) from exc

    try:
        status = response.status_code
        if 300 <= status < 400:
            await response.aclose()
            await anyio.to_thread.run_sync(lambda: audit(target.host, status=status, reason="redirect_not_allowed"))
            raise EgressError("redirect_not_allowed", "redirects are not followed when streaming", host=target.host)
        await anyio.to_thread.run_sync(lambda: audit(target.host, status=status))
        if not 200 <= status < 300:
            raw = b""
            async for chunk in response.aiter_raw():
                raw += chunk
                if len(raw) > 64_000:
                    break
            await response.aclose()
            raise LocalStreamError(status, raw[:64_000].decode("utf-8", errors="replace"))
    except BaseException:
        # The audit row failed or the task was cancelled after the send (Z1 of cycle 5), or the answer is
        # refused: the response never reaches a caller, so its connection is closed here (idempotent).
        with anyio.CancelScope(shield=True):
            await response.aclose()
        raise
    return LocalStream(
        aclient,
        response,
        max_bytes=max_bytes,
        deadline=deadline,
        host=target.host,
        owns_client=False,
        release=_STREAM_POOL.release,
    )
