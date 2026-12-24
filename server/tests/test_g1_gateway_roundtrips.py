"""G1 (ciclo 6): fewer database round trips per gateway request, and a byte cap on the gateway cache.

- R-10 (rest): admission (key window, project window, budget reservation) is one transaction, and the
  settlement plus the log row is another; before G1 a key with limits and a budget opened seven.
- A refused admission rolls back every step before the refusal (nothing counted, nothing to give back).
- A joint settlement that fails is retried as two, so the spend and the log row survive each other.
- `pool_pre_ping` is gone from the hot path: only a connection idle `POOL_PING_IDLE_SECONDS` is pinged.
- Z1-L11 (rest): the cache has byte caps, global and per project, besides the entry counts.
"""

from __future__ import annotations

import os
import threading
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import event, select, text

from matrix_server.app import create_app
from matrix_server.auth import create_project
from matrix_server.config import Settings
from matrix_server.gateway import virtual_keys
from matrix_server.gateway.cache import ENTRY_OVERHEAD_BYTES, GatewayCache, entry_size_bytes
from matrix_server.gateway.models import GatewayRateWindow, GatewayRequest, GatewayVirtualKey
from matrix_server.gateway.router import GatewayRouter, MockProvider
from matrix_server.storage.db import Base, install_idle_ping, make_engine

PG_URL = os.environ.get("MATRIX_TEST_DATABASE_URL")
MSG = [{"role": "user", "content": "hello"}]


# --- round trips ------------------------------------------------------------------------------------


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
        with self.factory() as db:
            project, _ = create_project(db, f"G1 {uuid.uuid4().hex[:8]}", with_key=False)
            db.commit()
            self.pid = project.id
        self.gw.rate_limiter.set_project_limits(self.pid, rpm=10_000, tpm=10**9)
        self.transactions = 0
        self.statements = 0

        @event.listens_for(self.engine, "begin")
        def _begin(*_a) -> None:
            if not _from_trace_writer():
                self.transactions += 1

        @event.listens_for(self.engine, "before_cursor_execute")
        def _stmt(*_a) -> None:
            if not _from_trace_writer():
                self.statements += 1

    def key(self, **limits):
        with self.factory() as db:
            row, _secret = virtual_keys.issue_virtual_key(db, self.pid, name="g1", **limits)
            db.commit()
            self.key_id = row.id
            return virtual_keys._context(row)

    def row(self) -> GatewayVirtualKey:
        with self.factory() as db:
            row = db.get(GatewayVirtualKey, self.key_id)
            db.expunge(row)
            return row

    def windows(self) -> dict[str, tuple[int, int]]:
        """Requests and tokens per scope, summed over the scope's minute windows: a run that crosses a minute
        boundary writes two rows for one scope (R2 of ciclo 8, the flaky concurrent test found in K1)."""
        with self.factory() as db:
            rows = db.execute(
                select(GatewayRateWindow.scope, GatewayRateWindow.request_count, GatewayRateWindow.token_count).where(
                    GatewayRateWindow.project_id == self.pid
                )
            ).all()
        totals: dict[str, tuple[int, int]] = {}
        for scope, r, t in rows:
            requests, tokens = totals.get(scope, (0, 0))
            totals[scope] = (requests + int(r), tokens + int(t))
        return totals

    def log_rows(self) -> list[GatewayRequest]:
        with self.factory() as db:
            return list(db.scalars(select(GatewayRequest).where(GatewayRequest.project_id == self.pid)))


@pytest.fixture(params=["sqlite", "postgres"])
def env(request, tmp_path):
    if request.param == "sqlite":
        url = f"sqlite:///{tmp_path}/g1.db"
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


