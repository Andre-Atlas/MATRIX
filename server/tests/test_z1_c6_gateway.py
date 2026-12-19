"""Z1 do ciclo 6 (AND-92): housekeeping off the event loop and never failing a request (G1-M1, G1-L1),
and a key's budget bounded under concurrent calls without `max_tokens` (G1-M2)."""

from __future__ import annotations

import asyncio
import threading
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from matrix_server.app import create_app
from matrix_server.auth import create_project
from matrix_server.config import Settings
from matrix_server.gateway import virtual_keys
from matrix_server.gateway.models import GatewayRequest, GatewayVirtualKey
from matrix_server.gateway.router import GatewayRouter, MockProvider

MSG = [{"role": "user", "content": "hello"}]


def _setup(tmp_path, **provider_kwargs):
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path}/z1.db", span_store="memory"))
    factory = app.state.session_factory
    gw: GatewayRouter = app.state.gateway_router
    gw.bind_session_factory(factory)
    gw.register_provider(MockProvider(name="mock", simulated_latency_ms=0, **provider_kwargs))
    with factory() as db:
        project, _ = create_project(db, f"Z1 {uuid.uuid4().hex[:6]}", with_key=False)
        db.commit()
        pid = project.id
    gw.rate_limiter.set_project_limits(pid, rpm=10_000, tpm=10**9)
    return factory, gw, pid


def _log_rows(factory, pid):
    with factory() as db:
        return list(db.scalars(select(GatewayRequest).where(GatewayRequest.project_id == pid)))


@pytest.mark.asyncio
async def test_request_log_cleanup_runs_off_the_event_loop(tmp_path, monkeypatch):
    _factory, gw, pid = _setup(tmp_path)
    gw.cleanup_interval_requests = 1
    loop_thread = threading.get_ident()
    seen: list[int] = []
    original = gw.cleanup_expired_requests

    def spy():
        seen.append(threading.get_ident())
        return original()

    monkeypatch.setattr(gw, "cleanup_expired_requests", spy)
    await gw.route_chat_completion(pid, "gpt-4o-mini", MSG, provider="mock")
    assert seen and loop_thread not in seen


@pytest.mark.asyncio
async def test_a_failing_log_cleanup_neither_duplicates_the_log_nor_fails_a_cache_hit(tmp_path, monkeypatch):
    factory, gw, pid = _setup(tmp_path)
    gw.cleanup_interval_requests = 1

    def boom():
        raise RuntimeError("db hiccup")

    monkeypatch.setattr(gw, "cleanup_expired_requests", boom)
    await gw.route_chat_completion(pid, "gpt-4o-mini", MSG, provider="mock")
    assert len(_log_rows(factory, pid)) == 1
    _, cache, _ = await gw.route_chat_completion(pid, "gpt-4o-mini", MSG, provider="mock")
    assert cache == "HIT"
    assert len(_log_rows(factory, pid)) == 2


@pytest.mark.asyncio
async def test_a_failing_window_cleanup_does_not_leak_the_budget_reservation(tmp_path, monkeypatch):
    factory, gw, pid = _setup(tmp_path)
    with factory() as db:
        row, _ = virtual_keys.issue_virtual_key(db, pid, name="k", budget_tokens=100_000)
        db.commit()
        vkey = virtual_keys._context(row)
        key_id = row.id
    gw.rate_limiter.cleanup_interval = 1

    def boom(*_a, **_k):
        raise RuntimeError("db hiccup")

    monkeypatch.setattr(gw.rate_limiter, "cleanup_expired_windows", boom)
    resp, _, _ = await gw.route_chat_completion(pid, "gpt-4o-mini", MSG, provider="mock", virtual_key=vkey)
    with factory() as db:
        spent = db.get(GatewayVirtualKey, key_id).spent_tokens
    assert spent == resp["usage"]["total_tokens"]


@pytest.mark.asyncio
async def test_concurrent_calls_without_max_tokens_overshoot_a_key_budget_by_one_call_at_most(tmp_path):
    factory, gw, pid = _setup(tmp_path)
    gw.register_provider(MockProvider(name="mock", simulated_latency_ms=50, mock_content="word " * 3000))
    budget = 5_000
    with factory() as db:
        row, _ = virtual_keys.issue_virtual_key(db, pid, name="k", budget_tokens=budget)
        db.commit()
        vkey = virtual_keys._context(row)
        key_id = row.id
    outs = await asyncio.gather(
        *[
            gw.route_chat_completion(
                pid, "gpt-4o-mini", [{"role": "user", "content": f"q{i}"}], provider="mock", virtual_key=vkey
            )
            for i in range(10)
        ],
        return_exceptions=True,
    )
    ok = [o for o in outs if not isinstance(o, BaseException)]
    refused = [o for o in outs if isinstance(o, HTTPException)]
    assert ok and len(ok) + len(refused) == 10
    with factory() as db:
        spent = db.get(GatewayVirtualKey, key_id).spent_tokens
    assert spent <= budget + gw.max_tokens_cap + 100


@pytest.mark.asyncio
async def test_a_budgeted_key_asks_the_provider_for_at_most_the_cap(tmp_path, monkeypatch):
    factory, gw, pid = _setup(tmp_path)
    with factory() as db:
        row, _ = virtual_keys.issue_virtual_key(db, pid, name="k", budget_usd=10.0)
        free, _ = virtual_keys.issue_virtual_key(db, pid, name="free")
        db.commit()
        vkey, free_key = virtual_keys._context(row), virtual_keys._context(free)
    assert gw._budget_max_tokens(vkey, None) == gw.max_tokens_cap
    assert gw._budget_max_tokens(vkey, 50) == 50
    assert gw._budget_max_tokens(free_key, None) is None
    assert gw._budget_max_tokens(None, None) is None
