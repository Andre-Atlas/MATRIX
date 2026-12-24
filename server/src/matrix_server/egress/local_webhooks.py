"""Operator-trusted local receivers of rule webhooks (ADR-022, exception to ADR-012 like ADR-016).

The egress policy refuses loopback and private addresses, and a rule's `webhook` action goes only there: a
receiver on this machine or its private network, never a public host. The operator lists the receivers in
`MATRIX_RULE_WEBHOOK_ENDPOINTS` (scheme, host and port); `local_webhook_client(...)` reaches them, and only them:

- a URL whose scheme, host and port are not in the list is refused, whatever the project's `egress_hosts`;
- every resolved address must be private or loopback: a listed name that resolves to a public address is refused;
- link-local, metadata, multicast and unspecified addresses stay refused even if listed;
- a server listed as a model server (`MATRIX_LOCAL_MODEL_ENDPOINTS`) is never a webhook receiver (ADR-016);
- only POST, no redirect is followed, and the URL carries no credentials, query or fragment;
- the list comes only from the operator's environment, never from request data.

Without the list any project admin could make the server POST to every internal service it can reach (SSRF).
"""

from __future__ import annotations

from collections.abc import Callable

from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.orm import Session

from matrix_server.egress.client import EgressClient
from matrix_server.egress.local_models import (
    LocalEndpoint,
    LocalModelSettings,
    _is_loopback,
    _split,
    parse_local_endpoints,
    pin_local_target,
)
from matrix_server.egress.policy import EgressError, EgressTarget

LOCAL_WEBHOOK_PURPOSE = "rule_webhook"
_WHAT = "a local webhook receiver"


class LocalWebhookSettings(BaseSettings):
    """Operator configuration of the receivers. Never derived from request data."""

    model_config = SettingsConfigDict(env_prefix="MATRIX_")

    # Comma-separated base URLs (scheme, host, port). The default is one conventional port of this machine; the
    # compose stack uses http://host.docker.internal:9099. Empty = no rule webhook.
    rule_webhook_endpoints: str = "http://127.0.0.1:9099,http://localhost:9099"

    def endpoints(self) -> tuple[LocalEndpoint, ...]:
        """The listed receivers, without any that is also a model server (ADR-016 keeps those unreachable)."""
        models = parse_local_endpoints(LocalModelSettings().local_model_endpoints)
        listed = parse_local_endpoints(self.rule_webhook_endpoints, "MATRIX_RULE_WEBHOOK_ENDPOINTS")
        return tuple(ep for ep in listed if not any(_same_server(ep, m) for m in models))


def _same_server(a: LocalEndpoint, b: LocalEndpoint) -> bool:
    """Same port on the same host; every name of this machine's loopback counts as one host."""
    return a.port == b.port and (a.host == b.host or (_is_loopback_host(a.host) and _is_loopback_host(b.host)))


def _is_loopback_host(host: str) -> bool:
    return host == "localhost" or _is_loopback(host)


def validate_local_webhook_url(url: str, endpoints: tuple[LocalEndpoint, ...]) -> None:
    """The checks that need no DNS (used when a rule is created). Raises `EgressError`."""
    scheme, host, port, parts = _split(url)
    # A query or fragment is where tokens end up, and rules are readable by every project member.
    if parts.query or parts.fragment or "?" in url or "#" in url:
        raise EgressError("query_not_allowed", "the URL must not have a query or a fragment", host=host)
    if LocalEndpoint(scheme, host, port) not in endpoints:
        raise EgressError("local_endpoint_not_allowed", f"host {host} is not {_WHAT}", host=host)


def check_local_webhook_url(url: str, *, endpoints: tuple[LocalEndpoint, ...]) -> EgressTarget:
    """Validate `url` against the operator's receivers and pin it to one resolved local IP."""
    validate_local_webhook_url(url, endpoints)
    target, _ = pin_local_target(url, endpoints=endpoints, what=_WHAT)
    return target


class LocalWebhookClient(EgressClient):
    """`EgressClient` (pinned IP, limits, audit row per request) whose only policy is the receivers' list."""

    allowed_methods = frozenset({"POST"})

    def __init__(self, *, endpoints: tuple[LocalEndpoint, ...], **kw) -> None:
        super().__init__(purpose=LOCAL_WEBHOOK_PURPOSE, max_redirects=0, **kw)
        self.endpoints = endpoints  # frozen when the client is built

    def _check(self, url: str) -> EgressTarget:
        return check_local_webhook_url(url, endpoints=self.endpoints)


def local_webhook_client(
    *,
    project_id: str,
    session_factory: Callable[[], Session],
    timeout: float = 10.0,
    max_response_bytes: int = 64_000,
    settings: LocalWebhookSettings | None = None,
) -> LocalWebhookClient:
    return LocalWebhookClient(
        endpoints=(settings or LocalWebhookSettings()).endpoints(),
        project_id=project_id,
        session_factory=session_factory,
        timeout=timeout,
        max_response_bytes=max_response_bytes,
    )