@pytest.mark.asyncio
async def test_a_key_with_limits_and_budget_costs_two_transactions_per_request(env):
    vk = env.key(rpm_limit=1_000, tpm_limit=10**8, budget_usd=100.0)
    await env.gw.route_chat_completion(env.pid, "gpt-4o-mini", MSG, provider="mock", virtual_key=vk)  # warm-up
    before_tx, before_st = env.transactions, env.statements
    _resp, cache, _prov = await env.gw.route_chat_completion(
        env.pid, "gpt-4o-mini", [{"role": "user", "content": "a new prompt"}], provider="mock", virtual_key=vk
    )
    assert cache == "MISS"
    # admission (key window, project window, reservation) + settlement and log: 7 transactions before G1
    assert env.transactions - before_tx == 2
    assert env.statements - before_st <= 7  # 3 admission + up to 2 reconciles + spend + log row


@pytest.mark.asyncio
async def test_the_trace_writer_is_not_counted_as_the_calls_transactions(env):
    """R2 of ciclo 8: the previous call's span, written by the trace thread during the measured call, used to add
    transactions to the count. Here the writer is made to land inside the window on purpose."""
    assert env.gw.tracer is not None  # create_app always builds the tracer (X1)
    vk = env.key(rpm_limit=1_000, budget_usd=100.0)
    await env.gw.route_chat_completion(env.pid, "gpt-4o-mini", MSG, provider="mock", virtual_key=vk)  # warm-up
    before_tx, before_st = env.transactions, env.statements
    await env.gw.route_chat_completion(
        env.pid, "gpt-4o-mini", [{"role": "user", "content": "another prompt"}], provider="mock", virtual_key=vk
    )
    assert env.gw.tracer.drain(10.0)  # both spans written, and their hooks run, inside the window
    assert env.gw.tracer.written >= 2
    assert env.transactions - before_tx == 2
    assert env.statements - before_st <= 7


@pytest.mark.asyncio
async def test_a_cache_hit_costs_two_transactions_and_logs_its_row(env):
    vk = env.key(rpm_limit=1_000, budget_usd=100.0)
    await env.gw.route_chat_completion(env.pid, "gpt-4o-mini", MSG, provider="mock", virtual_key=vk)
    before = env.transactions
    _resp, cache, _prov = await env.gw.route_chat_completion(env.pid, "gpt-4o-mini", MSG, provider="mock", virtual_key=vk)
    assert cache == "HIT"
    assert env.transactions - before == 2
    statuses = sorted(r.status for r in env.log_rows())
    assert statuses == ["CACHE_HIT", "DIRECT"]
    assert env.row().spent_tokens > 0 and env.row().request_count == 1  # the hit gave its reservation back


@pytest.mark.asyncio
async def test_a_refused_budget_rolls_back_both_windows(env):
    vk = env.key(rpm_limit=1_000, budget_tokens=10)
    with env.factory() as db:  # the key's budget runs out after authentication (a stale context)
        db.execute(text("UPDATE gateway_virtual_keys SET spent_tokens = 10 WHERE id = :k"), {"k": env.key_id})
        db.commit()
    with pytest.raises(HTTPException) as err:
        await env.gw.route_chat_completion(env.pid, "gpt-4o-mini", MSG, provider="mock", virtual_key=vk)
    assert err.value.status_code == 429 and err.value.detail["code"] == "budget_exceeded"
    # before G1 both windows kept the request counted (and the key's own window kept it for good)
    assert env.windows() == {}


@pytest.mark.asyncio
async def test_a_project_refusal_does_not_count_against_the_keys_window(env):
    env.gw.rate_limiter.set_project_limits(env.pid, rpm=1, tpm=10**9)
    vk = env.key(rpm_limit=1_000)
    await env.gw.route_chat_completion(env.pid, "gpt-4o-mini", MSG, provider="mock", virtual_key=vk)
    with pytest.raises(HTTPException) as err:
        await env.gw.route_chat_completion(env.pid, "gpt-4o-mini", [{"role": "user", "content": "b"}], provider="mock", virtual_key=vk)
    assert err.value.status_code == 429
    windows = env.windows()
    assert windows[vk.rate_scope][0] == 1  # only the admitted request
    assert windows["default"][0] == 1


