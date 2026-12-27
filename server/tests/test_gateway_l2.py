"""L2 gateway: local provider (Ollama), SSE end to end, virtual keys `mxv_`, shared httpx pool,
token estimation. Hermetic: a fake local model server on 127.0.0.1 and in-process mock providers
(the real Ollama is exercised by `test_gateway_ollama_live.py`)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from gateway_fakes import FakeLocalModelServer
from rbac_helpers import add_membership, api_key_headers, make_user, session_token
from sqlalchemy import event, select, update

from matrix_server.app import create_app
from matrix_server.auth import Role, create_project
from matrix_server.config import Settings
from matrix_server.gateway import http_pool
from matrix_server.gateway.models import GatewayRequest, GatewayVirtualKey
from matrix_server.gateway.router import GatewayRouter, MockProvider, OpenAIProvider
from matrix_server.gateway.streaming import iter_sse_json
from matrix_server.gateway.tokens import (
    estimate_messages_tokens,
    estimate_text_tokens,
    usage_or_estimate,
)
from matrix_server.storage.db import utcnow
from matrix_server.storage.models import AuditLog

CHAT = "/api/v1/gateway/chat/completions"
EMB = "/api/v1/gateway/embeddings"
KEYS = "/api/v1/gateway/keys"
PG_URL = os.environ.get("MATRIX_TEST_DATABASE_URL")

PROVIDER_ENV = (
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_BASE_URL",
    "MATRIX_LOCAL_MODEL_ENDPOINTS",
    "MATRIX_LOCAL_LLM_URL",
    "MATRIX_LOCAL_CHAT_MODEL",
    "MATRIX_LOCAL_EMBED_MODEL",
    "MATRIX_LOCAL_VISION_MODEL",
    "MATRIX_GATEWAY_LOCAL_MODELS",
    "MATRIX_GATEWAY_LOCAL_TIMEOUT_SECONDS",
    "MATRIX_GATEWAY_LOCAL_STREAM_IDLE_SECONDS",
)


@pytest.fixture(autouse=True)
def _hermetic_env(monkeypatch):
    for name in PROVIDER_ENV:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(params=["sqlite", "postgres"])
def app(request, tmp_path):
    if request.param == "sqlite":
        url = f"sqlite:///{tmp_path}/l2.db"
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
def sqlite_app(tmp_path):
    application = create_app(Settings(database_url=f"sqlite:///{tmp_path}/l2s.db", span_store="memory"))
    yield application
    application.state.db_engine.dispose()


def _setup(application):
    client = TestClient(application)
    factory = application.state.session_factory
    with factory() as db:
        project, _ = create_project(db, "L2", with_key=False)
        other, _ = create_project(db, "L2 other", with_key=False)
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
    return client, pid, oid, heads


@pytest.fixture
def env(app):
    return (app, *_setup(app))


@pytest.fixture
def local_server(monkeypatch):
    with FakeLocalModelServer() as srv:
        monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", srv.url)
        monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", srv.url)
        monkeypatch.setenv("MATRIX_GATEWAY_LOCAL_MODELS", "nousage,redirect,boom,slow-qwen")
        yield srv


def _sse(text: str) -> list:
    out = []
    for block in text.split("\n\n"):
        block = block.strip()
        if not block:
            continue
        assert block.startswith("data: "), block
        payload = block[len("data: "):]
        out.append(payload if payload == "[DONE]" else json.loads(payload))
    return out


def _logs(application, project_id):
    with application.state.session_factory() as db:
        return db.scalars(
            select(GatewayRequest).where(GatewayRequest.project_id == project_id).order_by(GatewayRequest.ts)
        ).all()


# --- token estimation (audit MEDIUM 4) ------------------------------------------------------------


def test_token_estimate_depends_on_characters_not_spaces():
    assert estimate_text_tokens("") == 0
    assert estimate_text_tokens("x" * 4000) == 1000  # no spaces: the old split() estimate gave 2
    assert estimate_text_tokens("é" * 10) == 10  # non-ASCII: one token per character
    assert estimate_text_tokens("日本語のテキスト") == 8
    msgs = [{"role": "user", "content": "x" * 400}, {"role": "system", "content": [{"type": "text", "text": "abcd"}]}]
    assert estimate_messages_tokens(msgs) == (4 + 100) + (4 + 1) + 3
    # provider usage wins when present; missing pieces are estimated
    assert usage_or_estimate({"prompt_tokens": 5, "completion_tokens": 2}, prompt_tokens=99, completion="abcd") == (
        5, 2, 7, False)
    assert usage_or_estimate(None, prompt_tokens=10, completion="abcdefgh") == (10, 2, 12, True)
    assert usage_or_estimate({"prompt_tokens": 5, "completion_tokens": 0}, prompt_tokens=10, completion="abcd") == (
        5, 1, 6, True)


def test_tpm_precheck_cannot_be_bypassed_with_a_payload_without_spaces(env):
    application, client, pid, _oid, heads = env
    application.state.gateway_router.rate_limiter.set_project_limits(pid, rpm=100, tpm=1000)
    body = {"model": "gpt-4o", "provider": "mock", "messages": [{"role": "user", "content": "x" * 8000}]}
    resp = client.post(CHAT, headers=heads["member"], json=body)
    assert resp.status_code == 429, resp.text
    assert "TPM" in str(resp.json()["detail"])


# --- shared httpx pool (audit MEDIUM 1) ------------------------------------------------------------


@pytest.mark.asyncio
async def test_remote_providers_share_one_pooled_client_built_from_net(monkeypatch):
    built = []
    real = http_pool.net.async_client_kwargs

    def spy(transport=None):
        built.append(transport)
        return real(transport)

    monkeypatch.setattr(http_pool.net, "async_client_kwargs", spy)
    pool = http_pool.AsyncClientPool()
    c1, c2 = pool.get(), pool.get()
    assert c1 is c2 and pool.created == 1 and built == [None]
    assert c1.trust_env is False  # proxies come from net.proxy_mounts, never from httpx's own env parsing
    await pool.aclose()

    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "ok"}}],
                                         "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})

    prov = OpenAIProvider(api_key="sk-test-123456789", transport=httpx.MockTransport(handler))
    for _ in range(3):
        await prov.complete(messages=[{"role": "user", "content": "hi"}], model="gpt-4o")
    assert len(calls) == 3 and prov._pool is not None and prov._pool.created == 1


# --- local provider (Ollama) ------------------------------------------------------------------------


def test_local_model_answer_is_real_not_simulated_and_audited(env, local_server):
    application, client, pid, _oid, heads = env
    resp = client.post(CHAT, headers=heads["member"], json={"model": "local", "messages": [{"role": "user", "content": "hi"}]})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["choices"][0]["message"]["content"] == "hello from local"
    assert data["x_matrix"]["simulated"] is False and data["x_matrix"]["provider"] == "ollama"
    assert resp.headers["x-matrix-simulated"] == "false" and resp.headers["x-matrix-provider"] == "ollama"
    method, path, sent = local_server.requests[-1]
    assert (method, path) == ("POST", "/v1/chat/completions")
    assert sent["model"] == "qwen2.5:0.5b" and sent["stream"] is False  # `local` -> configured chat model
    [row] = _logs(application, pid)
    assert (row.provider, row.model, row.simulated, row.status) == ("ollama", "qwen2.5:0.5b", False, "DIRECT")
    with application.state.session_factory() as db:
        audits = db.scalars(select(AuditLog).where(AuditLog.action == "egress.request")).all()
    assert audits and audits[-1].detail["local"] is True and audits[-1].detail["purpose"] == "model"
    assert audits[-1].project_id == pid

    # `ollama/<name>` selects the provider explicitly; missing usage is estimated and flagged
    resp = client.post(CHAT, headers=heads["member"], json={"model": "ollama/nousage", "messages": [{"role": "user", "content": "hi"}]})
    assert resp.status_code == 200
    assert resp.json()["x_matrix"]["usage_estimated"] is True
    assert resp.json()["usage"]["completion_tokens"] == estimate_text_tokens("hello from local")


def test_local_model_names_are_checked_against_the_operator_config(env, local_server, monkeypatch):
    _application, client, _pid, _oid, heads = env
    for model in ("ollama/llama3:70b", "ollama/gpt-oss:120b-cloud", "ollama/../api/pull"):
        resp = client.post(CHAT, headers=heads["member"], json={"model": model, "messages": [{"role": "user", "content": "x"}]})
        assert resp.status_code == 400 and resp.json()["detail"]["code"] == "model_not_allowed", model
    monkeypatch.setenv("MATRIX_GATEWAY_LOCAL_MODELS", "llama3:70b,deepseek-v3.1:671b-cloud")
    resp = client.post(CHAT, headers=heads["member"], json={"model": "ollama/deepseek-v3.1:671b-cloud", "messages": [{"role": "user", "content": "x"}]})
    assert resp.status_code == 400  # cloud models forward to ollama.com: refused even when listed
    resp = client.post(CHAT, headers=heads["member"], json={"model": "ollama/llama3:70b", "messages": [{"role": "user", "content": "x"}]})
    assert resp.status_code == 200
    # an explicit provider=ollama with a remote model name is refused too
    resp = client.post(CHAT, headers=heads["member"], json={"provider": "ollama", "model": "gpt-4o", "messages": [{"role": "user", "content": "x"}]})
    assert resp.status_code == 400
    assert not any(p.startswith("/api/") and p != "/api/tags" for p in local_server.paths())


def test_local_provider_not_configured_is_503_never_a_silent_mock(env):
    _application, client, _pid, _oid, heads = env
    resp = client.post(CHAT, headers=heads["member"], json={"model": "local", "messages": [{"role": "user", "content": "x"}]})
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert detail["code"] == "provider_not_configured" and detail["missing_env_vars"] == ["MATRIX_LOCAL_MODEL_ENDPOINTS"]


def test_local_redirect_to_admin_api_and_errors_are_refused(env, local_server):
    _application, client, _pid, _oid, heads = env
    for stream in (False, True):
        resp = client.post(
            CHAT, headers=heads["member"],
            json={"model": "ollama/redirect", "stream": stream, "messages": [{"role": "user", "content": "x"}]},
        )
        assert resp.status_code == 503, (stream, resp.text)
    resp = client.post(CHAT, headers=heads["member"], json={"model": "ollama/boom", "messages": [{"role": "user", "content": "x"}]})
    assert resp.status_code == 503 and "500" in resp.text
    assert "/api/pull" not in local_server.paths()


# --- streaming --------------------------------------------------------------------------------------


def test_stream_from_local_server_relays_chunks_then_usage_then_done(env, local_server):
    application, client, pid, _oid, heads = env
    resp = client.post(
        CHAT, headers=heads["member"],
        json={"model": "qwen2.5:0.5b", "stream": True, "messages": [{"role": "user", "content": "hi"}]},
    )
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert resp.headers["x-matrix-provider"] == "ollama" and resp.headers["x-matrix-simulated"] == "false"
    assert resp.headers["x-matrix-cache"] == "BYPASS" and resp.headers["cache-control"] == "no-cache"
    events = _sse(resp.text)
    assert events[-1] == "[DONE]"
    deltas = [e["choices"][0]["delta"].get("content", "") for e in events[:-2]]
    assert "".join(deltas) == "Hello from local"
    final = events[-2]
    assert final["choices"] == [] and final["usage"] == {"prompt_tokens": 9, "completion_tokens": 3, "total_tokens": 12}
    trace = final["x_matrix"].pop("trace")  # the call's span (X1, ciclo 10)
    assert trace == {"trace_id": resp.headers["x-matrix-trace-id"], "span_id": resp.headers["x-matrix-span-id"]}
    assert final["x_matrix"] == {"simulated": False, "provider": "ollama", "cache": "BYPASS", "usage_estimated": False}
    assert "injected" not in resp.text and "retry" not in resp.text  # upstream SSE fields are never relayed
    _m, _p, sent = local_server.requests[-1]
    assert sent["stream"] is True and sent["stream_options"] == {"include_usage": True}
    [row] = _logs(application, pid)
    assert (row.status, row.provider, row.simulated, row.input_tokens, row.output_tokens) == ("DIRECT", "ollama", False, 9, 3)


def test_stream_mock_is_labelled_simulated_and_estimates_usage(env):
    application, client, pid, _oid, heads = env
    resp = client.post(CHAT, headers=heads["member"],
                       json={"model": "gpt-4o", "provider": "mock", "stream": True, "messages": [{"role": "user", "content": "hi"}]})
    assert resp.status_code == 200
    assert resp.headers["x-matrix-simulated"] == "true"
    events = _sse(resp.text)
    final = events[-2]
    assert final["x_matrix"]["simulated"] is True and final["x_matrix"]["usage_estimated"] is True
    text = "".join(e["choices"][0]["delta"].get("content", "") for e in events[:-2])
    assert text == "Mock gateway completion for gpt-4o"
    assert final["usage"]["completion_tokens"] == estimate_text_tokens(text)
    [row] = _logs(application, pid)
    assert row.simulated is True and row.status == "DIRECT"


def test_stream_error_after_first_byte_ends_with_error_event_and_logs_error(env):
    application, client, pid, _oid, heads = env
    application.state.gateway_router.register_provider(MockProvider(name="mock", stream_fail_after_chunks=2))
    resp = client.post(CHAT, headers=heads["member"],
                       json={"model": "m", "provider": "mock", "stream": True, "messages": [{"role": "user", "content": "hi"}]})
    assert resp.status_code == 200
    events = _sse(resp.text)
    assert "[DONE]" not in events
    assert events[-1]["error"]["code"] == "upstream_stream_error"
    assert len(events) == 3  # two chunks, then the error
    [row] = _logs(application, pid)
    assert row.status == "ERROR" and row.output_tokens > 0  # tokens produced before the error count


def test_stream_falls_back_only_before_the_first_byte(env):
    application, client, pid, _oid, heads = env
    gw: GatewayRouter = application.state.gateway_router
    gw.register_provider(MockProvider(name="flaky", should_fail=True, is_simulated=True))
    gw.register_provider(MockProvider(name="steady", is_simulated=True, mock_content="from steady"))
    gw.set_routing_order(["flaky", "steady"])
    resp = client.post(CHAT, headers=heads["member"], json={"model": "gpt-4o", "stream": True, "messages": [{"role": "user", "content": "x"}]})
    assert resp.status_code == 200 and resp.headers["x-matrix-provider"] == "steady"
    assert _logs(application, pid)[-1].status == "FALLBACK"


def test_no_db_connection_is_checked_out_while_the_stream_is_open(env):
    application, client, pid, _oid, heads = env
    engine = application.state.db_engine
    # The trace of the setup's calls (X1, ciclo 10) is written by a background thread with sessions of its own, and a
    # request of the setup can return its connection just after its response: let both finish first, or a checkout made
    # before the listeners and returned after them reads as -1.
    tracer = application.state.gateway_router.tracer
    assert tracer is None or tracer.drain(10.0)
    checked_out = getattr(engine.pool, "checkedout", lambda: 0)
    deadline = time.monotonic() + 10
    while checked_out() and time.monotonic() < deadline:
        time.sleep(0.01)
    out = {"n": 0}
    event.listen(engine, "checkout", lambda *a: out.__setitem__("n", out["n"] + 1))
    event.listen(engine, "checkin", lambda *a: out.__setitem__("n", out["n"] - 1))
    samples: list[int] = []

    class SamplingMock(MockProvider):
        async def open_stream(self, *args, **kwargs):
            upstream = await super().open_stream(*args, **kwargs)
            inner = upstream.chunks

            async def chunks():
                async for chunk in inner():
                    await asyncio.sleep(0.01)
                    samples.append(out["n"])
                    yield chunk

            upstream.chunks = chunks
            return upstream

    application.state.gateway_router.register_provider(SamplingMock(name="mock"))
    resp = client.post(CHAT, headers=heads["member"],
                       json={"model": "m", "provider": "mock", "stream": True, "messages": [{"role": "user", "content": "a b c d"}]})
    assert resp.status_code == 200 and _sse(resp.text)[-1] == "[DONE]"
    assert samples and all(n == 0 for n in samples), samples
    assert len(_logs(application, pid)) == 1  # written after the stream, in its own session


async def _asgi_post_then_disconnect(application, headers: dict, body: dict, *, after_chunks: int = 1) -> list[dict]:
    """Drive the ASGI app directly: send the request, then report `http.disconnect` once
    `after_chunks` SSE data chunks went out (what a browser closing the tab does)."""
    raw = json.dumps(body).encode()
    scope = {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"}, "http_version": "1.1",
        "method": "POST", "scheme": "http", "path": CHAT, "raw_path": CHAT.encode(), "query_string": b"",
        "root_path": "", "client": ("127.0.0.1", 50000), "server": ("testserver", 80),
        "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(raw)).encode())]
        + [(k.lower().encode(), v.encode()) for k, v in headers.items()],
    }
    gone = asyncio.Event()
    sent: list[dict] = []
    first = True

    async def receive():
        nonlocal first
        if first:
            first = False
            return {"type": "http.request", "body": raw, "more_body": False}
        await gone.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)
        is_data = message["type"] == "http.response.body" and message.get("body", b"").startswith(b"data:")
        if is_data and sum(1 for m in sent if m.get("body", b"").startswith(b"data:")) >= after_chunks:
            gone.set()

    await asyncio.wait_for(application(scope, receive, send), timeout=20)
    return sent


@pytest.mark.asyncio
async def test_client_disconnect_cancels_the_upstream_and_logs_cancelled(sqlite_app):
    application = sqlite_app
    _client, pid, _oid, heads = _setup(application)
    mock = MockProvider(name="mock", mock_content=" ".join(["w"] * 200), stream_chunk_delay_ms=50)
    application.state.gateway_router.register_provider(mock)
    sent = await _asgi_post_then_disconnect(
        application, heads["member"], {"model": "m", "provider": "mock", "stream": True, "messages": [{"role": "user", "content": "x"}]}
    )
    bodies = [m for m in sent if m["type"] == "http.response.body" and m.get("body")]
    assert 1 <= len(bodies) < 20  # stopped long before the 200 words
    assert mock.stream_closed == 1
    [row] = _logs(application, pid)
    assert row.status == "CANCELLED" and row.output_tokens >= 1
    logs = application.state.gateway_router.get_logs(project_id=pid)
    assert logs[0]["status_code"] == 499


@pytest.mark.asyncio
async def test_client_disconnect_closes_the_connection_to_the_local_server(sqlite_app, local_server):
    application = sqlite_app
    _client, pid, _oid, heads = _setup(application)
    await _asgi_post_then_disconnect(
        application, heads["member"],
        {"model": "ollama/slow-qwen", "stream": True, "messages": [{"role": "user", "content": "x"}]},
    )
    assert await asyncio.to_thread(local_server.disconnected.wait, 5), "the local server kept streaming"
    assert local_server.chunks_sent < 50
    assert _logs(application, pid)[-1].status == "CANCELLED"


@pytest.mark.asyncio
async def test_sse_parser_ignores_comments_and_fields_and_raises_on_error_events():
    async def lines(items):
        for i in items:
            yield i

    got = [c async for c in iter_sse_json(lines(["data: {\"a\":1}", "", ": ping", "", "event: x", "data: {\"b\":2}", "", "data: [DONE]", "", "data: {\"c\":3}", ""]))]
    assert got == [{"a": 1}, {"b": 2}]
    with pytest.raises(Exception, match="boom"):
        [c async for c in iter_sse_json(lines(["data: {\"error\": {\"message\": \"boom\"}}", ""]))]
    with pytest.raises(Exception, match="invalid stream chunk"):
        [c async for c in iter_sse_json(lines(["data: not json", ""]))]


# --- embeddings ---------------------------------------------------------------------------------------


def test_embeddings_local_mock_and_unsupported(env, local_server):
    application, client, pid, _oid, heads = env
    resp = client.post(EMB, headers=heads["member"], json={"model": "local", "input": ["a", "b"]})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert len(data["data"]) == 2 and data["model"] == "all-minilm"
    assert data["x_matrix"]["simulated"] is False and resp.headers["x-matrix-provider"] == "ollama"
    _m, path, sent = local_server.requests[-1]
    assert path == "/v1/embeddings" and sent["model"] == "all-minilm"

    resp = client.post(EMB, headers=heads["member"], json={"model": "m", "provider": "mock", "input": "hello"})
    assert resp.status_code == 200 and resp.json()["x_matrix"]["simulated"] is True
    assert len(resp.json()["data"][0]["embedding"]) == 16

    resp = client.post(EMB, headers=heads["member"], json={"model": "claude", "provider": "anthropic", "input": "x"})
    assert resp.status_code == 422 and resp.json()["detail"]["code"] == "embeddings_not_supported"
    assert client.post(EMB, headers=heads["member"], json={"input": ["x"] * 257}).status_code == 422
    assert client.post(EMB, headers=heads["viewer"], json={"input": "x"}).status_code == 403
    rows = _logs(application, pid)
    assert [r.route for r in rows] == [EMB, EMB]


# --- virtual keys --------------------------------------------------------------------------------------


def _create_key(client, heads, **body):
    resp = client.post(KEYS, headers=heads["admin"], json={"name": "ci", **body})
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_virtual_key_lifecycle_secret_once_hash_only_and_audit(env):
    application, client, pid, _oid, heads = env
    created = _create_key(client, heads, rpm_limit=10, budget_usd=5.0, allowed_models=["gpt-4o"])
    secret, key = created["secret"], created["key"]
    assert secret.startswith("mxv_") and secret.split("_")[1] == key["prefix"]
    assert key["status"] == "active" and key["limits"] == {"rpm": 10, "tpm": None, "budget_usd": 5.0, "budget_tokens": None}

    listing = client.get(KEYS, headers=heads["admin"]).json()
    assert listing["total"] == 1 and secret not in json.dumps(listing) and "key_hash" not in json.dumps(listing)
    with application.state.session_factory() as db:
        row = db.get(GatewayVirtualKey, key["id"])
        assert row.key_hash == hashlib.sha256(secret.encode()).hexdigest()
        assert secret not in json.dumps({c.name: str(getattr(row, c.name)) for c in row.__table__.columns})
        actions = [a.action for a in db.scalars(select(AuditLog).where(AuditLog.target == key["id"])).all()]
    assert actions == ["gateway_key.create"]

    vk = {"Authorization": f"Bearer {secret}"}
    resp = client.post(CHAT, headers=vk, json={"model": "gpt-4o", "provider": "mock", "messages": [{"role": "user", "content": "hi"}]})
    assert resp.status_code == 200, resp.text
    usage = client.get(KEYS, headers=heads["admin"]).json()["items"][0]["usage"]
    assert usage["requests"] == 1 and usage["spent_tokens"] == resp.json()["usage"]["total_tokens"]
    assert _logs(application, pid)[-1].project_id == pid

    assert client.delete(f"{KEYS}/{key['id']}", headers=heads["admin"]).status_code == 204
    assert client.delete(f"{KEYS}/{key['id']}", headers=heads["admin"]).status_code == 204  # idempotent
    assert client.post(CHAT, headers=vk, json={"model": "gpt-4o", "provider": "mock", "messages": [{"role": "user", "content": "x"}]}).status_code == 401
    assert client.get(KEYS, headers=heads["admin"]).json()["items"][0]["status"] == "revoked"
    with application.state.session_factory() as db:
        actions = [a.action for a in db.scalars(select(AuditLog).where(AuditLog.target == key["id"])).all()]
        details = json.dumps([a.detail for a in db.scalars(select(AuditLog).where(AuditLog.target == key["id"])).all()])
    assert sorted(actions) == ["gateway_key.create", "gateway_key.revoke"] and secret not in details


def test_virtual_key_management_is_admin_only_and_project_scoped(env):
    _application, client, _pid, _oid, heads = env
    for who in ("member", "viewer", "key"):
        assert client.get(KEYS, headers=heads[who]).status_code == 403, who
        assert client.post(KEYS, headers=heads[who], json={"name": "x"}).status_code == 403, who
    key = _create_key(client, heads)["key"]
    assert client.delete(f"{KEYS}/{key['id']}", headers=heads["member"]).status_code == 403
    assert client.delete(f"{KEYS}/{key['id']}", headers=heads["other_admin"]).status_code == 404  # other project
    assert client.get(KEYS, headers=heads["other_admin"]).json()["items"] == []
    assert client.post(KEYS, headers=heads["admin"], json={"name": "x", "rpm_limit": 0}).status_code == 422
    assert client.post(KEYS, headers=heads["admin"], json={"name": "x", "expires_at": "2000-01-01T00:00:00Z"}).status_code == 422
    assert client.post(KEYS, headers=heads["admin"], json={"name": "x", "secret": "mine"}).status_code == 422


def test_virtual_key_reaches_only_the_gateway_inference_routes(env):
    _application, client, pid, oid, heads = env
    secret = _create_key(client, heads)["secret"]
    vk = {"Authorization": f"Bearer {secret}"}
    for path in ("/api/v1/traces", "/api/v1/gateway/stats", "/api/v1/gateway/logs", KEYS, f"/api/v1/projects/{pid}/keys"):
        assert client.get(path, headers=vk).status_code == 401, path
    assert client.post(EMB, headers=vk, json={"model": "m", "provider": "mock", "input": "x"}).status_code == 200
    # a key used against another project is "not found", like project API keys
    resp = client.post(CHAT, headers={**vk, "X-Matrix-Project": oid},
                       json={"model": "m", "provider": "mock", "messages": [{"role": "user", "content": "x"}]})
    assert resp.status_code == 404
    for bad in ("mxv_", "mxv_zzzzzzzz_secret", secret[:-2] + "xx", "mxv_" + secret.split("_")[1] + "_x"):
        resp = client.post(CHAT, headers={"Authorization": f"Bearer {bad}"},
                           json={"model": "m", "provider": "mock", "messages": [{"role": "user", "content": "x"}]})
        assert resp.status_code == 401, bad


def test_virtual_key_limits_budget_models_and_expiry(env):
    application, client, _pid, _oid, heads = env
    msg = {"messages": [{"role": "user", "content": "hello"}], "provider": "mock"}

    now = time.time()
    application.state.gateway_router.rate_limiter.clock = lambda: now  # one window for the whole test
    rpm = {"Authorization": f"Bearer {_create_key(client, heads, rpm_limit=1)['secret']}"}
    assert client.post(CHAT, headers=rpm, json={"model": "a", **msg}).status_code == 200
    resp = client.post(CHAT, headers=rpm, json={"model": "b", **msg})
    assert resp.status_code == 429 and resp.json()["detail"]["code"] == "key_rate_limited"
    # the project itself is not throttled by one key's limit
    assert client.post(CHAT, headers=heads["member"], json={"model": "c", **msg}).status_code == 200

    budget = {"Authorization": f"Bearer {_create_key(client, heads, budget_tokens=5)['secret']}"}
    assert client.post(CHAT, headers=budget, json={"model": "d", **msg}).status_code == 200
    resp = client.post(CHAT, headers=budget, json={"model": "e", **msg})
    assert resp.status_code == 429 and resp.json()["detail"] == {
        "code": "budget_exceeded", "message": "The virtual key's tokens budget is exhausted.", "budget": "tokens"}

    models = {"Authorization": f"Bearer {_create_key(client, heads, allowed_models=['gpt-4o-mini'])['secret']}"}
    resp = client.post(CHAT, headers=models, json={"model": "gpt-4o", **msg})
    assert resp.status_code == 403 and resp.json()["detail"]["code"] == "model_not_allowed_for_key"
    assert client.post(CHAT, headers=models, json={"model": "gpt-4o-mini", **msg}).status_code == 200

    created = _create_key(client, heads)
    with application.state.session_factory() as db:
        db.execute(update(GatewayVirtualKey).where(GatewayVirtualKey.id == created["key"]["id"])
                   .values(expires_at=utcnow()))
        db.commit()
    expired = {"Authorization": f"Bearer {created['secret']}"}
    assert client.post(CHAT, headers=expired, json={"model": "f", **msg}).status_code == 401
    assert client.get(KEYS, headers=heads["admin"]).json()["items"][-1]["status"] == "expired"


def test_virtual_key_streaming_charges_the_key(env):
    _application, client, _pid, _oid, heads = env
    created = _create_key(client, heads)
    vk = {"Authorization": f"Bearer {created['secret']}"}
    resp = client.post(CHAT, headers=vk, json={"model": "m", "provider": "mock", "stream": True,
                                               "messages": [{"role": "user", "content": "x"}]})
    assert resp.status_code == 200
    total = _sse(resp.text)[-2]["usage"]["total_tokens"]
    usage = client.get(KEYS, headers=heads["admin"]).json()["items"][0]["usage"]
    assert usage == {"spent_usd": 0.0, "spent_tokens": total, "requests": 1}


def test_inference_rbac(env):
    _application, client, _pid, _oid, heads = env
    body = {"model": "m", "provider": "mock", "messages": [{"role": "user", "content": "x"}]}
    assert client.post(CHAT, json=body).status_code == 401
    assert client.post(CHAT, headers=heads["viewer"], json=body).status_code == 403
    assert client.post(CHAT, headers=heads["key"], json=body).status_code == 200  # write key = member
    providers = {p["name"]: p for p in client.get("/api/v1/gateway/providers", headers=heads["viewer"]).json()["providers"]}
    assert providers["ollama"]["simulated"] is False and providers["mock"]["simulated"] is True
    assert providers["ollama"]["supports_stream"] and providers["ollama"]["supports_embeddings"]
    assert "qwen2.5:0.5b" in providers["ollama"]["models"]
    rules = client.get("/api/v1/gateway/rules", headers=heads["viewer"]).json()["rules"]
    assert any(r["primary_provider"] == "ollama" for r in rules)


def test_warning_header_is_printable_ascii(env):
    _application, client, _pid, _oid, heads = env
    resp = client.post(CHAT, headers=heads["member"], json={
        "model": "m", "provider": "mock", "messages": [{"role": "user", "content": "x"}], "bad\r\nset-cookie: a=b": 1})
    assert resp.status_code == 200
    assert "set-cookie" not in {k.lower() for k in resp.headers}
    assert "\r" not in resp.headers["x-matrix-warnings"] and "dropped_param:badset-cookie" in resp.headers["x-matrix-warnings"]
