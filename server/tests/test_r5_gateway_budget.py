"""R5 / audit T-6: budget-reservation branches of the gateway router, per route and per outcome.

Drives `GatewayRouter` directly (mock provider, SQLite) so each branch is deterministic:
- the key's model allowlist on embeddings (mutant G7);
- a stale key context whose reservation is refused after the pre-check (`reserve_budget` -> 429), which
  must give the project's TPM window back;
- a key deleted between authentication and admission (`gone` -> 401);
- failure paths hand the reservation back, success paths settle it to the real usage.
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlalchemy import delete

from matrix_server.app import create_app
from matrix_server.auth import create_project
from matrix_server.config import Settings
from matrix_server.gateway import virtual_keys
from matrix_server.gateway.models import GatewayVirtualKey
from matrix_server.gateway.router import GatewayRouter, MockProvider
from matrix_server.gateway.tokens import estimate_input_tokens

MSG = [{"role": "user", "content": "hello"}]
INPUTS = ["alpha", "beta gamma"]
ROUTES = ["chat", "stream", "embed"]


class Env:
    def __init__(self, application, pid: str) -> None:
        self.application = application
        self.pid = pid
        self.gw: GatewayRouter = application.state.gateway_router
        self.gw.bind_session_factory(application.state.session_factory)
        self.gw.rate_limiter.set_project_limits(pid, rpm=10_000, tpm=10**9)
        self.gw.register_provider(MockProvider(name="mock", simulated_latency_ms=0))

    def key(self, **limits):
        with self.application.state.session_factory() as db:
            row, _secret = virtual_keys.issue_virtual_key(db, self.pid, name="r5", **limits)
            db.commit()
            self.key_id = row.id
        return self.ctx()

    def ctx(self):
        with self.application.state.session_factory() as db:
            return virtual_keys._context(db.get(GatewayVirtualKey, self.key_id))

    def row(self) -> GatewayVirtualKey:
        with self.application.state.session_factory() as db:
            row = db.get(GatewayVirtualKey, self.key_id)
            db.expunge(row)
            return row

    def tpm_now(self) -> int:
        return self.gw.rate_limiter.get_usage(self.pid)["tpm_current"]

    async def call(self, route: str, vkey, *, model: str = "m"):
        if route == "chat":
            return await self.gw.route_chat_completion(self.pid, model, MSG, provider="mock", virtual_key=vkey)
        if route == "embed":
            return await self.gw.route_embeddings(self.pid, model, INPUTS, provider="mock", virtual_key=vkey)
        stream = await self.gw.open_chat_stream(self.pid, model, MSG, provider="mock", virtual_key=vkey)
        return [c async for c in stream.events()]


@pytest.fixture
def env(tmp_path):
    application = create_app(Settings(database_url=f"sqlite:///{tmp_path}/r5b.db", span_store="memory"))
    with application.state.session_factory() as db:
        project, _ = create_project(db, "R5 budget", with_key=False)
        db.commit()
        pid = project.id
    yield Env(application, pid)
    application.state.db_engine.dispose()


@pytest.mark.asyncio
async def test_embeddings_enforce_the_key_model_allowlist(env):
    vk = env.key(allowed_models=["allowed-embed"], budget_tokens=10_000)
    with pytest.raises(HTTPException) as err:
        await env.call("embed", vk, model="forbidden-embed")
    assert err.value.status_code == 403 and err.value.detail["code"] == "model_not_allowed_for_key"
    assert env.gw.providers["mock"]._total_requests == 0  # refused before the provider
    assert env.row().spent_tokens == 0 and env.tpm_now() == 0  # and before any reservation
    data, provider = await env.call("embed", vk, model="allowed-embed")
    assert provider == "mock" and len(data["data"]) == len(INPUTS)


@pytest.mark.asyncio
async def test_a_refused_reservation_returns_the_project_tpm_window_and_never_calls_the_provider(env):
    stale = env.key(budget_tokens=100)  # the context says spent=0, so the pre-check passes
    assert virtual_keys.reserve_budget(env.application.state.session_factory, env.key_id, tokens=100) is None
    assert env.row().spent_tokens == 100  # a concurrent call took the whole budget
    for route in ROUTES:
        with pytest.raises(HTTPException) as err:
            await env.call(route, stale)
        assert err.value.status_code == 429 and err.value.detail["code"] == "budget_exceeded", route
        assert err.value.detail["budget"] == "tokens", route
        assert env.tpm_now() == 0, f"{route}: the estimated tokens stayed in the project window"
        assert env.row().spent_tokens == 100, route  # the refused call reserved nothing
    assert env.gw.providers["mock"]._total_requests == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ROUTES)
async def test_a_key_deleted_between_authentication_and_admission_is_401_not_a_budget_error(env, route):
    stale = env.key(budget_tokens=10_000)
    with env.application.state.session_factory() as db:
        db.execute(delete(GatewayVirtualKey).where(GatewayVirtualKey.id == env.key_id))
        db.commit()
    with pytest.raises(HTTPException) as err:
        await env.call(route, stale)
    assert err.value.status_code == 401
    assert env.tpm_now() == 0 and env.gw.providers["mock"]._total_requests == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ROUTES)
async def test_a_failing_provider_gives_the_whole_reservation_back(env, route):
    vk = env.key(budget_tokens=10_000)
    env.gw.register_provider(MockProvider(name="mock", should_fail=True, simulated_latency_ms=0))
    with pytest.raises(HTTPException):
        await env.call(route, vk)
    row = env.row()
    assert (row.spent_tokens, row.spent_usd) == (0, 0.0), route
    assert env.tpm_now() == 0, route


@pytest.mark.asyncio
async def test_embeddings_settle_the_reservation_to_the_real_usage(env):
    vk = env.key(budget_tokens=10_000)
    await env.call("embed", vk)
    row = env.row()
    assert row.spent_tokens == estimate_input_tokens(INPUTS)  # reserved estimate replaced by usage
    assert row.request_count == 1
    assert env.tpm_now() == estimate_input_tokens(INPUTS)