@pytest.mark.asyncio
async def test_a_failed_joint_settlement_still_charges_and_logs(env, monkeypatch):
    vk = env.key(budget_usd=100.0)
    real_row = GatewayRouter._log_row
    calls = {"n": 0}

    def flaky_row(log):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("log row rejected")  # the joint transaction fails on the log
        return real_row(log)

    monkeypatch.setattr(GatewayRouter, "_log_row", staticmethod(flaky_row))
    resp, cache, _ = await env.gw.route_chat_completion(env.pid, "gpt-4o-mini", MSG, provider="mock", virtual_key=vk)
    assert cache == "MISS" and resp["choices"]
    row = env.row()
    assert row.request_count == 1 and row.spent_tokens == resp["usage"]["total_tokens"]  # settled alone
    assert [r.status for r in env.log_rows()] == ["DIRECT"]  # and logged alone, once
    assert len(env.gw.get_logs(project_id=env.pid)) == 1


@pytest.mark.asyncio
async def test_streams_and_embeddings_settle_and_log_in_one_transaction(env):
    vk = env.key(rpm_limit=1_000, budget_tokens=10**6)
    stream = await env.gw.open_chat_stream(env.pid, "gpt-4o-mini", MSG, provider="mock", virtual_key=vk)
    before = env.transactions
    _chunks = [c async for c in stream.events()]
    assert env.transactions - before == 1
    before = env.transactions
    await env.gw.route_embeddings(env.pid, "text-embedding-3-small", ["a", "b"], provider="mock", virtual_key=vk)
    assert env.transactions - before == 2
    assert sorted(r.status for r in env.log_rows()) == ["DIRECT", "DIRECT"]
    assert env.row().request_count == 2


@pytest.mark.asyncio
async def test_concurrent_requests_of_one_key_neither_deadlock_nor_lose_counts(env):
    """Admission and settlement lock the key window, the project window and the key in the same order."""
    import asyncio

    vk = env.key(rpm_limit=10_000, tpm_limit=10**9, budget_usd=1_000.0)
    n = 24

    async def one(i: int):
        prompt = [{"role": "user", "content": f"concurrent {i}"}]
        return await env.gw.route_chat_completion(env.pid, "gpt-4o-mini", prompt, provider="mock", virtual_key=vk)

    results = await asyncio.gather(*(one(i) for i in range(n)))
    used = sum(r[0]["usage"]["total_tokens"] for r in results)
    row = env.row()
    assert row.request_count == n and row.spent_tokens == used
    windows = env.windows()
    assert windows[vk.rate_scope] == (n, used) and windows["default"] == (n, used)
    assert len(env.log_rows()) == n


@pytest.mark.asyncio
async def test_concurrent_requests_across_a_minute_boundary_are_all_counted(env):
    """R2 of ciclo 8 (found in K1): when the requests fall in two minutes, each scope has two window rows. The
    test helper used to keep only the last row of a scope, so the test above failed on the CI now and then."""
    import asyncio

    vk = env.key(rpm_limit=10_000, tpm_limit=10**9, budget_usd=1_000.0)
    n = 24
    calls = {"n": 0}

    def clock() -> float:  # the first half of the admissions in one minute, the rest in the next
        calls["n"] += 1
        return 1_800_000_030.0 if calls["n"] <= n // 2 else 1_800_000_090.0

    env.gw.rate_limiter.clock = clock

    async def one(i: int):
        prompt = [{"role": "user", "content": f"boundary {i}"}]
        return await env.gw.route_chat_completion(env.pid, "gpt-4o-mini", prompt, provider="mock", virtual_key=vk)

    results = await asyncio.gather(*(one(i) for i in range(n)))
    used = sum(r[0]["usage"]["total_tokens"] for r in results)
    with env.factory() as db:
        starts = set(
            db.scalars(select(GatewayRateWindow.window_start).where(GatewayRateWindow.project_id == env.pid))
        )
    assert len(starts) == 2  # the run really crossed the boundary
    windows = env.windows()
    assert windows[vk.rate_scope] == (n, used) and windows["default"] == (n, used)


