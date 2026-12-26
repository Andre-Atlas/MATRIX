"""The gateway's path without limits of its own: three single statements, none of them holding the project's window.

The baseline on the Mac (docs/atlas/2026-12-25-otimizacao) put most of a call's time with 16 clients in the queue for
`gateway_rate_windows`, a row every request of a project updates twice, each time inside a transaction. These tests
hold what the change must not lose: the limits stay exact, a refusal is not counted, and a call is logged once."""

from __future__ import annotations

import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select, text
from test_r1_c7_gateway import MSG, Env, env  # noqa: F401 - `env` is the fixture (SQLite and PostgreSQL)

from matrix_server.api import gateway as gateway_api
from matrix_server.auth import create_project
from matrix_server.gateway.models import GatewayRateWindow, GatewayRequest


def _window(e: Env) -> tuple[int, int] | None:
    with e.factory() as db:
        row = db.execute(
            select(func.sum(GatewayRateWindow.request_count), func.sum(GatewayRateWindow.token_count)).where(
                GatewayRateWindow.project_id == e.pid
            )
        ).one()
    return None if row[0] is None else (int(row[0]), int(row[1]))


def _logged(e: Env) -> list[str]:
    with e.factory() as db:
        return list(db.scalars(select(GatewayRequest.status).where(GatewayRequest.project_id == e.pid)))


@pytest.mark.asyncio
@pytest.mark.parametrize("with_key", [False, True])
async def test_a_call_without_limits_of_its_own_never_opens_a_transaction_around_the_window(env, with_key):  # noqa: F811
    vk = env.context(env.key()[0]) if with_key else None
    env.reset()
    resp, cache, _provider = await env.gw.route_chat_completion(
        env.pid, "gpt-4o-mini", MSG, provider="mock", virtual_key=vk
    )
    assert cache == "MISS"
    windows = [entry for entry in env.log if "gateway_rate_windows" in entry[1]]
    assert len(windows) == 2 and all(isolation == "AUTOCOMMIT" for *_rest, isolation in windows)
    # a key without limits still settles its spend with the log row, in one transaction; without a key, nothing does
    assert env.real_transactions == (1 if with_key else 0)
    assert _window(env) == (1, resp["usage"]["total_tokens"])  # the estimate was replaced by the real usage
    assert _logged(env) == ["DIRECT"]


@pytest.mark.asyncio
async def test_a_refusal_says_why_and_is_not_counted(env):  # noqa: F811
    now = time.time()
    env.gw.rate_limiter.clock = lambda: now  # one window for the whole test
    env.gw.rate_limiter.set_project_limits(env.pid, rpm=1, tpm=10**9)
    await env.gw.route_chat_completion(env.pid, "gpt-4o-mini", MSG, provider="mock")
    before = _window(env)
    with pytest.raises(HTTPException) as err:
        await env.gw.route_chat_completion(env.pid, "gpt-4o-mini", [{"role": "user", "content": "x"}], provider="mock")
    assert err.value.status_code == 429 and "RPM limit of 1 exceeded" in str(err.value.detail)
    env.gw.rate_limiter.set_project_limits(env.pid, rpm=100, tpm=before[1] + 1)
    with pytest.raises(HTTPException) as err:
        await env.gw.route_chat_completion(env.pid, "gpt-4o-mini", [{"role": "user", "content": "y"}], provider="mock")
    assert err.value.status_code == 429 and "TPM limit of" in str(err.value.detail)
    assert _window(env) == before


def test_an_empty_window_refuses_a_request_larger_than_the_limit(env):  # noqa: F811
    limiter = env.gw.rate_limiter
    limiter.set_project_limits(env.pid, rpm=10, tpm=100)
    start = limiter.window_start_now()
    assert "TPM limit of 100" in limiter.admit_alone(env.pid, 101, start)
    limiter.set_project_limits(env.pid, rpm=0, tpm=100)
    assert "RPM limit of 0" in limiter.admit_alone(env.pid, 1, start)
    assert _window(env) is None  # the row was never created
    limiter.set_project_limits(env.pid, rpm=10, tpm=100)
    assert limiter.admit_alone(env.pid, 100, start) is None  # exactly full is still admitted


def test_simultaneous_requests_never_pass_the_limit(env):  # noqa: F811
    limiter = env.gw.rate_limiter
    limiter.set_project_limits(env.pid, rpm=25, tpm=10**9)
    start = limiter.window_start_now()
    with ThreadPoolExecutor(16) as pool:
        reasons = list(pool.map(lambda _i: limiter.admit_alone(env.pid, 10, start), range(80)))
    assert reasons.count(None) == 25
    assert _window(env) == (25, 250)


@pytest.mark.asyncio
async def test_a_window_that_cannot_be_settled_does_not_log_the_call_twice(env, monkeypatch):  # noqa: F811
    def broken(*_args, **_kwargs):
        raise RuntimeError("database went away")

    monkeypatch.setattr(env.gw.rate_limiter, "reconcile_alone", broken)
    resp, _cache, _provider = await env.gw.route_chat_completion(env.pid, "gpt-4o-mini", MSG, provider="mock")
    assert resp["choices"]
    assert _logged(env) == ["DIRECT"]


def test_only_the_window_skips_the_disk_and_connections_go_back_as_they_were(env):  # noqa: F811
    limiter = env.gw.rate_limiter
    assert limiter.admit_alone(env.pid, 1, limiter.window_start_now()) is None
    limiter.reconcile_alone(env.pid, limiter.window_start_now(), 1, 5)
    name = f"rolled back {uuid.uuid4().hex[:8]}"
    with env.factory() as db:
        if env.engine.dialect.name == "postgresql":
            assert db.execute(text("SHOW synchronous_commit")).scalar() == "on"
        create_project(db, name, with_key=False)
        db.rollback()  # an ordinary transaction again, on the same pooled connection
    with env.factory() as db:
        assert db.execute(text("SELECT count(*) FROM projects WHERE name = :n"), {"n": name}).scalar() == 0


def test_the_gateway_owns_its_prefix_so_its_place_among_the_routers_is_free():
    """`create_app` lists it early to be found early; that is safe only while its paths are nobody else's."""
    assert all(route.path.startswith("/api/v1/gateway") for route in gateway_api.router.routes)
