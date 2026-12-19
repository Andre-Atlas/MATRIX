"""C4 adversarial security review of the gateway (AND-48): every test here failed before its fix, or
pins an attack that was tried and held. Report: docs/atlas/2026-11-27-ciclo-local/reviews/C4-gateway.md."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time

import anyio
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from gateway_fakes import FakeLocalModelServer
from rbac_helpers import add_membership, api_key_headers, make_user, session_token
from sqlalchemy import select

from matrix_server.app import create_app
from matrix_server.auth import Role, create_project
from matrix_server.config import Settings
from matrix_server.gateway import virtual_keys
from matrix_server.gateway.models import GatewayRequest, GatewayVirtualKey
from matrix_server.gateway.router import GatewayRouter, MockProvider
from matrix_server.gateway.streaming import GatewaySSEResponse, GatewayStream, StreamOutcome, UpstreamStream
from matrix_server.storage.models import AuditLog

CHAT = "/api/v1/gateway/chat/completions"
EMB = "/api/v1/gateway/embeddings"
KEYS = "/api/v1/gateway/keys"
PG_URL = os.environ.get("MATRIX_TEST_DATABASE_URL")
MSG = [{"role": "user", "content": "hello"}]

PROVIDER_ENV = (
    "OPENAI_API_KEY", "OPENAI_BASE_URL", "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL",
    "MATRIX_LOCAL_MODEL_ENDPOINTS", "MATRIX_LOCAL_LLM_URL", "MATRIX_LOCAL_CHAT_MODEL",
    "MATRIX_LOCAL_EMBED_MODEL", "MATRIX_LOCAL_VISION_MODEL", "MATRIX_GATEWAY_LOCAL_MODELS",
    "MATRIX_GATEWAY_LOCAL_TIMEOUT_SECONDS", "MATRIX_GATEWAY_LOCAL_STREAM_IDLE_SECONDS",
)


@pytest.fixture(autouse=True)
def _hermetic_env(monkeypatch):
    for name in PROVIDER_ENV:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(params=["sqlite", "postgres"])
def app(request, tmp_path):
    if request.param == "sqlite":
        url = f"sqlite:///{tmp_path}/c4.db"
    else:
        if not PG_URL:
            pytest.skip("MATRIX_TEST_DATABASE_URL not set")
        from matrix_server.storage.db import Base, make_engine

        eng = make_engine(PG_URL)
        Base.metadata.drop_all(eng)
        eng.dispose()
        url = PG_URL
    application = create_app(Settings(database_url=url, span_store="memory"))
    yield application
    if request.param == "postgres":
        from matrix_server.storage.db import Base

        Base.metadata.drop_all(application.state.db_engine)
    application.state.db_engine.dispose()


@pytest.fixture
def env(app):
    client = TestClient(app)
    factory = app.state.session_factory
    with factory() as db:
        project, _ = create_project(db, "C4", with_key=False)
        other, _ = create_project(db, "C4 other", with_key=False)
        db.commit()
        pid, oid = project.id, other.id
    heads = {}
    for role in (Role.ADMIN, Role.MEMBER, Role.VIEWER):
        uid = make_user(factory)
        add_membership(factory, uid, pid, role)
        heads[role.label] = {"Authorization": f"Bearer {session_token(factory, uid)}", "X-Matrix-Project": pid}
    other_admin = make_user(factory)
    add_membership(factory, other_admin, oid, Role.ADMIN)
    heads["other_admin"] = {"Authorization": f"Bearer {session_token(factory, other_admin)}", "X-Matrix-Project": oid}
    heads["key"] = api_key_headers(factory, pid)
    return app, client, pid, oid, heads


@pytest.fixture
def local_server(monkeypatch):
    with FakeLocalModelServer() as srv:
        monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", srv.url)
        monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", srv.url)
        yield srv


def _create_key(client, heads, **body):
    resp = client.post(KEYS, headers=heads["admin"], json={"name": "c4", **body})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _bearer(created) -> dict:
    return {"Authorization": f"Bearer {created['secret']}"}


def _sse(text: str) -> list:
    out = []
    for block in text.split("\n\n"):
        block = block.strip()
        if block:
            assert block.startswith("data: "), block
            payload = block[len("data: "):]
            out.append(payload if payload == "[DONE]" else json.loads(payload))
    return out


# --- (1) virtual keys: scope, isolation, RBAC, hostile input ---------------------------------------------


def test_virtual_key_is_rejected_on_every_route_that_is_not_inference(env):
    """Walk every GET route of the app: whatever needs a credential must answer 401 to a virtual key,
    in `Authorization` and in `X-Matrix-Api-Key`."""
    application, client, pid, _oid, heads = env
    created = _create_key(client, heads)
    secret = created["secret"]
    checked = 0
    for path, ops in application.openapi()["paths"].items():
        if "get" not in ops or "{" in path or not path.startswith("/api/"):
            continue
        anonymous = client.get(path)
        if anonymous.status_code != 401:
            continue  # public route
        for headers in ({"Authorization": f"Bearer {secret}"}, {"X-Matrix-Api-Key": secret},
                        {"Authorization": f"Bearer {secret}", "X-Matrix-Project": pid}):
            resp = client.get(path, headers=headers)
            assert resp.status_code in (401, 403), (path, list(headers), resp.status_code)  # 403: wants a user session
        checked += 1
    assert checked > 10
    # mutating routes of the gateway itself
    vk = {"Authorization": f"Bearer {secret}"}
    assert client.post(KEYS, headers=vk, json={"name": "x"}).status_code == 401
    assert client.delete(f"{KEYS}/{created['key']['id']}", headers=vk).status_code == 401


# The only routes a virtual key may call: inference (T-17).
INFERENCE_ROUTES = frozenset({("POST", CHAT), ("POST", EMB)})


def test_virtual_key_is_rejected_on_every_method_of_every_route_that_is_not_inference(env):
    """T-17: walk every operation of the app (every method, path parameters included, not only GET routes
    without parameters): wherever an anonymous call is refused for lack of a credential, a virtual key is
    refused too, in both headers. Only the inference routes accept it."""
    application, client, pid, _oid, heads = env
    created = _create_key(client, heads)
    secret = created["secret"]
    variants = ({"Authorization": f"Bearer {secret}"}, {"X-Matrix-Api-Key": secret},
                {"Authorization": f"Bearer {secret}", "X-Matrix-Project": pid})
    checked: set[tuple[str, str]] = set()
    for template, ops in application.openapi()["paths"].items():
        if not template.startswith("/api/"):
            continue
        path = re.sub(r"\{[^}]+\}", "x0", template)  # any id: authentication runs before the lookup
        for method in sorted(m.upper() for m in ops if m in ("get", "post", "put", "patch", "delete")):
            if (method, template) in INFERENCE_ROUTES:
                continue
            body = {} if method in ("POST", "PUT", "PATCH") else None
            if client.request(method, path, json=body).status_code != 401:
                continue  # public route
            for headers in variants:
                resp = client.request(method, path, headers=headers, json=body)
                assert resp.status_code in (401, 403), (method, template, list(headers), resp.status_code)
            checked.add((method, template))
    methods = {m for m, _ in checked}
    assert {"GET", "POST", "DELETE"} <= methods and len(checked) > 50, sorted(checked)
    assert any(p.startswith(f"{KEYS}/") for m, p in checked if m == "DELETE")  # revoking a key
    # The inference routes do accept it (the walk above is not vacuous for them).
    assert client.post(CHAT, headers=variants[0], json={"model": "m", "provider": "mock", "messages": MSG}
                       ).status_code == 200


def test_revocation_is_immediate_and_other_projects_cannot_touch_the_key(env):
    _application, client, _pid, _oid, heads = env
    created = _create_key(client, heads)
    vk = _bearer(created)
    body = {"model": "m", "provider": "mock", "messages": MSG}
    assert client.post(CHAT, headers=vk, json=body).status_code == 200
    assert client.delete(f"{KEYS}/{created['key']['id']}", headers=heads["other_admin"]).status_code == 404
    assert client.post(CHAT, headers=vk, json=body).status_code == 200  # still alive
    assert client.delete(f"{KEYS}/{created['key']['id']}", headers=heads["admin"]).status_code == 204
    assert client.post(CHAT, headers=vk, json=body).status_code == 401
    assert client.post(EMB, headers=vk, json={"model": "m", "provider": "mock", "input": "x"}).status_code == 401


def test_key_creation_rejects_hostile_values(env):
    _application, client, _pid, _oid, heads = env
    bad = [
        {"rpm_limit": -1}, {"rpm_limit": 0}, {"rpm_limit": 10**12}, {"tpm_limit": -5}, {"tpm_limit": 0},
        {"tpm_limit": 10**12}, {"budget_usd": -0.01}, {"budget_usd": 1e300}, {"budget_tokens": 0},
        {"budget_tokens": -1}, {"budget_tokens": 10**30}, {"allowed_models": [" "]}, {"allowed_models": ["x"] * 51},
        {"allowed_models": ["x" * 201]}, {"name": ""}, {"name": "n" * 201}, {"expires_at": "1999-01-01T00:00:00Z"},
        {"rpm_limit": "10; drop"}, {"revoked_at": "2020-01-01T00:00:00Z"}, {"spent_tokens": -10**9},
    ]
    for extra in bad:
        body = {"name": "x", **extra}
        resp = client.post(KEYS, headers=heads["admin"], json=body)
        assert resp.status_code == 422, (extra, resp.status_code, resp.text)
    for literal in ('{"name":"x","budget_usd":NaN}', '{"name":"x","budget_usd":Infinity}', '{"name":"x","tpm_limit":1e400}',
                    '{"name":"x\\u0000y"}', '{"name":"x","allowed_models":["a\\u0000b"]}'):
        resp = client.post(KEYS, headers={**heads["admin"], "content-type": "application/json"}, content=literal)
        assert resp.status_code == 422, literal
    chat = '{"model":"m","provider":"mock","messages":[{"role":"user","content":"x"}],"temperature":%s}'
    for literal in ("NaN", "Infinity", "-Infinity"):
        resp = client.post(CHAT, headers={**heads["member"], "content-type": "application/json"}, content=chat % literal)
        assert resp.status_code == 422, literal


def test_key_secret_exists_only_in_the_creation_response_and_its_hash(env):
    application, client, pid, _oid, heads = env
    created = _create_key(client, heads)
    secret = created["secret"]
    listing = client.get(KEYS, headers=heads["admin"])
    assert secret not in listing.text and "key_hash" not in listing.text
    with application.state.session_factory() as db:
        row = db.get(GatewayVirtualKey, created["key"]["id"])
        stored = json.dumps({c.name: str(getattr(row, c.name)) for c in row.__table__.columns})
        assert secret not in stored and secret.split("_", 2)[2] not in stored
        assert row.key_hash == virtual_keys.hash_virtual_key(secret)
        audits = json.dumps([a.detail for a in db.scalars(select(AuditLog).where(AuditLog.project_id == pid)).all()])
        assert secret not in audits and secret.split("_", 2)[2] not in audits


def test_key_tpm_cannot_be_bypassed_with_a_payload_without_spaces(env):
    _application, client, _pid, _oid, heads = env
    vk = _bearer(_create_key(client, heads, tpm_limit=1000))
    body = {"model": "m", "provider": "mock", "messages": [{"role": "user", "content": "x" * 8000}]}
    resp = client.post(CHAT, headers=vk, json=body)
    assert resp.status_code == 429 and resp.json()["detail"]["code"] == "key_rate_limited"


# --- (1) budget: the lifetime cap must hold under concurrency ---------------------------------------------


def _router_with_key(application, pid, **limits):
    gw: GatewayRouter = application.state.gateway_router
    gw.bind_session_factory(application.state.session_factory)
    gw.rate_limiter.set_project_limits(pid, rpm=10_000, tpm=10**9)
    gw.register_provider(MockProvider(name="mock", simulated_latency_ms=150))
    with application.state.session_factory() as db:
        row, _secret = virtual_keys.issue_virtual_key(db, pid, name="race", **limits)
        db.commit()
        key_id = row.id

    def ctx():
        with application.state.session_factory() as db:
            return virtual_keys._context(db.get(GatewayVirtualKey, key_id))

    return gw, key_id, ctx


@pytest.mark.asyncio
async def test_concurrent_requests_cannot_overshoot_the_token_budget(env):
    application, _client, pid, _oid, _heads = env
    gw, _key_id, ctx = _router_with_key(application, pid, budget_tokens=1000)
    vk = ctx()
    # Admitted calls stay open until all 20 are decided: a call that finished early would give its
    # reservation back and let a later one in, which is not an overshoot (seen on slow CI runners).
    provider, decided, all_decided = gw.providers["mock"], [], asyncio.Event()
    complete = provider.complete

    def decide():
        decided.append(1)
        if len(decided) == 20:
            all_decided.set()

    async def held(*args, **kwargs):
        decide()
        await asyncio.wait_for(all_decided.wait(), timeout=30)
        return await complete(*args, **kwargs)

    provider.complete = held

    async def one(i: int):
        try:
            await gw.route_chat_completion(
                pid, f"model-{i}", [{"role": "user", "content": f"unique {i}"}], provider="mock", virtual_key=vk
            )
            return 200
        except HTTPException as exc:
            decide()
            return exc.status_code

    codes = await asyncio.gather(*(one(i) for i in range(20)))
    # each call reserves ~270 tokens (prompt + 256 default reply) until it finishes: 1000 admits 4
    assert 1 <= codes.count(200) <= 5, codes
    assert codes.count(429) >= 15, codes
    final = ctx()
    assert final.spent_tokens < 100  # reservations were replaced by the real (tiny) usage
    assert final.budget_exhausted() is None


@pytest.mark.asyncio
async def test_concurrent_streams_cannot_overshoot_the_token_budget(env):
    application, _client, pid, _oid, _heads = env
    gw, _key_id, ctx = _router_with_key(application, pid, budget_tokens=1000)
    vk = ctx()
    # Same hold as the non-stream test: an admitted stream waits until all 20 are decided, so one that
    # finished early cannot give its reservation back and let a later one in (Z1, ciclo 4: 8 of 20 got
    # through on a slow CI runner, which is not an overshoot).
    provider, decided, all_decided = gw.providers["mock"], [], asyncio.Event()
    open_stream = provider.open_stream

    def decide():
        decided.append(1)
        if len(decided) == 20:
            all_decided.set()

    async def held(*args, **kwargs):
        decide()
        await asyncio.wait_for(all_decided.wait(), timeout=30)
        return await open_stream(*args, **kwargs)

    provider.open_stream = held

    async def one(i: int):
        try:
            stream = await gw.open_chat_stream(
                pid, f"model-{i}", [{"role": "user", "content": f"unique {i}"}], provider="mock", virtual_key=vk
            )
        except HTTPException as exc:
            decide()
            return exc.status_code
        async for _ in stream.events():
            await asyncio.sleep(0.05)
        return 200

    codes = await asyncio.gather(*(one(i) for i in range(20)))
    assert 1 <= codes.count(200) <= 5, codes


@pytest.mark.asyncio
async def test_failed_and_cached_requests_give_the_reservation_back(env):
    application, _client, pid, _oid, _heads = env
    gw, _key_id, ctx = _router_with_key(application, pid, budget_tokens=10_000)
    vk = ctx()
    gw.register_provider(MockProvider(name="mock", should_fail=True, simulated_latency_ms=0))
    for _ in range(3):
        with pytest.raises(Exception, match="503|unavailable|detail"):
            await gw.route_chat_completion(pid, "m", MSG, provider="mock", virtual_key=vk)
    assert ctx().spent_tokens == 0 and ctx().spent_usd == 0.0
    gw.register_provider(MockProvider(name="mock", simulated_latency_ms=0))
    await gw.route_chat_completion(pid, "m", MSG, provider="mock", virtual_key=vk)
    first = ctx().spent_tokens
    assert 0 < first < 100
    await gw.route_chat_completion(pid, "m", MSG, provider="mock", virtual_key=vk)  # cache hit: free
    assert ctx().spent_tokens == first


def test_usd_budget_does_not_trust_an_unpriced_remote_model(env):
    """The price table does not know every model: cost 0 would let a key with `budget_usd` run
    unlimited traffic on an unlisted model. Such calls are refused; local and simulated ones are free."""
    application, client, _pid, _oid, heads = env
    application.state.gateway_router.register_provider(MockProvider(name="openai", is_simulated=False))
    vk = _bearer(_create_key(client, heads, budget_usd=1.0))
    body = {"provider": "openai", "messages": MSG}
    resp = client.post(CHAT, headers=vk, json={"model": "brand-new-frontier-model", **body})
    assert resp.status_code == 422 and resp.json()["detail"]["code"] == "model_unpriced_for_budget"
    assert client.post(CHAT, headers=vk, json={"model": "gpt-4o", **body}).status_code == 200
    assert client.post(CHAT, headers=vk, json={"model": "anything", "provider": "mock", "messages": MSG}).status_code == 200
    # a key without a USD budget is not affected
    free = _bearer(_create_key(client, heads, budget_tokens=10**6))
    assert client.post(CHAT, headers=free, json={"model": "brand-new-frontier-model", **body}).status_code == 200


# --- (1)/(3) model allowlist of the key ---------------------------------------------------------------------


def test_a_local_model_name_in_allowed_models_does_not_authorize_a_remote_provider(env, local_server):
    """A key limited to local models must not be able to send the prompt to a paid API by naming the
    local model with `provider: openai`."""
    application, client, _pid, _oid, heads = env
    remote = MockProvider(name="openai", is_simulated=False)
    application.state.gateway_router.register_provider(remote)
    vk = _bearer(_create_key(client, heads, allowed_models=["qwen2.5:0.5b", "local"]))
    for model in ("qwen2.5:0.5b", "local", "ollama/qwen2.5:0.5b"):
        resp = client.post(CHAT, headers=vk, json={"model": model, "provider": "openai", "messages": MSG})
        assert resp.status_code == 403, (model, resp.text)
        assert resp.json()["detail"]["code"] == "model_not_allowed_for_key"
    assert remote._total_requests == 0
    # the same names are fine for the local provider
    for model in ("qwen2.5:0.5b", "local"):
        assert client.post(CHAT, headers=vk, json={"model": model, "messages": MSG}).status_code == 200, model
    assert client.post(CHAT, headers=vk, json={"model": "x", "provider": "ollama", "messages": MSG}).status_code == 400


# --- (3) model selection -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "model",
    [
        "ollama/qwen2.5:0.5b\r\nx-evil: 1", "ollama/../api/pull", "ollama/%2e%2e/api/pull", "ollama//api/pull",
        "ollama/qwen2.5:0.5b\x00", "ollama/\u202eqwen2.5:0.5b", "ollama/qwen2.5:0.5b\u200b", "ollama/ qwen2.5:0.5b ",
        "ollama/QWEN2.5:0.5B-CLOUD", "ollama/gpt-oss:120b-cloud", "ollama/x:cloud", "ollama/x:120B-CLOUD",
        "ollama/hf.co/evil/model-cloud:latest", "ollama/" + "a" * 5000, "ollama/qwen2.5:0.5b/../../x",
        "ollama/http://169.254.169.254/", "ollama/llama3:70b",
    ],
)
def test_hostile_local_model_names_never_reach_the_local_server(env, local_server, model):
    _application, client, _pid, _oid, heads = env
    for path, body in ((CHAT, {"model": model, "messages": MSG}), (CHAT, {"model": model, "messages": MSG, "stream": True}),
                       (EMB, {"model": model, "input": "x"})):
        resp = client.post(path, headers=heads["member"], json=body)
        assert resp.status_code in (400, 422), (path, resp.status_code, resp.text[:200])
        assert not any(k.lower().startswith("x-evil") for k in resp.headers)
    assert local_server.requests == []


@pytest.mark.parametrize("field", ["model", "provider"])
def test_oversized_or_nul_model_and_provider_are_422_not_a_500_after_the_call(env, field):
    """`gateway_requests.model` is varchar(200) and PostgreSQL refuses NUL: the failure came after the
    provider had already answered (and been charged)."""
    application, client, _pid, _oid, heads = env
    for value in ("a" * 201, "a\x00b", "a" * 100_000):
        body = {"model": "m", "provider": "mock", "messages": MSG}
        body[field] = value
        for stream in (False, True):
            resp = client.post(CHAT, headers=heads["member"], json={**body, "stream": stream})
            assert resp.status_code in (400, 422), (field, len(value), stream, resp.status_code)
    resp = client.post(EMB, headers=heads["member"], json={"model": "a\x00b", "provider": "mock", "input": "x"})
    assert resp.status_code in (400, 422), resp.status_code
    assert application.state.gateway_router.providers["mock"]._total_requests == 0


@pytest.mark.parametrize("n", ["Infinity", "-Infinity", "NaN", "1e999", "[1]", '"x"', "{}", "true"])
def test_hostile_n_is_422_never_500(env, n):
    _application, client, _pid, _oid, heads = env
    raw = '{"model":"m","provider":"mock","messages":[{"role":"user","content":"x"}],"n":' + n + "}"
    resp = client.post(CHAT, headers={**heads["member"], "content-type": "application/json"}, content=raw)
    assert resp.status_code == 422, (n, resp.status_code, resp.text[:200])


# --- (2) streaming ----------------------------------------------------------------------------------------------


def test_sse_payload_never_carries_line_separators_that_a_naive_client_would_split_on(env):
    """`ensure_ascii=False` leaves U+2028, U+2029 and U+0085 raw; `str.splitlines()` (a common way to
    parse SSE) treats them as line ends, so model output could forge events for such clients."""
    application, client, _pid, _oid, heads = env
    evil = "a\u2028data: {\"error\":{\"message\":\"forged\"}}\u2029\u0085data: [DONE]"
    application.state.gateway_router.register_provider(MockProvider(name="mock", mock_content=evil))
    resp = client.post(CHAT, headers=heads["member"], json={"model": "m", "provider": "mock", "stream": True, "messages": MSG})
    assert resp.status_code == 200
    assert not any(ch in resp.text for ch in ("\u2028", "\u2029", "\u0085"))
    lines = [ln for ln in resp.text.splitlines() if ln]
    assert all(ln.startswith("data: ") for ln in lines) and sum(1 for ln in lines if ln == "data: [DONE]") == 1
    events = _sse(resp.text)
    assert "".join(e["choices"][0]["delta"].get("content", "") for e in events[:-2]) == evil  # JSON round-trips


def test_warnings_header_and_stream_cannot_inject_headers(env):
    _application, client, _pid, _oid, heads = env
    body = {"model": "m", "provider": "mock", "messages": MSG, "stream": True,
            "x\r\nSet-Cookie: s=1": 1, "y\u2028z\x00": 2, "w" * 5000: 3}
    resp = client.post(CHAT, headers=heads["member"], json=body)
    assert resp.status_code == 200
    assert "set-cookie" not in {k.lower() for k in resp.headers}
    warn = resp.headers["x-matrix-warnings"]
    assert warn.isascii() and all(32 <= ord(c) < 127 for c in warn) and len(warn) <= 1000


def test_upstream_error_text_is_redacted_for_the_client_and_the_logs(env):
    application, client, _pid, _oid, heads = env
    secret_text = "Bearer sk-abcdefghijklmnop at http://10.1.2.3:11434/api x-api-key: hunter2hunter2"
    application.state.gateway_router.register_provider(
        MockProvider(name="mock", stream_fail_after_chunks=1, fail_error_message=secret_text))
    resp = client.post(CHAT, headers=heads["member"], json={"model": "m", "provider": "mock", "stream": True, "messages": MSG})
    for leaked in ("sk-abcdefghijklmnop", "10.1.2.3", "hunter2hunter2"):
        assert leaked not in resp.text
    with application.state.session_factory() as db:
        stored = " ".join(r.error_sanitized or "" for r in db.scalars(select(GatewayRequest)).all())
    for leaked in ("sk-abcdefghijklmnop", "10.1.2.3", "hunter2hunter2"):
        assert leaked not in stored


def test_prompts_and_key_secrets_do_not_reach_logs_audit_or_the_request_table(env, local_server, caplog):
    application, client, pid, _oid, heads = env
    caplog.set_level(logging.DEBUG)
    marker = "PROMPT-MARKER-4f9a1c"
    created = _create_key(client, heads)
    vk = _bearer(created)
    body = {"messages": [{"role": "user", "content": marker}]}
    client.post(CHAT, headers=vk, json={"model": "ollama/boom", **body})  # upstream 500
    client.post(CHAT, headers=vk, json={"model": "ollama/boom", "stream": True, **body})
    client.post(CHAT, headers=vk, json={"model": "local", **body})
    client.post(CHAT, headers=vk, json={"model": "local", "stream": True, **body})
    client.post(CHAT, headers=vk, json={"model": "m", "provider": "mock", **body})
    client.post(EMB, headers=vk, json={"model": "local", "input": marker})
    client.post(CHAT, headers={"Authorization": f"Bearer {created['secret'][:-3]}xxx"}, json={"model": "local", **body})
    with application.state.session_factory() as db:
        dumped = json.dumps([a.detail for a in db.scalars(select(AuditLog)).all()], default=str)
        dumped += json.dumps([a.target for a in db.scalars(select(AuditLog)).all()], default=str)
        for r in db.scalars(select(GatewayRequest)).all():
            dumped += f"{r.model}{r.provider}{r.error_sanitized}{r.route}"
    dumped += caplog.text + json.dumps(application.state.gateway_router.get_logs(project_id=pid), default=str)
    secret_part = created["secret"].split("_", 2)[2]
    assert marker not in dumped and created["secret"] not in dumped and secret_part not in dumped


class _EndlessUpstream(UpstreamStream):
    def __init__(self, deadline: float) -> None:
        self.deadline = deadline
        self.closed = False
        self.sent = 0

    async def chunks(self):
        while True:
            self.sent += 1
            yield {"id": "x", "object": "chat.completion.chunk",
                   "choices": [{"index": 0, "delta": {"content": "w"}, "finish_reason": None}]}
            await asyncio.sleep(0)

    async def aclose(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_a_client_that_stops_reading_cannot_hold_the_upstream_past_its_deadline(monkeypatch):
    """A reader that never drains its socket blocks `send`, so nothing checks the upstream deadline:
    the generation (and the local model's slot) used to be held for as long as the client stayed
    connected."""
    monkeypatch.setattr("matrix_server.gateway.streaming.STREAM_DEADLINE_GRACE", 0.2)
    upstream = _EndlessUpstream(deadline=time.monotonic() + 0.4)
    outcomes: list[StreamOutcome] = []

    async def finalize(out):
        outcomes.append(out)

    stream = GatewayStream(upstream, provider_name="ollama", model="m", simulated=False, prompt_tokens_estimate=1,
                           finalize=finalize, sanitize=str)
    response = GatewaySSEResponse(stream)
    stalled = asyncio.Event()

    async def receive():
        await asyncio.Event().wait()  # the client never disconnects

    async def send(message):
        if message["type"] == "http.response.body" and message.get("body"):
            stalled.set()
            await asyncio.Event().wait()  # and never reads: backpressure

    scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"}, "method": "POST", "path": CHAT,
             "headers": [], "query_string": b""}
    with anyio.fail_after(15):
        await response(scope, receive, send)
    assert stalled.is_set() and upstream.closed and len(outcomes) == 1
    assert outcomes[0].outcome == "cancelled"


# --- (5) gateway.local_stream against the ADR-016 exception ---------------------------------------------------


class _RawModelServer:
    """A raw-socket server that answers one POST with a hand-made response, to exercise what
    `FakeLocalModelServer` does not: stalls, endless lines, bodies that never end."""

    def __init__(self, behaviour: str) -> None:
        import socket
        import threading

        self.behaviour = behaviour
        self.requests: list[bytes] = []
        self._sock = socket.socket()
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(8)
        self.url = f"http://127.0.0.1:{self._sock.getsockname()[1]}"
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        import threading

        self._sock.settimeout(0.2)
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except OSError:
                continue
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn) -> None:
        try:
            data = b""
            while b"\r\n\r\n" not in data:
                part = conn.recv(65536)
                if not part:
                    return
                data += part
            self.requests.append(data)
            head = b"HTTP/1.1 200 OK\r\ncontent-type: text/event-stream\r\nconnection: close\r\n\r\n"
            if self.behaviour == "stall":
                conn.sendall(head + b'data: {"choices":[{"delta":{"content":"a"}}]}\n\n')
                self._stop.wait(30)
            elif self.behaviour == "endless_line":
                conn.sendall(head)
                while not self._stop.is_set():
                    conn.sendall(b"a" * 65536)
            elif self.behaviour == "endless_events":
                conn.sendall(head)
                chunk = b'data: {"choices":[{"delta":{"content":"a"}}]}\n\n' * 1000
                while not self._stop.is_set():
                    conn.sendall(chunk)
            elif self.behaviour == "gzip":
                conn.sendall(head.replace(b"connection: close", b"content-encoding: gzip\r\nconnection: close")
                             + b"\x1f\x8b not really gzip\n")
        except OSError:
            pass
        finally:
            conn.close()

    def close(self) -> None:
        self._stop.set()
        self._sock.close()


@pytest.fixture
def raw_server(monkeypatch):
    servers: list[_RawModelServer] = []

    def make(behaviour: str) -> _RawModelServer:
        srv = _RawModelServer(behaviour)
        servers.append(srv)
        monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", srv.url)
        monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", srv.url)
        return srv

    yield make
    for srv in servers:
        srv.close()


async def _open(srv_url: str, path: str = "/v1/chat/completions", **kw):
    from matrix_server.gateway.local_stream import open_local_stream

    return await open_local_stream(
        srv_url + path, {"model": "m", "messages": MSG, "stream": True}, purpose="model", project_id=None,
        session_factory=None, **kw
    )


@pytest.mark.asyncio
async def test_local_stream_obeys_the_same_path_and_endpoint_rules_as_the_buffered_client(raw_server):
    from matrix_server.egress.policy import EgressError

    srv = raw_server("stall")
    port = srv.url.rsplit(":", 1)[1]
    for url_path in ("/api/pull", "/api/%70ull", "/v1/../api/pull", "//api/pull", "/v1/chat/completions/../../api/delete"):
        with pytest.raises(EgressError) as err:
            await _open(srv.url, url_path)
        assert err.value.reason == "local_path_not_allowed", url_path
    for base in (f"http://127.0.0.1:{int(port) + 1}", "http://169.254.169.254", "http://[::ffff:7f00:1]:" + port,
                 "http://user:pw@127.0.0.1:" + port, "https://127.0.0.1:" + port, "http://localhost:" + port):
        with pytest.raises(EgressError):
            await _open(base)
    assert srv.requests == []  # nothing was sent to the server


@pytest.mark.asyncio
async def test_local_stream_connection_is_pinned_to_the_validated_ip():
    import httpcore

    from matrix_server.gateway.local_stream import _PinnedAsyncBackend

    backend = _PinnedAsyncBackend("ollama", "10.0.0.5")
    dialled = []

    async def fake_connect(host, port, **kw):
        dialled.append((host, port))
        return object()

    backend._inner.connect_tcp = fake_connect  # type: ignore[method-assign]
    assert await backend.connect_tcp("OLLAMA", 11434)
    assert dialled == [("10.0.0.5", 11434)]  # the validated IP, whatever DNS says now
    for other in ("evil.example", "169.254.169.254", "10.0.0.5"):
        with pytest.raises(httpcore.ConnectError):
            await backend.connect_tcp(other, 11434)
    with pytest.raises(httpcore.ConnectError):
        await backend.connect_unix_socket("/var/run/docker.sock")
    assert dialled == [("10.0.0.5", 11434)]


@pytest.mark.asyncio
async def test_local_stream_idle_timeout_is_an_egress_error_with_a_message(raw_server):
    from matrix_server.egress.policy import EgressError

    srv = raw_server("stall")
    stream = await _open(srv.url, idle_timeout=0.3, timeout=5)
    got = []
    started = time.monotonic()
    with pytest.raises(EgressError) as err:
        async for line in stream.lines():
            got.append(line)
    await stream.aclose()
    assert got and time.monotonic() - started < 3
    assert err.value.reason == "timeout" and str(err.value)  # was a bare httpx.ReadTimeout with an empty message


@pytest.mark.asyncio
async def test_local_stream_caps_endless_lines_and_endless_bodies(raw_server):
    from matrix_server.egress.policy import EgressError

    for behaviour, kw in (("endless_line", {}), ("endless_events", {"max_bytes": 300_000})):
        raw_server(behaviour)
        srv_url = os.environ["MATRIX_LOCAL_LLM_URL"]
        stream = await _open(srv_url, timeout=10, **kw)
        with pytest.raises(EgressError) as err:
            async for _line in stream.lines():
                pass
        await stream.aclose()
        assert err.value.reason == "response_too_large", behaviour


@pytest.mark.asyncio
async def test_local_stream_does_not_decode_content_encoding(raw_server):
    """Asked for `identity`; a server that answers gzip anyway is read raw (no decompression, so no
    decompression bomb) and yields no events."""
    from matrix_server.gateway.streaming import iter_sse_json

    srv = raw_server("gzip")
    stream = await _open(srv.url)
    from matrix_server.egress.policy import EgressError

    events = []
    try:
        async for event in iter_sse_json(stream.lines()):
            events.append(event)
    except EgressError:  # the toy server hangs up abruptly: a clean, typed error
        pass
    await stream.aclose()
    assert events == []
    assert b"accept-encoding: identity" in srv.requests[0].lower()
