"""D2 (cycle 5): clients and the local model limiter.

- R-10: one TLS context for the whole process, and the calls to the local model server reuse a
  pooled client (and its keep-alive connection) instead of building a client, a TLS context and a
  TCP connection per request; streams reuse a pooled async client per loop. Pooling keeps the
  ADR-016 pinning: a pooled client only dials the IP validated for it.
- Streams count in the local model gate: a stream holds a slot from its open until it is closed,
  so it shares the global and per-project caps with the buffered calls, and a full gate answers 429
  before the stream opens.
"""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from gateway_fakes import FakeLocalModelServer
from rbac_helpers import add_membership, make_user, session_token

from matrix_server.app import create_app
from matrix_server.auth import Role, create_project
from matrix_server.config import Settings
from matrix_server.egress import client as egress_client_mod
from matrix_server.egress import local_models
from matrix_server.egress.client import egress_client, shared_ssl_context
from matrix_server.egress.local_models import local_model_client
from matrix_server.egress.policy import EgressTarget
from matrix_server.gateway import local_stream
from matrix_server.gateway.local_gate import LocalModelGate, LocalModelGateSettings, local_model_gate
from matrix_server.gateway.ollama import OllamaProvider
from matrix_server.gateway.router import ProviderBusyError, ProviderExecutionError, ProviderNotConfiguredError

CHAT = "/api/v1/gateway/chat/completions"
MSG = [{"role": "user", "content": "hi"}]


