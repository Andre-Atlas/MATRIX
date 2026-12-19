"""M1 review (AND-67): a failed cascade attempt that a later provider recovered is counted for the
provider that failed, without inflating the request totals or the legacy counters.

The router writes one `ATTEMPT_ERROR` row per failed attempt (SQL) / per in-memory attempt entry; only
`GET /gateway/stats` per-provider error metrics read them.
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient
from rbac_helpers import add_membership, make_user, session_token

from matrix_server.app import create_app
from matrix_server.auth import Role, create_project
from matrix_server.config import Settings
from matrix_server.gateway import stats as gw_stats
from matrix_server.gateway.router import GatewayRouter, MockProvider

N = 3


@pytest.fixture(autouse=True)
def _no_stats_cache(monkeypatch):
    monkeypatch.setenv("MATRIX_GATEWAY_STATS_TTL_S", "0")


@pytest.fixture
def env(tmp_path):
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path}/cascade.db", span_store="memory"))
    factory = app.state.session_factory
    with factory() as db:
        project, _ = create_project(db, "Cascade", with_key=False)
        db.commit()
        pid = project.id
    uid = make_user(factory)
    add_membership(factory, uid, pid, Role.MEMBER)
    headers = {"Authorization": f"Bearer {session_token(factory, uid)}", "X-Matrix-Project": pid}
    gw: GatewayRouter = app.state.gateway_router
    gw.bind_session_factory(factory)
    gw.rate_limiter.set_project_limits(pid, rpm=10_000, tpm=10**9)
    gw.register_provider(MockProvider(name="primary", should_fail=True, simulated_latency_ms=0))
    gw.register_provider(MockProvider(name="backup", simulated_latency_ms=0))
    gw.routing_order = ["primary", "backup"]
    return app, gw, pid, headers


def _prov(body, name):
    return next(p for p in body["providers"] if p["name"] == name)


def test_failing_primary_with_working_fallback_counts_the_primary_errors(env):
    app, gw, pid, headers = env
    client = TestClient(app)
    for i in range(N):
        body = {"model": "gpt-4o", "messages": [{"role": "user", "content": f"cascade {i}"}]}
        r = client.post("/api/v1/gateway/chat/completions", headers=headers, json=body)
        assert r.status_code == 200, r.text

    stats = client.get("/api/v1/gateway/stats", headers=headers).json()
    primary = _prov(stats, "primary")
    backup = _prov(stats, "backup")
    assert primary["errors"] == N and primary["successes"] == 0
    assert primary["availability"] == 0.0 and primary["availability"] < 1
    assert primary["error_rate"] == 1.0
    assert primary["latency_samples"] == 0  # attempts never feed latency percentiles
    assert backup["successes"] == N and backup["errors"] == 0 and backup["availability"] == 1.0

    # request totals and legacy counters see N requests, not N + attempts
    assert stats["total_requests"] == N
    assert stats["cache"]["requests"] == N
    assert stats["fallback_events_24h"] == N
    assert stats["unattributed_errors"] == 0
    assert stats["provider_errors_scope"] == "all_attempts"
    legacy = gw.get_stats(project_id=pid)
    assert legacy["total_requests"] == N and legacy["fallback_events_24h"] == N
    assert legacy["total_cost_usd"] == stats["total_cost_usd"]

    # the attempt rows do not leak into the request log or the provider request counts
    logs = client.get("/api/v1/gateway/logs", headers=headers).json()
    items = logs if isinstance(logs, list) else logs.get("logs", logs.get("items", []))
    assert len(items) == N and all(item["status"] == "FALLBACK" for item in items)
    counts = {p["name"]: p["total_requests"] for p in gw.get_providers_status(project_id=pid)}
    assert counts["primary"] == 0 and counts["backup"] == N


def test_explicit_failing_provider_is_counted_once(env):
    app, _gw, _pid, headers = env
    client = TestClient(app)
    body = {"model": "gpt-4o", "provider": "primary", "messages": [{"role": "user", "content": "explicit"}]}
    assert client.post("/api/v1/gateway/chat/completions", headers=headers, json=body).status_code == 503
    stats = client.get("/api/v1/gateway/stats", headers=headers).json()
    primary = _prov(stats, "primary")
    assert primary["errors"] == 1 and primary["requests"] == 1
    assert stats["total_requests"] == 1


def test_all_providers_failing_counts_each_attempt_and_one_unattributed_request(env):
    app, gw, _pid, headers = env
    gw.providers["backup"].should_fail = True
    client = TestClient(app)
    body = {"model": "gpt-4o", "messages": [{"role": "user", "content": "all fail"}]}
    assert client.post("/api/v1/gateway/chat/completions", headers=headers, json=body).status_code == 503
    stats = client.get("/api/v1/gateway/stats", headers=headers).json()
    assert _prov(stats, "primary")["errors"] == 1
    assert _prov(stats, "backup")["errors"] == 1
    assert stats["total_requests"] == 1 and stats["unattributed_errors"] == 1


def test_memory_only_gateway_counts_attempts_without_touching_the_request_log():
    gw = GatewayRouter(session_factory=None)
    gw.register_provider(MockProvider(name="primary", should_fail=True, simulated_latency_ms=0))
    gw.register_provider(MockProvider(name="backup", simulated_latency_ms=0))
    gw.routing_order = ["primary", "backup"]
    gw.rate_limiter.set_project_limits("p", rpm=10_000, tpm=10**9)
    for i in range(N):
        asyncio.run(gw.route_chat_completion("p", "gpt-4o", [{"role": "user", "content": f"m{i}"}]))
    out = gw_stats.get_gateway_stats(gw, "p")
    assert _prov(out, "primary")["errors"] == N and _prov(out, "primary")["availability"] == 0.0
    assert _prov(out, "backup")["availability"] == 1.0
    assert out["total_requests"] == N
    assert gw.get_stats(project_id="p")["total_requests"] == N
    assert len(gw.get_logs(project_id="p")) == N
    assert all(log["status"] == "FALLBACK" for log in gw.get_logs(project_id="p"))
