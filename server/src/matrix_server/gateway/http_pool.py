"""Shared `httpx.AsyncClient` pool for the remote gateway providers (L2, audit MEDIUM 1).

`OpenAIProvider` and `AnthropicProvider` used to open a new `httpx.AsyncClient` per request, which
lost connection reuse and let httpx read the proxy variables itself (`trust_env=True`). Here one
client per event loop is kept for the whole process and built from `net.async_client_kwargs()`:
`trust_env=False`, the operator's proxy read explicitly (sanitised `NO_PROXY`) and certificates from
`SSL_CERT_FILE`/`SSL_CERT_DIR`. A client holds connections bound to the loop that opened them, so
each running loop gets its own (tests start a new loop per test; production has one). The client is
shared by every project, so it keeps no cookies (`net.no_cookie_jar`, Z1 of cycle 5): a `Set-Cookie`
answered to one project's call is never sent with another's.

Local model servers (ADR-016) never go through this pool: they are reached only through
`egress.local_model_client` (non-streaming) or `gateway.local_stream` (streaming, same policy).
"""

from __future__ import annotations

import asyncio
import threading
import weakref
from typing import Any

import httpx

from matrix_server import net

DEFAULT_LIMITS = httpx.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=30.0)


class AsyncClientPool:
    """One `httpx.AsyncClient` per running event loop, created on first use."""

    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        limits: httpx.Limits = DEFAULT_LIMITS,
        timeout: float = 30.0,
    ) -> None:
        self._transport = transport
        self._limits = limits
        self._timeout = timeout
        self._clients: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient] = (
            weakref.WeakKeyDictionary()
        )
        self._lock = threading.Lock()
        self.created = 0  # number of clients built (tests assert reuse)

    def _build(self) -> httpx.AsyncClient:
        kwargs: dict[str, Any] = net.async_client_kwargs(self._transport)
        kwargs.setdefault("limits", self._limits)
        return httpx.AsyncClient(timeout=self._timeout, follow_redirects=False, **kwargs)

    def get(self) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        with self._lock:
            client = self._clients.get(loop)
            if client is None or client.is_closed:
                client = self._build()
                self._clients[loop] = client
                self.created += 1
            return client

    async def aclose(self) -> None:
        """Close the client of the current loop (others are dropped with their loop)."""
        loop = asyncio.get_running_loop()
        with self._lock:
            client = self._clients.pop(loop, None)
        if client is not None:
            await client.aclose()


_shared: AsyncClientPool | None = None
_shared_lock = threading.Lock()


def shared_pool() -> AsyncClientPool:
    """The process-wide pool used by providers without a custom transport."""
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = AsyncClientPool()
        return _shared
