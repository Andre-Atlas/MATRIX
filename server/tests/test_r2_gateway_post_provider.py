"""R2 / audit F-4 and F-13: what happens to the budget reservation around the provider call.

- F-4: once the provider answered, a failing request log or accounting step must not turn the success
  into a 503 (the client would retry on another paid provider and the spend would be undone).
- F-13: a request cancelled after admission and before the provider answers gives its reservation back.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

import pytest

from matrix_server.app import create_app
from matrix_server.auth import create_project
from matrix_server.config import Settings
from matrix_server.gateway import virtual_keys
from matrix_server.gateway.models import GatewayVirtualKey
from matrix_server.gateway.router import GatewayRouter, MockProvider

MSG = [{"role": "user", "content": "hello"}]
INPUTS = ["alpha", "beta gamma"]


@dataclass
class SlowProvider(MockProvider):
    name: str = "slow"
    gate: asyncio.Event | None = None
    started: asyncio.Event | None = None

    async def complete(self, *a, **kw):
        self.started.set()
        await self.gate.wait()
        return await super().complete(*a, **kw)

    async def embed(self, *a, **kw):
        self.started.set()
        await self.gate.wait()
        return await super().embed(*a, **kw)

    async def open_stream(self, *a, **kw):
        self.started.set()
        await self.gate.wait()
        return await super().open_stream(*a, **kw)


class Env:
    def __init__(self, application, pid: str) -> None:
        self.application, self.pid = application, pid
        self.gw: GatewayRouter = application.state.gateway_router
        self.gw.bind_session_factory(application.state.session_factory)
        self.gw.rate_limiter.set_project_limits(pid, rpm=10_000, tpm=10**9)
        self.gw.register_provider(MockProvider(name="mock", simulated_latency_ms=0))

    def key(self, **limits):
        with self.application.state.session_factory() as db:
            row, _ = virtual_keys.issue_virtual_key(db, self.pid, name="r2", **limits)
            db.commit()
            self.key_id = row.id
            return virtual_keys._context(db.get(GatewayVirtualKey, row.id))

    def spent(self) -> tuple[int, float]:
        with self.application.state.session_factory() as db:
            row = db.get(GatewayVirtualKey, self.key_id)
            return row.spent_tokens, row.spent_usd

    def tpm_now(self) -> int:
        return self.gw.rate_limiter.get_usage(self.pid)["tpm_current"]


@pytest.fixture
def env(tmp_path):
    application = create_app(Settings(database_url=f"sqlite:///{tmp_path}/r2gw.db", span_store="memory"))
    with application.state.session_factory() as db:
        project, _ = create_project(db, "R2 gateway", with_key=False)
        db.commit()
        pid = project.id
    yield Env(application, pid)
    application.state.db_engine.dispose()


def _boom(*_a, **_kw):
    raise RuntimeError("database is down")


@pytest.mark.asyncio
async def test_a_failing_request_log_after_the_provider_answered_is_still_a_success(env, monkeypatch):
    vk = env.key(budget_tokens=100_000)
    monkeypatch.setattr(env.gw, "_record_log", _boom)
    response, _cache, provider = await env.gw.route_chat_completion(env.pid, "m", MSG, provider="mock", virtual_key=vk)
    assert provider == "mock" and response["choices"]
    assert env.gw.providers["mock"]._total_requests == 1  # no second paid call
    tokens, _usd = env.spent()
    assert tokens == response["usage"]["total_tokens"]  # the spend was settled, not undone


@pytest.mark.asyncio
async def test_a_failing_key_accounting_after_the_provider_answered_is_still_a_success(env, monkeypatch):
    vk = env.key(budget_tokens=100_000)
    monkeypatch.setattr(env.gw, "_record_key_usage", _boom)
    response, _cache, provider = await env.gw.route_chat_completion(env.pid, "m", MSG, provider="mock", virtual_key=vk)
    assert provider == "mock" and response["choices"]
    assert env.gw.providers["mock"]._total_requests == 1


@pytest.mark.asyncio
async def test_a_failing_request_log_does_not_fail_an_embeddings_call(env, monkeypatch):
    vk = env.key(budget_tokens=100_000)
    monkeypatch.setattr(env.gw, "_record_log", _boom)
    data, provider = await env.gw.route_embeddings(env.pid, "m", INPUTS, provider="mock", virtual_key=vk)
    assert provider == "mock" and len(data["data"]) == len(INPUTS)
    assert env.gw.providers["mock"]._total_requests == 1


@pytest.mark.asyncio
async def test_settling_twice_does_not_charge_twice(env):
    vk = env.key(budget_tokens=100_000)
    windows = await env.gw._admit(env.pid, 50, vk, 0.0)
    await env.gw._settle(env.pid, windows, 50, 20, vk, cost_usd=0.0)
    first = env.spent()
    await env.gw._settle(env.pid, windows, 50, 20, vk, cost_usd=0.0)
    assert env.spent() == first and first[0] == 20


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["chat", "embed", "stream"])
async def test_a_request_cancelled_before_the_provider_answers_releases_its_reservation(env, route):
    vk = env.key(budget_tokens=100_000)
    slow = SlowProvider(simulated_latency_ms=0, gate=asyncio.Event(), started=asyncio.Event())
    env.gw.register_provider(slow)

    async def go():
        if route == "chat":
            return await env.gw.route_chat_completion(env.pid, "m", MSG, provider="slow", virtual_key=vk)
        if route == "embed":
            return await env.gw.route_embeddings(env.pid, "m", INPUTS, provider="slow", virtual_key=vk)
        return await env.gw.open_chat_stream(env.pid, "m", MSG, provider="slow", virtual_key=vk)

    task = asyncio.create_task(go())
    await asyncio.wait_for(slow.started.wait(), 5)
    assert env.spent()[0] > 0 and env.tpm_now() > 0  # the reservation is in place
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert env.spent() == (0, 0.0), "the budget reservation leaked"
    assert env.tpm_now() == 0, "the TPM reservation leaked"


@pytest.mark.asyncio
async def test_a_request_cancelled_while_settling_a_delivered_answer_settles_exactly_once(env, monkeypatch):
    """Review R2-correctness-3: a cancellation inside the post-answer settle must not reconcile the
    windows a second time nor refund the reservation of a call the provider already answered."""
    import threading
    import time

    vk = env.key(budget_tokens=100_000, tpm_limit=10**9)  # a key window too, so both scopes settle
    real = env.gw.rate_limiter.reconcile_tokens
    calls: list[tuple] = []
    entered = threading.Event()

    def slow_reconcile(**kw):
        calls.append((kw.get("scope"), kw["actual_tokens"]))
        entered.set()
        time.sleep(0.2)
        return real(**kw)

    monkeypatch.setattr(env.gw.rate_limiter, "reconcile_tokens", slow_reconcile)
    task = asyncio.create_task(env.gw.route_chat_completion(env.pid, "m", MSG, provider="mock", virtual_key=vk))
    while not entered.is_set():
        await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(1.0)  # let the shielded settle finish its threads
    assert len(calls) == 2, calls  # project window once, key window once
    actual = calls[0][1]
    assert actual > 0 and all(c[1] == actual for c in calls), calls
    assert env.spent()[0] == actual, "the delivered call escaped the key budget"
