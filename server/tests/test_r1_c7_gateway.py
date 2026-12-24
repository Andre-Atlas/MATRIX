"""R1 of ciclo 7 (AND-97): the gateway items left by the final audit of ciclo 6 (Z1, AND-92).

- G1-L2: the virtual key lookup no longer opens a transaction of its own (one `SELECT` in autocommit), and
  the "every provider failed" path gives the reservation back and writes its `ERROR` row in one transaction.
- G1-L3: the project's rate window, the row every request of the project updates, is the last statement of
  the admission and of the settlement, so it stays locked only for that statement and the commit. The
  refusal order (key window, project window, budget) is the same as before.

Each test failed on the code before R1.
"""

from __future__ import annotations

import os
import threading
import time
import uuid

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import event, select, text

from matrix_server.app import create_app
from matrix_server.auth import create_project
from matrix_server.config import Settings
from matrix_server.gateway import virtual_keys
from matrix_server.gateway.models import GatewayRequest, GatewayVirtualKey
from matrix_server.gateway.router import GatewayRouter, MockProvider
from matrix_server.storage.db import Base, make_engine

PG_URL = os.environ.get("MATRIX_TEST_DATABASE_URL")
CHAT = "/api/v1/gateway/chat/completions"
MSG = [{"role": "user", "content": "hello"}]


def _from_trace_writer() -> bool:
    """The gateway's trace writer (X1 of ciclo 10) writes spans and runs the ingestion hooks from its own thread,
    up to `flush_interval` after a call ends. Its transactions are not the call's: counting them made the round-trip
    counts fail whenever a slow runner let the previous call's span land inside the measured window (R2 of ciclo 8)."""
    return threading.current_thread().name == "gateway-trace-writer"


class Env:
    def __init__(self, application) -> None:
        self.application = application
        self.engine = application.state.db_engine
        self.factory = application.state.session_factory
        self.gw: GatewayRouter = application.state.gateway_router
        self.gw.bind_session_factory(self.factory)
        self.gw.register_provider(MockProvider(name="mock", simulated_latency_ms=0))
        self.gw.register_provider(MockProvider(name="broken", simulated_latency_ms=0, should_fail=True))
        with self.factory() as db:
            project, _ = create_project(db, f"R1 {uuid.uuid4().hex[:8]}", with_key=False)
            db.commit()
            self.pid = project.id
        self.gw.rate_limiter.set_project_limits(self.pid, rpm=10_000, tpm=10**9)
        # (transaction number, statement, parameters, isolation level) of every statement sent
        self.log: list[tuple[int, str, str, str | None]] = []
        self.real_transactions = 0
        self._tx = 0

        @event.listens_for(self.engine, "begin")
        def _begin(conn) -> None:
            if _from_trace_writer():
                return
            self._tx += 1
            if conn.get_execution_options().get("isolation_level") != "AUTOCOMMIT":
                self.real_transactions += 1

        @event.listens_for(self.engine, "before_cursor_execute")
        def _stmt(conn, _cursor, statement, parameters, _context, _many) -> None:
            if _from_trace_writer():
                return
            self.log.append((self._tx, statement, str(parameters), conn.get_execution_options().get("isolation_level")))

    def key(self, **limits) -> tuple[str, str]:
        with self.factory() as db:
            row, secret = virtual_keys.issue_virtual_key(db, self.pid, name="r1", **limits)
            db.commit()
            return row.id, secret

    def context(self, key_id: str):
        with self.factory() as db:
            return virtual_keys._context(db.get(GatewayVirtualKey, key_id))

    def key_row(self, key_id: str) -> GatewayVirtualKey:
        with self.factory() as db:
            row = db.get(GatewayVirtualKey, key_id)
            db.expunge(row)
            return row

    def reset(self) -> None:
        self.log.clear()
        self.real_transactions = 0


@pytest.fixture(params=["sqlite", "postgres"])
def env(request, tmp_path):
    if request.param == "sqlite":
        url = f"sqlite:///{tmp_path}/r1.db"
    else:
        if not PG_URL:
            pytest.skip("MATRIX_TEST_DATABASE_URL not set")
        url = PG_URL
        eng = make_engine(url)
        Base.metadata.drop_all(eng)
        eng.dispose()
    # These tests count the request path's own transactions and statements. The gateway trace (X1, ciclo 10) is
    # written by a background thread that runs the ingestion hooks in sessions of its own, at a time the test does
    # not control, so it is off here; `test_x1_gateway_trace.py` covers it.
    application = create_app(Settings(database_url=url, span_store="memory", gateway_trace=False))
    yield Env(application)
    if request.param == "postgres":
        Base.metadata.drop_all(application.state.db_engine)
    application.state.db_engine.dispose()


def _chat(client: TestClient, secret: str, content: str, provider: str = "mock"):
    return client.post(
        CHAT,
        headers={"Authorization": f"Bearer {secret}"},
        json={"model": "gpt-4o-mini", "provider": provider, "messages": [{"role": "user", "content": content}]},
    )


# --- G1-L2 ---------------------------------------------------------------------------------------------------