def test_record_usage_settles_a_given_back_reservation_in_one_statement(env):
    env.key(budget_usd=10.0)
    virtual_keys.record_usage(env.factory, env.key_id, cost_usd=0.5, tokens=50, requests=1)
    before = env.statements
    virtual_keys.record_usage(env.factory, env.key_id, cost_usd=-0.25, tokens=-20, requests=0)
    assert env.statements - before == 1  # before G1: a SELECT first, for the clamp warning
    row = env.row()
    assert row.spent_tokens == 30 and row.spent_usd == pytest.approx(0.25)
    virtual_keys.record_usage(env.factory, env.key_id, cost_usd=-1.0, tokens=-100, requests=0)  # clamps
    row = env.row()
    assert row.spent_tokens == 0 and row.spent_usd == 0.0


# --- the pool's ping --------------------------------------------------------------------------------


def _pinged_engine(tmp_path, idle_seconds):
    engine = make_engine(f"sqlite:///{tmp_path}/ping.db")
    install_idle_ping(engine, idle_seconds)
    pings = {"n": 0}
    original = engine.dialect.do_ping

    def counting(dbapi_conn):
        pings["n"] += 1
        return original(dbapi_conn)

    engine.dialect.do_ping = counting  # type: ignore[method-assign]
    return engine, pings


def test_a_connection_used_a_moment_ago_is_not_pinged(tmp_path):
    engine, pings = _pinged_engine(tmp_path, idle_seconds=30)
    for _ in range(5):
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    assert pings["n"] == 0  # pool_pre_ping sent one per checkout
    engine.dispose()


def test_an_idle_connection_is_pinged_and_a_dead_one_is_replaced(tmp_path):
    engine, pings = _pinged_engine(tmp_path, idle_seconds=0)
    with engine.connect() as conn:  # fresh connection: no ping
        conn.execute(text("SELECT 1"))
    assert pings["n"] == 0
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    assert pings["n"] == 1

    class Lost(Exception):
        pass

    dialect = engine.dialect
    state = {"dead": True}
    counting = dialect.do_ping

    def dying_ping(dbapi_conn):
        if state["dead"]:
            state["dead"] = False
            raise Lost("server closed the connection")
        return counting(dbapi_conn)

    dialect.do_ping = dying_ping  # type: ignore[method-assign]
    original_is_disconnect = dialect.is_disconnect
    dialect.is_disconnect = lambda e, c, cur: isinstance(e, Lost) or original_is_disconnect(e, c, cur)  # type: ignore[method-assign]
    with engine.connect() as conn:  # the dead connection is dropped and a new one is opened
        assert conn.execute(text("SELECT 1")).scalar() == 1
    engine.dispose()


def test_a_failed_ping_that_is_not_a_disconnect_is_raised(tmp_path):
    engine, _ = _pinged_engine(tmp_path, idle_seconds=0)
    with engine.connect():
        pass

    def broken(_dbapi_conn):
        raise ValueError("not a disconnect")

    engine.dialect.do_ping = broken  # type: ignore[method-assign]
    with pytest.raises(ValueError), engine.connect():
        pass
    engine.dispose()


def test_postgres_engines_no_longer_pre_ping_every_checkout():
    engine = make_engine("postgresql+psycopg://u:p@db.invalid:5432/x")  # no connection is opened
    assert engine.pool._pre_ping is False
    engine.dispose()


@pytest.mark.skipif(not PG_URL, reason="MATRIX_TEST_DATABASE_URL not set")
def test_postgres_hot_path_sends_no_ping():
    engine = make_engine(PG_URL)
    pings = {"n": 0}
    original = engine.dialect.do_ping

    def counting(dbapi_conn):
        pings["n"] += 1
        return original(dbapi_conn)

    engine.dialect.do_ping = counting  # type: ignore[method-assign]
    for _ in range(5):
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    assert pings["n"] == 0
    engine.dispose()


