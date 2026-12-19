"""M1 (AND-67): real per-provider metrics in `GET /gateway/stats` and the R-7 window + cache."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from rbac_helpers import add_membership, make_user, session_token

from matrix_server.app import create_app
from matrix_server.auth import Role, create_project
from matrix_server.config import Settings
from matrix_server.gateway import stats as gw_stats
from matrix_server.gateway.models import GatewayRequest


@pytest.fixture
def app(tmp_path):
    return create_app(Settings(database_url=f"sqlite:///{tmp_path}/stats.db", span_store="memory"))


@pytest.fixture
def ctx(app):
    factory = app.state.session_factory
    with factory() as db:
        p1, _ = create_project(db, "P1", with_key=False)
        p2, _ = create_project(db, "P2", with_key=False)
        db.commit()
        ids = (p1.id, p2.id)
    out = {}
    for label, pid in zip(("a", "b"), ids, strict=True):
        uid = make_user(factory)
        add_membership(factory, uid, pid, Role.VIEWER)
        out[label] = {"Authorization": f"Bearer {session_token(factory, uid)}", "X-Matrix-Project": pid}
        out[f"{label}_id"] = pid
    return out


def _add(app, project_id, provider, status, latency, *, cache_hit=False, simulated=False, age_h=0.0):
    with app.state.session_factory() as db:
        db.add(
            GatewayRequest(
                project_id=project_id,
                ts=datetime.now(UTC) - timedelta(hours=age_h),
                model="m",
                provider=provider,
                status=status,
                latency_ms=latency,
                cache_hit=cache_hit,
                simulated=simulated,
            )
        )
        db.commit()


def _get(app, headers, **params):
    return TestClient(app).get("/api/v1/gateway/stats", headers=headers, params=params)


def _prov(body, name):
    return next(p for p in body["providers"] if p["name"] == name)


def test_percentiles_error_rate_and_availability_per_provider(app, ctx):
    pid = ctx["a_id"]
    for v in (10, 20, 30, 40, 100):
        _add(app, pid, "openai", "DIRECT", v)
    _add(app, pid, "openai", "ERROR", 5)
    _add(app, pid, "anthropic", "FALLBACK", 50)
    _add(app, pid, "anthropic", "CANCELLED", 1)
    body = _get(app, ctx["a"]).json()
    o = _prov(body, "openai")
    assert (o["requests"], o["successes"], o["errors"]) == (6, 5, 1)
    assert o["error_rate"] == pytest.approx(1 / 6, abs=1e-4)
    assert o["availability"] == pytest.approx(5 / 6, abs=1e-4)
    # percentiles over successful calls only: [10,20,30,40,100]
    assert o["latency_p50_ms"] == 30.0
    assert o["latency_p99_ms"] == pytest.approx(40 + 0.96 * 60, abs=0.01)
    assert o["latency_samples"] == 5 and o["latency_sampled"] is False
    a = _prov(body, "anthropic")
    # CANCELLED is neither success nor error
    assert (a["successes"], a["errors"], a["error_rate"], a["availability"]) == (1, 0, 0.0, 1.0)


def test_provider_without_calls_reports_null_not_zero(app, ctx):
    body = _get(app, ctx["a"]).json()
    # registered providers with no calls still appear, with null metrics
    some = body["providers"][0]
    assert some["requests"] == 0
    for field in ("error_rate", "availability", "latency_p50_ms", "latency_p99_ms", "simulated"):
        assert some[field] is None
    assert body["cache"]["hit_rate"] is None
    assert body["cache"]["latency_p50_ms"] is None


def test_provider_with_only_errors_has_null_latency(app, ctx):
    _add(app, ctx["a_id"], "openai", "ERROR", 7)
    o = _prov(_get(app, ctx["a"]).json(), "openai")
    assert o["error_rate"] == 1.0 and o["availability"] == 0.0
    assert o["latency_p50_ms"] is None and o["latency_samples"] == 0


def test_simulated_flag_comes_from_the_logs(app, ctx):
    pid = ctx["a_id"]
    _add(app, pid, "mock", "DIRECT", 3, simulated=True)
    _add(app, pid, "mock", "DIRECT", 4, simulated=True)
    _add(app, pid, "openai", "DIRECT", 90)
    _add(app, pid, "ollama", "DIRECT", 80)
    _add(app, pid, "ollama", "DIRECT", 81, simulated=True)
    body = _get(app, ctx["a"]).json()
    assert _prov(body, "mock")["simulated"] is True
    assert _prov(body, "openai")["simulated"] is False
    mixed = _prov(body, "ollama")
    assert mixed["simulated"] is True and mixed["simulated_requests"] == 1
    assert body["simulated_requests"] == 3


def test_cache_block_uses_cache_rows(app, ctx):
    pid = ctx["a_id"]
    _add(app, pid, "openai", "DIRECT", 100)
    for v in (1, 2, 3):
        _add(app, pid, "cache", "CACHE_HIT", v, cache_hit=True)
    body = _get(app, ctx["a"]).json()
    assert body["cache"]["hits"] == 3 and body["cache"]["requests"] == 4
    assert body["cache"]["hit_rate"] == 0.75
    assert body["cache"]["latency_p50_ms"] == 2.0
    assert body["cache_hit_rate"] == 0.75  # legacy field unchanged
    assert all(p["name"] != "cache" for p in body["providers"])


def test_unattributed_errors_are_counted_apart(app, ctx):
    _add(app, ctx["a_id"], "none", "ERROR", 2)
    body = _get(app, ctx["a"]).json()
    assert body["unattributed_errors"] == 1
    assert all(p["name"] != "none" for p in body["providers"])


def test_window_bounds_the_rows(app, ctx):
    pid = ctx["a_id"]
    _add(app, pid, "openai", "DIRECT", 10, age_h=1)
    _add(app, pid, "openai", "DIRECT", 10, age_h=48)
    assert _get(app, ctx["a"]).json()["total_requests"] == 1  # default 24 h
    wide = _get(app, ctx["a"], window_hours=72).json()
    assert wide["total_requests"] == 2 and wide["window_hours"] == 72
    assert _get(app, ctx["a"], window_hours=0).status_code == 422
    assert _get(app, ctx["a"], window_hours=100000).status_code == 422


def test_projects_are_isolated(app, ctx):
    _add(app, ctx["a_id"], "openai", "DIRECT", 10)
    _add(app, ctx["b_id"], "anthropic", "DIRECT", 10)
    body = _get(app, ctx["b"]).json()
    assert body["total_requests"] == 1
    assert _prov(body, "openai")["requests"] == 0


def test_legacy_fields_are_kept(app, ctx):
    _add(app, ctx["a_id"], "openai", "DIRECT", 10)
    body = _get(app, ctx["a"]).json()
    legacy = [
        "total_requests", "cache_hits", "cache_hit_rate", "tokens_saved", "cost_saved_usd",
        "saved_cost_usd", "total_cost_usd", "avg_latency_ms", "latency_p50_ms", "latency_p99_ms",
        "active_providers", "healthy_providers", "fallback_events_24h",
    ]  # fmt: skip
    for k in legacy:
        assert k in body


def test_percentile_sample_is_bounded(app, ctx, monkeypatch):
    monkeypatch.setattr(gw_stats, "LATENCY_SAMPLE_CAP", 3)
    for v in (1, 2, 3, 4, 5):
        _add(app, ctx["a_id"], "openai", "DIRECT", v)
    o = _prov(_get(app, ctx["a"]).json(), "openai")
    assert o["latency_samples"] == 3 and o["latency_sampled"] is True and o["successes"] == 5


def test_result_is_cached_per_project_and_window_with_ttl(app, ctx, monkeypatch):
    monkeypatch.setenv("MATRIX_GATEWAY_STATS_TTL_S", "60")
    _add(app, ctx["a_id"], "openai", "DIRECT", 10)
    assert _get(app, ctx["a"]).json()["total_requests"] == 1
    _add(app, ctx["a_id"], "openai", "DIRECT", 10)
    assert _get(app, ctx["a"]).json()["total_requests"] == 1  # served from the cache
    assert _get(app, ctx["a"], window_hours=48).json()["total_requests"] == 2  # other window: other key
    assert _get(app, ctx["b"]).json()["total_requests"] == 0  # other project: other key
    monkeypatch.setenv("MATRIX_GATEWAY_STATS_TTL_S", "0")
    assert _get(app, ctx["a"]).json()["total_requests"] == 2


def test_cache_expires_after_ttl(app, ctx, monkeypatch):
    monkeypatch.setenv("MATRIX_GATEWAY_STATS_TTL_S", "5")
    now = [1000.0]
    monkeypatch.setattr(gw_stats, "_monotonic", lambda: now[0])
    _add(app, ctx["a_id"], "openai", "DIRECT", 10)
    assert _get(app, ctx["a"]).json()["total_requests"] == 1
    _add(app, ctx["a_id"], "openai", "DIRECT", 10)
    now[0] += 4
    assert _get(app, ctx["a"]).json()["total_requests"] == 1
    now[0] += 2
    assert _get(app, ctx["a"]).json()["total_requests"] == 2


def test_aggregation_runs_in_sql_not_row_by_row(app, ctx):
    """R-7: counts come from GROUP BY; only the capped latency samples are fetched."""
    from sqlalchemy import event

    for _ in range(30):
        _add(app, ctx["a_id"], "openai", "DIRECT", 10)
    seen: list[str] = []
    engine = app.state.session_factory.kw["bind"]
    event.listen(engine, "before_cursor_execute", lambda c, cur, stmt, *a: seen.append(stmt))
    _get(app, ctx["a"])
    selects = [s for s in seen if "gateway_requests" in s]
    assert selects and all("LIMIT" in s.upper() or "GROUP BY" in s.upper() or "count(" in s.lower() for s in selects)


def test_real_request_through_the_mock_provider_is_flagged_simulated(app, ctx):
    """End to end: the flag comes from what the router logged, not from a guess."""
    factory = app.state.session_factory
    with factory() as db:
        project, _ = create_project(db, "P3", with_key=False)
        db.commit()
        pid = project.id
    uid = make_user(factory)
    add_membership(factory, uid, pid, Role.MEMBER)
    headers = {"Authorization": f"Bearer {session_token(factory, uid)}", "X-Matrix-Project": pid}
    client = TestClient(app)
    body = {"model": "gpt-4o", "provider": "mock", "messages": [{"role": "user", "content": "hi stats"}]}
    assert client.post("/api/v1/gateway/chat/completions", headers=headers, json=body).status_code == 200
    assert client.post("/api/v1/gateway/chat/completions", headers=headers, json=body).status_code == 200
    stats = client.get("/api/v1/gateway/stats", headers=headers).json()
    mock = _prov(stats, "mock")
    assert mock["simulated"] is True and mock["successes"] == 1
    assert stats["cache"]["hits"] == 1 and stats["cache"]["latency_p50_ms"] is not None


def test_memory_only_gateway_uses_the_same_shape():
    from matrix_server.gateway.router import GatewayRouter, MockProvider

    gw = GatewayRouter(session_factory=None)
    gw.register_provider(MockProvider())
    for lat in (10.0, 20.0, 30.0):
        gw._record_log(
            project_id="p", route="/r", model="m", provider="mock", status="DIRECT", latency_ms=lat,
            prompt_tokens=1, completion_tokens=1, total_tokens=2, cost_usd=0.0, simulated=True,
        )  # fmt: skip
    out = gw_stats.get_gateway_stats(gw, "p")
    m = next(p for p in out["providers"] if p["name"] == "mock")
    assert m["latency_p50_ms"] == 20.0 and m["simulated"] is True and m["error_rate"] == 0.0
    assert gw_stats.get_gateway_stats(gw, "other")["total_requests"] == 0


# --- review fixes (M1-correctness-1..5, M1-spec-1, M1-security-1, M1-database-1) ---


def test_fallback_latency_is_not_counted_as_the_provider_latency(app, ctx):
    """M1-correctness-2: a FALLBACK row's latency_ms includes the failed primaries' time (router logs
    total_latency_ms), so only DIRECT calls feed the provider percentiles."""
    pid = ctx["a_id"]
    _add(app, pid, "anthropic", "DIRECT", 400)
    _add(app, pid, "anthropic", "FALLBACK", 30400)
    a = _prov(_get(app, ctx["a"]).json(), "anthropic")
    assert a["successes"] == 2 and a["availability"] == 1.0
    assert a["latency_p50_ms"] == 400.0 and a["latency_p99_ms"] == 400.0 and a["latency_samples"] == 1


def test_fallback_only_provider_has_null_latency(app, ctx):
    _add(app, ctx["a_id"], "anthropic", "FALLBACK", 30400)
    a = _prov(_get(app, ctx["a"]).json(), "anthropic")
    assert a["successes"] == 1 and a["latency_p50_ms"] is None and a["latency_samples"] == 0


def test_response_declares_the_error_scope(app, ctx):
    """M1-correctness-1: the router logs each failed cascade attempt (`ATTEMPT_ERROR`), so `errors`
    covers every attempt (see test_gateway_cascade_attempts.py)."""
    body = _get(app, ctx["a"]).json()
    assert body["provider_errors_scope"] == "all_attempts"


def test_attempt_error_rows_count_per_provider_only(app, ctx):
    pid = ctx["a_id"]
    _add(app, pid, "openai", "ATTEMPT_ERROR", 900, simulated=True)
    _add(app, pid, "anthropic", "FALLBACK", 1000)
    body = _get(app, ctx["a"]).json()
    o = _prov(body, "openai")
    assert (o["requests"], o["successes"], o["errors"], o["availability"]) == (1, 0, 1, 0.0)
    assert o["latency_samples"] == 0 and o["simulated"] is True
    assert body["total_requests"] == 1 and body["simulated_requests"] == 0
    assert body["avg_latency_ms"] == 1000.0 and body["latency_p50_ms"] == 1000.0


def test_window_hours_is_the_effective_window_after_retention():
    """M1-correctness-4."""
    from matrix_server.gateway.router import GatewayRouter, MockProvider

    gw = GatewayRouter(session_factory=None, retention_days=1)
    gw.register_provider(MockProvider())
    out = gw_stats.get_gateway_stats(gw, "p", 72)
    assert out["window_hours"] == 24
    start = datetime.fromisoformat(out["window_start"])
    end = datetime.fromisoformat(out["generated_at"])
    assert abs((end - start) - timedelta(hours=24)) < timedelta(seconds=1)


def test_cache_block_flags_simulated_hits(app, ctx):
    """M1-correctness-5."""
    pid = ctx["a_id"]
    body = _get(app, ctx["a"]).json()
    assert body["cache"]["simulated"] is None and body["cache"]["simulated_requests"] == 0
    _add(app, pid, "cache", "CACHE_HIT", 1, cache_hit=True, simulated=True)
    _add(app, pid, "cache", "CACHE_HIT", 2, cache_hit=True)
    body = _get(app, ctx["a"]).json()
    assert body["cache"]["simulated"] is True and body["cache"]["simulated_requests"] == 1


def test_cache_block_real_hits_are_not_simulated(app, ctx):
    _add(app, ctx["a_id"], "cache", "CACHE_HIT", 2, cache_hit=True)
    assert _get(app, ctx["a"]).json()["cache"]["simulated"] is False


def test_providers_endpoint_returns_the_window_metrics(app, ctx):
    """M1-correctness-3 / M1-spec-1: /gateway/providers carries the same per-provider metrics."""
    pid = ctx["a_id"]
    for v in (10, 20, 30):
        _add(app, pid, "openai", "DIRECT", v)
    _add(app, pid, "openai", "ERROR", 5)
    _add(app, pid, "openai", "DIRECT", 999, age_h=48)
    res = TestClient(app).get("/api/v1/gateway/providers", headers=ctx["a"])
    assert res.status_code == 200
    body = res.json()
    assert body["window_hours"] == 24 and body["window_start"] and body["generated_at"]
    by = {p["name"]: p for p in body["providers"]}
    m = by["openai"]["metrics"]
    assert (m["requests"], m["successes"], m["errors"]) == (4, 3, 1)
    assert m["error_rate"] == 0.25 and m["availability"] == 0.75
    assert m["latency_p50_ms"] == 20.0 and m["simulated"] is False
    idle = by["anthropic"]["metrics"]
    for field in ("error_rate", "availability", "latency_p50_ms", "latency_p99_ms", "simulated"):
        assert idle[field] is None
    wide = TestClient(app).get("/api/v1/gateway/providers", headers=ctx["a"], params={"window_hours": 72}).json()
    assert {p["name"]: p for p in wide["providers"]}["openai"]["metrics"]["successes"] == 4
    assert TestClient(app).get("/api/v1/gateway/providers", headers=ctx["a"], params={"window_hours": 0}).status_code == 422


def test_cache_key_uses_effective_window_and_one_project_cannot_evict_another(monkeypatch):
    """M1-security-1: windows past the retention cap share one key; a project's entries are capped so
    it cannot push other projects' entries out of the shared store."""
    from matrix_server.gateway.router import GatewayRouter

    monkeypatch.setenv("MATRIX_GATEWAY_STATS_TTL_S", "60")
    calls: list[tuple[str, int]] = []

    def fake(gateway, project_id, hours):
        calls.append((project_id, hours))
        return {"_providers": {}, "cache": {}}

    monkeypatch.setattr(gw_stats, "_aggregate", fake)
    gw = GatewayRouter(session_factory=None, retention_days=7)
    gw_stats.get_gateway_stats(gw, "B", 24)
    for hours in range(168, 721):
        gw_stats.get_gateway_stats(gw, "A", hours)
    assert sum(1 for p, _ in calls if p == "A") == 1  # 168..720 all cap to 168 h: one key
    for hours in range(1, 300):
        gw_stats.get_gateway_stats(gw, "A", hours)
    before = sum(1 for p, _ in calls if p == "B")
    gw_stats.get_gateway_stats(gw, "B", 24)
    assert sum(1 for p, _ in calls if p == "B") == before == 1  # still cached
    assert sum(1 for k in gw._stats_cache if k[0] == "A") <= gw_stats._CACHE_MAX_PER_PROJECT


def test_no_cache_latency_query_without_cache_rows(app, ctx):
    """M1-database-1 (partial): empty series are not queried."""
    from sqlalchemy import event

    _add(app, ctx["a_id"], "openai", "DIRECT", 10)
    seen: list[str] = []
    engine = app.state.session_factory.kw["bind"]
    event.listen(engine, "before_cursor_execute", lambda c, cur, stmt, *a: seen.append(stmt))
    _get(app, ctx["a"])
    latency_selects = [s for s in seen if "gateway_requests" in s and "LIMIT" in s.upper()]
    assert len(latency_selects) == 2  # __all__ + openai; no __cache__ query
