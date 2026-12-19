"""Outbound HTTP client settings that honour the proxy environment without mutating it.

httpx (0.28) turns each `NO_PROXY` entry into a URL pattern and fails on a bracketed IPv6 entry
such as `[::1]` (`InvalidURL: Invalid port`). `main` worked around it by rewriting `NO_PROXY` in
`os.environ` on every call, which changes the environment of the whole process (other libraries,
subprocesses, other threads) as a side effect. Here the proxy configuration is read from the
environment, sanitised locally and handed to the client as explicit `mounts`, with
`trust_env=False` so httpx never parses the raw variables itself.
"""

from __future__ import annotations

import http.cookiejar
import ipaddress
import os
import ssl
import threading
from collections.abc import Mapping
from typing import Any

import httpx


def _get(environ: Mapping[str, str], name: str) -> str:
    # urllib.request.getproxies() semantics: the lowercase variable wins over the uppercase one.
    return (environ.get(name.lower()) or environ.get(name.upper()) or "").strip()


def _no_proxy_pattern(entry: str) -> str | None:
    host = entry.strip()
    if not host:
        return None
    if host.startswith("[") and "]" in host:  # "[::1]" or "[::1]:8080" -> "::1"
        host = host[1 : host.index("]")]
    try:
        net = ipaddress.ip_network(host, strict=False)
    except ValueError:
        net = None
    if net is not None:
        if net.version == 6:
            return f"all://[{host}]"
        return f"all://{host}"
    if host == "localhost":
        return "all://localhost"
    if any(c in host for c in "/[]@ "):
        return None  # not a hostname httpx can match; ignore it rather than fail the request
    return f"all://*{host}"


def proxy_mounts(
    environ: Mapping[str, str] | None = None, *, verify: Any = True, transport_cls: type = httpx.HTTPTransport
) -> dict[str, Any] | None:
    """httpx `mounts` equivalent to the environment's proxy settings. None means "no proxy at all"
    (NO_PROXY=*). Hosts in NO_PROXY map to None, i.e. the client's own direct transport.
    `transport_cls` is `httpx.AsyncHTTPTransport` for an `httpx.AsyncClient`."""
    environ = os.environ if environ is None else environ
    no_proxy = _get(environ, "no_proxy")
    if no_proxy == "*":
        return None
    mounts: dict[str, httpx.BaseTransport | None] = {}
    all_proxy = _get(environ, "all_proxy")
    for scheme in ("http", "https"):
        proxy = _get(environ, f"{scheme}_proxy") or all_proxy
        if proxy:
            if "://" not in proxy:
                proxy = f"http://{proxy}"
            mounts[f"{scheme}://"] = transport_cls(proxy=proxy, verify=verify)
    if not mounts:
        return None
    for entry in no_proxy.split(","):
        pattern = _no_proxy_pattern(entry)
        if pattern is None:
            continue
        try:
            httpx.URL(pattern)  # what httpx's URLPattern parses; skip what it would reject
        except (httpx.InvalidURL, ValueError):
            continue
        mounts[pattern] = None
    return mounts


_ssl_contexts: dict[tuple[str, str], ssl.SSLContext] = {}
_ssl_lock = threading.Lock()


def env_ssl_context() -> ssl.SSLContext:
    """Verifying TLS context honouring `SSL_CERT_FILE`/`SSL_CERT_DIR`, built once per pair of values.

    Loading the CA bundle costs a few ms of CPU; it used to run for every client built (audit R-10,
    C3-H4). The context is never mutated after it is built, so threads and clients share it; a change
    of either variable gets a new one."""
    key = (os.environ.get("SSL_CERT_FILE", ""), os.environ.get("SSL_CERT_DIR", ""))
    with _ssl_lock:
        ctx = _ssl_contexts.get(key)
        if ctx is None:
            ctx = _ssl_contexts[key] = httpx.create_ssl_context(trust_env=True)
        return ctx


def no_cookie_jar() -> http.cookiejar.CookieJar:
    """A cookie jar that never stores a cookie (Z1 of cycle 5, AND-83).

    The server's outbound clients are shared by every project (pooled per endpoint or per loop). With
    httpx's default jar a `Set-Cookie` answered to project A's call would be sent on project B's next
    call to the same host. No domain is allowed, so `extract_cookies` keeps nothing; cookies passed
    explicitly on one request still go with that request only."""
    return http.cookiejar.CookieJar(policy=http.cookiejar.DefaultCookiePolicy(allowed_domains=[]))


def client_kwargs(transport: httpx.BaseTransport | None = None) -> dict[str, Any]:
    """Keyword arguments for `httpx.Client` (or a custom `transport`, e.g. in tests, as is). The client
    keeps no cookies between requests (`no_cookie_jar`)."""
    if transport is not None:
        return {"transport": transport, "trust_env": False, "cookies": no_cookie_jar()}
    # trust_env=False also stops httpx reading SSL_CERT_FILE/SSL_CERT_DIR: build that context here.
    verify: ssl.SSLContext = env_ssl_context()
    return {"trust_env": False, "verify": verify, "mounts": proxy_mounts(verify=verify), "cookies": no_cookie_jar()}


def async_client_kwargs(transport: httpx.AsyncBaseTransport | None = None) -> dict[str, Any]:
    """`client_kwargs` for `httpx.AsyncClient`: the environment's proxy read explicitly (sanitised
    NO_PROXY, never httpx's own `trust_env` parsing), or a custom `transport` (tests) as is. No cookies
    are kept between requests (`no_cookie_jar`)."""
    if transport is not None:
        return {"transport": transport, "trust_env": False, "cookies": no_cookie_jar()}
    verify: ssl.SSLContext = env_ssl_context()
    return {
        "trust_env": False,
        "verify": verify,
        "mounts": proxy_mounts(verify=verify, transport_cls=httpx.AsyncHTTPTransport),
        "cookies": no_cookie_jar(),
    }