def test_a_virtual_key_request_opens_two_transactions_and_authenticates_in_autocommit(env):
    key_id, secret = env.key(rpm_limit=1_000, tpm_limit=10**8, budget_usd=100.0)
    client = TestClient(env.application)
    assert _chat(client, secret, "warm-up").status_code == 200
    assert env.key_row(key_id).last_used_at is not None  # the once-a-minute update still lands
    env.reset()
    resp = _chat(client, secret, "a new prompt")
    assert resp.status_code == 200, resp.text
    # admission + settlement with its log row; the lookup of the key was a third before R1
    assert env.real_transactions == 2
    lookups = [entry for entry in env.log if "FROM gateway_virtual_keys" in entry[1] and "prefix" in entry[1]]
    assert lookups and all(isolation == "AUTOCOMMIT" for *_rest, isolation in lookups)


def test_a_revoked_or_unknown_key_is_still_refused_at_once(env):
    key_id, secret = env.key()
    client = TestClient(env.application)
    assert _chat(client, secret, "before").status_code == 200
    with env.factory() as db:
        assert virtual_keys.revoke_virtual_key(db, db.get(GatewayVirtualKey, key_id))
        db.commit()
    assert _chat(client, secret, "after").status_code == 401
    assert _chat(client, secret[:-4] + "zzzz", "forged").status_code == 401
    # the autocommit lookup left no connection behind in that mode: an ordinary transaction still rolls back
    with env.factory() as db:
        db.execute(text("UPDATE gateway_virtual_keys SET name = 'changed' WHERE id = :k"), {"k": key_id})
        db.rollback()
    assert env.key_row(key_id).name == "r1"


@pytest.mark.asyncio
async def test_when_every_provider_fails_the_release_and_the_error_row_are_one_transaction(env):
    key_id, _secret = env.key(rpm_limit=1_000, budget_usd=100.0)
    vk = env.context(key_id)
    env.reset()
    with pytest.raises(HTTPException) as err:
        await env.gw.route_chat_completion(env.pid, "gpt-4o-mini", MSG, provider="broken", virtual_key=vk)
    assert err.value.status_code == 503
    assert env.real_transactions == 2  # admission, then release + ERROR row (three before R1)
    row = env.key_row(key_id)
    assert row.spent_usd == 0 and row.spent_tokens == 0 and row.request_count == 0  # reservation given back
    with env.factory() as db:
        statuses = list(db.scalars(select(GatewayRequest.status).where(GatewayRequest.project_id == env.pid)))
    assert statuses == ["ERROR"]


# --- G1-L3 ---------------------------------------------------------------------------------------------------


def _project_window_is_last(env: Env, tx: int) -> bool:
    statements = [(stmt, params) for t, stmt, params, _iso in env.log if t == tx]
    touching = [i for i, (stmt, params) in enumerate(statements)
                if "gateway_rate_windows" in stmt and "'default'" in params]
    return bool(touching) and touching[-1] == len(statements) - 1


@pytest.mark.asyncio
async def test_the_project_window_is_the_last_statement_of_admission_and_settlement(env):
    key_id, _secret = env.key(rpm_limit=1_000, tpm_limit=10**8, budget_tokens=10**7)
    vk = env.context(key_id)
    env.reset()
    _resp, cache, _prov = await env.gw.route_chat_completion(
        env.pid, "gpt-4o-mini", MSG, provider="mock", virtual_key=vk, max_tokens=50
    )
    assert cache == "MISS"
    writes = sorted({t for t, stmt, _p, _i in env.log if "gateway_rate_windows" in stmt})
    assert len(writes) == 2, env.log  # the admission and the settlement
    for tx in writes:
        assert _project_window_is_last(env, tx), [e[1][:60] for e in env.log if e[0] == tx]
    row = env.key_row(key_id)
    assert row.request_count == 1 and row.spent_tokens > 0


@pytest.mark.asyncio
async def test_a_full_project_window_still_refuses_before_an_exhausted_budget(env):
    key_id, _secret = env.key(budget_tokens=10)
    vk = env.context(key_id)  # authenticated before the budget ran out (a stale context reaches the admission)
    now = time.time()
    env.gw.rate_limiter.clock = lambda: now  # one window for the whole test
    env.gw.rate_limiter.set_project_limits(env.pid, rpm=1, tpm=10**9)
    await env.gw.route_chat_completion(env.pid, "gpt-4o-mini", MSG, provider="mock")  # fills the window
    with env.factory() as db:
        db.execute(text("UPDATE gateway_virtual_keys SET spent_tokens = 10 WHERE id = :k"), {"k": key_id})
        db.commit()
    with pytest.raises(HTTPException) as err:
        await env.gw.route_chat_completion(env.pid, "gpt-4o-mini", MSG, provider="mock", virtual_key=vk)
    assert err.value.status_code == 429 and "RPM limit of 1" in str(err.value.detail)
    # with room in the project's window, the same key gets the budget refusal, and nothing was counted
    env.gw.rate_limiter.set_project_limits(env.pid, rpm=10_000, tpm=10**9)
    with pytest.raises(HTTPException) as err:
        await env.gw.route_chat_completion(env.pid, "gpt-4o-mini", MSG, provider="mock", virtual_key=vk)
    assert err.value.detail["code"] == "budget_exceeded"
    with env.factory() as db:
        counts = db.execute(text(
            "SELECT request_count FROM gateway_rate_windows WHERE project_id = :p AND scope = 'default'"
        ), {"p": env.pid}).scalars().all()
    assert counts == [1]