# --- cache byte caps ----------------------------------------------------------------------------------


def _msg(i: int) -> list[dict[str, str]]:
    return [{"role": "user", "content": f"prompt {i}"}]


def _answer(n: int, size: int) -> dict:
    return {"n": n, "text": "x" * size}


def test_entry_size_is_its_json_plus_a_fixed_overhead():
    assert entry_size_bytes({"a": 1}) == len('{"a":1}') + ENTRY_OVERHEAD_BYTES


def test_a_project_is_held_to_its_byte_cap_before_its_entry_count():
    one = entry_size_bytes(_answer(0, 10_000))
    cache = GatewayCache(max_entries=100, max_entries_per_project=100, max_bytes=10**9, max_bytes_per_project=3 * one)
    for i in range(10):
        cache.set(model="m", messages=_msg(i), temperature=0.0, response=_answer(i, 10_000), project_id="a")
    stats = cache.stats(project_id="a")
    assert stats["cached_entries"] == 3  # the counts allowed 100
    assert stats["cached_bytes"] <= 3 * one
    assert cache.get(model="m", messages=_msg(9), temperature=0.0, project_id="a") == _answer(9, 10_000)
    assert cache.get(model="m", messages=_msg(6), temperature=0.0, project_id="a") is None


def test_the_global_byte_cap_evicts_the_least_recently_used():
    one = entry_size_bytes(_answer(0, 10_000))
    cache = GatewayCache(max_entries=100, max_entries_per_project=100, max_bytes=2 * one, max_bytes_per_project=10**9)
    cache.set(model="m", messages=_msg(1), temperature=0.0, response=_answer(1, 10_000), project_id="a")
    cache.set(model="m", messages=_msg(2), temperature=0.0, response=_answer(2, 10_000), project_id="b")
    assert cache.get(model="m", messages=_msg(1), temperature=0.0, project_id="a") is not None  # 1 now recent
    cache.set(model="m", messages=_msg(3), temperature=0.0, response=_answer(3, 10_000), project_id="c")
    assert cache.get(model="m", messages=_msg(2), temperature=0.0, project_id="b") is None
    assert cache.stats()["cached_bytes"] <= 2 * one and cache.stats()["cached_entries"] == 2


def test_an_answer_bigger_than_the_cap_is_not_cached_and_evicts_nothing():
    cache = GatewayCache(max_bytes=10**9, max_bytes_per_project=50_000)
    cache.set(model="m", messages=_msg(1), temperature=0.0, response=_answer(1, 100), project_id="a")
    cache.set(model="m", messages=_msg(2), temperature=0.0, response=_answer(2, 100_000), project_id="a")
    assert cache.get(model="m", messages=_msg(2), temperature=0.0, project_id="a") is None
    assert cache.get(model="m", messages=_msg(1), temperature=0.0, project_id="a") is not None
    assert cache.stats(project_id="a")["cached_entries"] == 1


def test_byte_accounting_survives_replace_evict_and_clear():
    cache = GatewayCache()
    cache.set(model="m", messages=_msg(2), temperature=0.0, response=_answer(2, 10), project_id="b", ttl_seconds=0)
    for _ in range(3):  # the same key, replaced: counted once; the expired entry of b goes on the first set
        cache.set(model="m", messages=_msg(1), temperature=0.0, response=_answer(1, 1_000), project_id="a")
    assert cache.stats(project_id="b")["cached_bytes"] == 0
    assert cache.stats()["cached_bytes"] == entry_size_bytes(_answer(1, 1_000))
    assert cache.stats()["cached_bytes"] == cache.stats(project_id="a")["cached_bytes"]
    cache.clear()
    assert cache.stats()["cached_bytes"] == 0 and cache.stats(project_id="a")["cached_bytes"] == 0