@pytest.fixture(autouse=True)
def _hermetic_env(monkeypatch):
    for name in (
        "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "MATRIX_LOCAL_CHAT_MODEL", "MATRIX_GATEWAY_LOCAL_MODELS",
        "MATRIX_LOCAL_MODEL_CONCURRENCY", "MATRIX_LOCAL_MODEL_PER_PROJECT", "MATRIX_LOCAL_MODEL_QUEUE_SECONDS",
        "MATRIX_LOCAL_MODEL_MAX_WAITING",
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def count_ssl_contexts(monkeypatch):
    """Counts `httpx.create_ssl_context` calls from now on (the shared context already exists)."""
    shared_ssl_context()
    calls: list[int] = []
    real = httpx.create_ssl_context

    def counting(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(httpx, "create_ssl_context", counting)
    return calls


def _forget_pooled(url: str) -> None:
    """Drop a pooled client left for this host and port by an earlier test whose server had it (the OS
    reuses ephemeral ports), so `created` counts only this test's client."""
    port = int(url.rsplit(":", 1)[1])
    pool = local_models._LOCAL_POOL
    with pool._lock:
        stale = [key for key in pool._clients if key[3] == port]
        clients = [pool._clients.pop(key) for key in stale]
    for client in clients:
        client.close()


class _KeepAliveModelServer:
    """HTTP/1.1 model server that records the client port of every request (one port = one connection)."""

    def __init__(self) -> None:
        self.ports: list[int] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                return

            def do_POST(self):
                length = int(self.headers.get("content-length") or 0)
                self.rfile.read(length)
                outer.ports.append(self.client_address[1])
                data = json.dumps(
                    {"choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}}],
                     "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}
                ).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def keepalive_server(monkeypatch):
    with _KeepAliveModelServer() as srv:
        monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", srv.url)
        monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", srv.url)
        yield srv


@pytest.fixture
def fake_local(monkeypatch):
    with FakeLocalModelServer() as srv:
        monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", srv.url)
        monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", srv.url)
        monkeypatch.setenv("MATRIX_GATEWAY_LOCAL_MODELS", "boom,slow-qwen")
        yield srv


# --------------------------------------------------------------------------- R-10: TLS context and clients


def test_every_egress_client_shares_one_tls_context(count_ssl_contexts):
    clients = [local_model_client(purpose="model") for _ in range(3)]
    clients.append(local_model_client(purpose="embedding"))
    clients.append(egress_client(project_id="p", session_factory=lambda: None, purpose="webhook"))
    assert count_ssl_contexts == []  # no CA bundle loaded per client
    assert len({id(c._ssl_context) for c in clients}) == 1
    assert clients[0]._ssl_context is shared_ssl_context() is egress_client_mod.shared_ssl_context()


def test_buffered_local_calls_reuse_one_client_and_one_connection(keepalive_server, count_ssl_contexts):
    _forget_pooled(keepalive_server.url)
    before = local_models._LOCAL_POOL.created
    url = keepalive_server.url + "/v1/chat/completions"
    for _ in range(3):
        resp = local_model_client(purpose="model").post(url, json={"model": "m", "messages": MSG})
        assert resp.is_success
    assert local_models._LOCAL_POOL.created - before == 1  # one pooled client for the endpoint
    assert len(keepalive_server.ports) == 3 and len(set(keepalive_server.ports)) == 1  # one TCP connection
    assert count_ssl_contexts == []


def test_the_gateway_local_provider_reuses_the_connection_on_the_hot_path(keepalive_server, count_ssl_contexts):
    async def scenario() -> None:
        prov = OllamaProvider()
        for _ in range(3):
            data = await prov.complete(MSG, model="qwen2.5:0.5b")
            assert data["choices"][0]["message"]["content"] == "ok"

    asyncio.run(scenario())
    assert len(keepalive_server.ports) == 3 and len(set(keepalive_server.ports)) == 1
    assert count_ssl_contexts == []


def test_pooled_local_clients_stay_pinned_to_the_validated_ip():
    ctx = shared_ssl_context()
    pool = local_models._LocalClientPool()

    def target(ip: str, port: int = 11434) -> EgressTarget:
        return EgressTarget(url=f"http://ollama:{port}/v1/chat/completions", host="ollama", ip=ip, port=port)

    a = pool.get(target("10.0.0.5"), ctx)
    assert pool.get(target("10.0.0.5"), ctx) is a
    assert pool.get(target("10.0.0.6"), ctx) is not a  # a new DNS answer gets its own pinned client
    assert pool.get(target("10.0.0.5", 11435), ctx) is not a
    assert pool.created == 3
    backend = a._transport._pool._network_backend
    assert (backend._host, backend._ip) == ("ollama", "10.0.0.5")
    for client in pool._clients.values():
        client.close()


def test_the_pool_of_local_clients_is_bounded():
    ctx = shared_ssl_context()
    pool = local_models._LocalClientPool()
    for i in range(local_models._MAX_POOLED_TARGETS + 5):
        pool.get(EgressTarget(url="http://ollama:11434/", host="ollama", ip=f"10.0.1.{i}", port=11434), ctx)
    assert len(pool._clients) == local_models._MAX_POOLED_TARGETS


def test_user_url_hops_still_use_a_one_shot_client():
    c = egress_client(project_id="p", session_factory=lambda: None, purpose="webhook")
    http, owned = c._http_client(EgressTarget(url="https://example.com/", host="example.com", ip="93.184.216.34", port=443))
    try:
        assert owned is True
        pool = http._transport._pool
        assert (pool._max_connections, pool._max_keepalive_connections) == (1, 0)
    finally:
        http.close()


@pytest.mark.asyncio
async def test_streams_reuse_one_async_client_per_loop(fake_local, count_ssl_contexts):
    before = local_stream._STREAM_POOL.created
    prov = OllamaProvider()
    for _ in range(2):
        upstream = await prov.open_stream(MSG, model="qwen2.5:0.5b")
        chunks = [c async for c in upstream.chunks()]
        await upstream.aclose()
        assert chunks
    assert local_stream._STREAM_POOL.created - before == 1
    assert count_ssl_contexts == []


# --------------------------------------------------------------------------- streams in the local model gate


@pytest.mark.asyncio
async def test_a_stream_holds_a_gate_slot_until_it_is_closed(fake_local, monkeypatch):
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_CONCURRENCY", "1")
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_QUEUE_SECONDS", "0")
    gate = local_model_gate()
    assert gate.capacity == 1
    prov = OllamaProvider()
    upstream = await prov.open_stream(MSG, model="qwen2.5:0.5b")
    assert gate.running == 1
    with pytest.raises(ProviderBusyError) as busy:
        await prov.open_stream(MSG, model="qwen2.5:0.5b")  # a second stream waits for the first
    assert busy.value.status_code == 429 and not busy.value.trips_circuit_breaker
    with pytest.raises(ProviderBusyError):
        await prov.complete(MSG, model="qwen2.5:0.5b")  # buffered calls share the same slots
    assert [c async for c in upstream.chunks()]
    await upstream.aclose()
    await upstream.aclose()  # idempotent: the slot is given back once
    assert gate.running == 0 and gate._projects == {}
    again = await prov.open_stream(MSG, model="qwen2.5:0.5b")
    assert gate.running == 1
    await again.aclose()
    assert gate.running == 0


@pytest.mark.asyncio
async def test_a_stream_that_fails_to_open_gives_its_slot_back(fake_local, monkeypatch):
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_CONCURRENCY", "1")
    gate = local_model_gate()
    prov = OllamaProvider()
    with pytest.raises(ProviderExecutionError) as err:
        await prov.open_stream(MSG, model="boom")  # the fake server answers 500
    assert err.value.status_code == 500
    assert gate.running == 0 and gate._projects == {}
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", "")  # not configured: nothing taken either
    with pytest.raises(ProviderNotConfiguredError):
        await prov.open_stream(MSG, model="qwen2.5:0.5b")
    assert gate.running == 0


def test_a_lease_can_be_released_by_another_task():
    async def scenario() -> None:
        gate = LocalModelGate(LocalModelGateSettings(concurrency=2, per_project=1, queue_seconds=0))
        lease = await gate.lease("p")
        assert gate.running == 1 and not lease.released
        with pytest.raises(ProviderBusyError):
            await gate.lease("p")  # per-project cap
        other = await gate.lease("q")  # another project still gets the second slot

        async def closer() -> None:
            lease.release()

        await asyncio.create_task(closer())
        lease.release()
        assert lease.released and gate.running == 1
        other.release()
        assert gate.running == 0 and gate._projects == {}
        async with gate.slot("p"):
            assert gate.running == 1

    asyncio.run(scenario())


def test_a_waiting_lease_times_out_and_leaves_nothing_behind():
    async def scenario() -> None:
        gate = LocalModelGate(LocalModelGateSettings(concurrency=1, queue_seconds=0.1))
        held = await gate.lease("p")
        with pytest.raises(ProviderBusyError):
            await gate.lease("q")
        assert gate.waiting == 0 and set(gate._projects) == {"p"}
        held.release()
        assert gate._projects == {}

    asyncio.run(scenario())


# --------------------------------------------------------------------------- through the API


async def _drive(application, headers: dict, body: dict, *, disconnect: asyncio.Event | None = None,
                 first_chunk: asyncio.Event | None = None) -> list[dict]:
    raw = json.dumps(body).encode()
    scope = {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"}, "http_version": "1.1",
        "method": "POST", "scheme": "http", "path": CHAT, "raw_path": CHAT.encode(), "query_string": b"",
        "root_path": "", "client": ("127.0.0.1", 50001), "server": ("testserver", 80),
        "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(raw)).encode())]
        + [(k.lower().encode(), v.encode()) for k, v in headers.items()],
    }
    sent: list[dict] = []
    first = True
    gone = disconnect or asyncio.Event()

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
        if first_chunk is not None and is_data:
            first_chunk.set()

    await asyncio.wait_for(application(scope, receive, send), timeout=20)
    return sent


def _member(application) -> dict:
    factory = application.state.session_factory
    with factory() as db:
        project, _ = create_project(db, "D2", with_key=False)
        db.commit()
        pid = project.id
    uid = make_user(factory)
    add_membership(factory, uid, pid, Role.MEMBER)
    return {"Authorization": f"Bearer {session_token(factory, uid)}", "X-Matrix-Project": pid}


@pytest.mark.asyncio
async def test_the_gateway_answers_429_to_a_stream_while_the_gate_is_full(fake_local, monkeypatch, tmp_path):
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_CONCURRENCY", "1")
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_QUEUE_SECONDS", "0")
    application = create_app(Settings(database_url=f"sqlite:///{tmp_path}/d2.db", span_store="memory"))
    try:
        member = _member(application)
        disconnect, started = asyncio.Event(), asyncio.Event()
        slow = {"model": "ollama/slow-qwen", "stream": True, "messages": MSG}
        holder = asyncio.create_task(
            _drive(application, member, slow, disconnect=disconnect, first_chunk=started)
        )
        await asyncio.wait_for(started.wait(), timeout=10)
        quick = {"model": "ollama/local", "stream": True, "messages": MSG}
        busy = await _drive(application, member, quick)
        start = next(m for m in busy if m["type"] == "http.response.start")
        heads = {k.decode(): v.decode() for k, v in start["headers"]}
        body = b"".join(m.get("body", b"") for m in busy if m["type"] == "http.response.body")
        assert start["status"] == 429, body
        assert int(heads["retry-after"]) >= 1
        assert json.loads(body)["detail"]["code"] == "local_model_busy"
        disconnect.set()
        await holder
        assert local_model_gate().running == 0  # the closed stream gave its slot back
        ok = await _drive(application, member, quick)
        assert next(m for m in ok if m["type"] == "http.response.start")["status"] == 200
        assert local_model_gate().running == 0
    finally:
        application.state.db_engine.dispose()
