"""Z1 of cycle 5 (AND-83): fixes from the cycle's final audit.

- MEDIUM: the shared HTTP clients (local model pool, local stream pool, remote gateway pool, eval
  providers) keep no cookies, so a `Set-Cookie` answered to project A never goes out with project B.
- MEDIUM: `/ready` answers 503 within its deadline when the database stops answering on an open
  connection; PostgreSQL connections get TCP keepalives and `tcp_user_timeout`.
- LOW: a streamed response is closed when the audit after the send fails or the task is cancelled.
- LOW: clients pushed out of the local pools are closed (at once when idle, else on their last
  release), and the stream pool has a cap per loop.
- LOW: the HTTP eval providers reuse one client for every call and retry.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import anyio
import httpx
import pytest
from fastapi.testclient import TestClient

from matrix_server import app as app_mod
from matrix_server.app import create_app
from matrix_server.config import Settings
from matrix_server.egress import local_models
from matrix_server.egress.client import shared_ssl_context
from matrix_server.egress.local_models import LocalModelClient, local_model_client
from matrix_server.egress.policy import EgressTarget
from matrix_server.evals.providers import AnthropicProvider, OpenAICompatibleProvider, OpenAIEmbedder
from matrix_server.gateway import http_pool, local_stream
from matrix_server.gateway.local_stream import open_local_stream
from matrix_server.net import no_cookie_jar

MSG = [{"role": "user", "content": "hi"}]


@pytest.fixture(autouse=True)
def _hermetic_env(monkeypatch):
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "MATRIX_GATEWAY_LOCAL_MODELS"):
        monkeypatch.delenv(name, raising=False)


class _CookieServer:
    """Local model server that answers `Set-Cookie: sid=<n>` and records the `Cookie` header it got."""

    def __init__(self) -> None:
        self.cookies: list[str | None] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                return

            def do_POST(self):
                length = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                outer.cookies.append(self.headers.get("cookie"))
                n = len(outer.cookies)
                if body.get("stream"):
                    data = b'data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n'
                    ctype = "text/event-stream"
                else:
                    data = json.dumps({"choices": [{"message": {"role": "assistant", "content": "ok"}}]}).encode()
                    ctype = "application/json"
                self.send_response(200)
                self.send_header("content-type", ctype)
                self.send_header("set-cookie", f"sid=project-secret-{n}; Path=/")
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
def cookie_server(monkeypatch):
    with _CookieServer() as srv:
        monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", srv.url)
        monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", srv.url)
        yield srv


# --------------------------------------------------------------------------- MEDIUM: no shared cookies


def test_no_cookie_jar_keeps_nothing():
    jar = no_cookie_jar()
    seen = []

    def handler(request):
        seen.append(request.headers.get("cookie"))
        return httpx.Response(200, headers={"set-cookie": "sid=A; Path=/"})

    with httpx.Client(transport=httpx.MockTransport(handler), cookies=jar) as client:
        client.get("http://example.com/a")
        client.get("http://example.com/b")
        client.get("http://example.com/c")
    assert seen == [None, None, None]
    assert len(jar) == 0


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


def test_buffered_local_pool_does_not_carry_cookies_between_projects(cookie_server):
    _forget_pooled(cookie_server.url)
    before = local_models._LOCAL_POOL.created
    url = cookie_server.url + "/v1/chat/completions"
    for project in ("project-a", "project-b", "project-a"):
        resp = local_model_client(purpose="model", project_id=project, session_factory=None).post(
            url, json={"model": "m", "messages": MSG}
        )
        assert resp.is_success
    assert local_models._LOCAL_POOL.created - before == 1  # still one pooled client for the endpoint
    assert cookie_server.cookies == [None, None, None]


@pytest.mark.asyncio
async def test_stream_pool_does_not_carry_cookies_between_projects(cookie_server):
    before = local_stream._STREAM_POOL.created
    url = cookie_server.url + "/v1/chat/completions"
    for project in ("project-a", "project-b"):
        stream = await open_local_stream(
            url, {"model": "m", "messages": MSG, "stream": True}, purpose="model", project_id=project,
            session_factory=None,
        )
        lines = [line async for line in stream.lines()]
        await stream.aclose()
        assert any("[DONE]" in line for line in lines)
    assert local_stream._STREAM_POOL.created - before == 1
    assert cookie_server.cookies == [None, None]


@pytest.mark.asyncio
async def test_remote_gateway_pool_does_not_carry_cookies():
    seen = []

    def handler(request):
        seen.append(request.headers.get("cookie"))
        return httpx.Response(200, headers={"set-cookie": "sid=from-a; Path=/"}, json={"ok": True})

    pool = http_pool.AsyncClientPool(transport=httpx.MockTransport(handler))
    for _ in range(3):
        await pool.get().post("https://api.openai.com/v1/chat/completions", json={})
    assert pool.created == 1 and seen == [None, None, None]
    await pool.aclose()
    # the production client (no custom transport) is built with the same jar
    prod = http_pool.AsyncClientPool()
    client = prod.get()
    assert client.cookies.jar._policy.allowed_domains() == ()
    await prod.aclose()


# --------------------------------------------------------------------------- LOW: eval providers reuse a client


def _chat_ok(request):
    return httpx.Response(
        200,
        headers={"set-cookie": "sid=judge; Path=/"},
        json={"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}},
    )


def test_openai_compatible_judge_reuses_one_client_for_calls_and_retries(monkeypatch):
    seen = []
    flaky = {"left": 2}

    def handler(request):
        seen.append(request.headers.get("cookie"))
        if flaky["left"]:
            flaky["left"] -= 1
            return httpx.Response(503, headers={"set-cookie": "sid=retry; Path=/"}, json={"error": "busy"})
        return _chat_ok(request)

    prov = OpenAICompatibleProvider(
        base_url="http://judge.local/v1", transport=httpx.MockTransport(handler), sleep=lambda _s: None
    )
    built = []
    real = httpx.Client

    def counting(*args, **kwargs):
        built.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", counting)
    for _ in range(5):
        assert prov.complete(MSG, model="m").text == "ok"
    assert len(seen) == 7  # 5 calls, two of them after a retry
    assert built == [1] and prov.clients_built == 1
    assert seen == [None] * 7  # no cookie set by the server is replayed
    prov.close()
    assert prov.complete(MSG, model="m").text == "ok"  # closed: a later call builds a new client
    assert prov.clients_built == 2


def test_anthropic_judge_and_embedder_reuse_one_client(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-123456")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-123456")

    def anthropic(request):
        return httpx.Response(200, json={"content": [{"type": "text", "text": "ok"}],
                                         "usage": {"input_tokens": 1, "output_tokens": 1}})

    prov = AnthropicProvider(transport=httpx.MockTransport(anthropic))
    for _ in range(3):
        assert prov.complete(MSG, model="claude-haiku-5-5").text == "ok"
    assert prov.clients_built == 1

    def embeddings(request):
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1, 0.2]}]})

    emb = OpenAIEmbedder(transport=httpx.MockTransport(embeddings))
    for _ in range(3):
        assert emb.embed(["x"]) == [[0.1, 0.2]]
    assert emb.clients_built == 1


# --------------------------------------------------------------------------- LOW: pool eviction and caps


def _target(i: int) -> EgressTarget:
    return EgressTarget(url="http://ollama:11434/", host="ollama", ip=f"10.0.2.{i}", port=11434)


def test_local_pool_closes_evicted_clients_when_idle_or_on_their_last_release(monkeypatch):
    monkeypatch.setattr(local_models, "_MAX_POOLED_TARGETS", 2)
    ctx = shared_ssl_context()
    pool = local_models._LocalClientPool()
    held = pool.acquire(_target(1), ctx)
    held_twice = pool.acquire(_target(1), ctx)
    assert held_twice is held
    idle = pool.get(_target(2), ctx)
    pool.get(_target(3), ctx)  # pushes out target 1 (held) ...
    assert not held.is_closed
    pool.get(_target(4), ctx)  # ... and target 2 (idle): closed at once
    assert idle.is_closed
    assert len(pool._clients) == 2
    pool.release(held)
    assert not held.is_closed  # still held by the second request
    pool.release(held)
    assert held.is_closed and held not in pool._in_use
    # a client still in the pool stays open after its release
    kept = pool.acquire(_target(4), ctx)
    pool.release(kept)
    assert not kept.is_closed
    for client in pool._clients.values():
        client.close()


def test_buffered_local_call_releases_its_pooled_client(cookie_server):
    url = cookie_server.url + "/v1/chat/completions"
    local_model_client(purpose="model").post(url, json={"model": "m", "messages": MSG})
    assert not any(local_models._LOCAL_POOL._in_use.values())


@pytest.mark.asyncio
async def test_stream_pool_is_capped_and_closes_evicted_clients(monkeypatch):
    monkeypatch.setattr(local_stream, "_MAX_STREAM_TARGETS", 2)
    ctx = shared_ssl_context()
    pool = local_stream._StreamClientPool()
    held = await pool.acquire(_target(1), ctx)
    idle = await pool.acquire(_target(2), ctx)
    await pool.release(idle)
    await pool.acquire(_target(3), ctx)  # pushes out target 1 (held by a stream)
    assert not held.is_closed
    await pool.acquire(_target(4), ctx)  # pushes out target 2 (idle): closed at once
    assert idle.is_closed
    loop = asyncio.get_running_loop()
    assert len(pool._clients[loop]) == 2
    await pool.release(held)
    assert held.is_closed
    for client in list(pool._clients[loop].values()):
        await client.aclose()


# --------------------------------------------------------------------------- LOW: stream closed on audit failure


@pytest.fixture
def closed_responses(monkeypatch):
    closed: list[httpx.Response] = []
    real = httpx.Response.aclose

    async def recording(self):
        closed.append(self)
        await real(self)

    monkeypatch.setattr(httpx.Response, "aclose", recording)
    return closed


@pytest.mark.asyncio
async def test_stream_response_is_closed_when_the_audit_after_send_fails(cookie_server, monkeypatch, closed_responses):
    def failing_audit(self, host, **detail):
        if "status" in detail:
            raise RuntimeError("audit database down")

    monkeypatch.setattr(LocalModelClient, "_audit", failing_audit)
    with pytest.raises(RuntimeError, match="audit database down"):
        await open_local_stream(
            cookie_server.url + "/v1/chat/completions", {"model": "m", "stream": True},
            purpose="model", project_id="p", session_factory=None,
        )
    assert len(closed_responses) == 1 and closed_responses[0].is_closed
    assert not any(local_stream._STREAM_POOL._in_use.values())  # the pooled client was given back


@pytest.mark.asyncio
async def test_stream_response_is_closed_when_cancelled_during_the_audit(cookie_server, monkeypatch, closed_responses):
    entered = threading.Event()

    def slow_audit(self, host, **detail):
        if "status" in detail:
            entered.set()
            time.sleep(0.3)

    monkeypatch.setattr(LocalModelClient, "_audit", slow_audit)
    task = asyncio.create_task(
        open_local_stream(
            cookie_server.url + "/v1/chat/completions", {"model": "m", "stream": True},
            purpose="model", project_id="p", session_factory=None,
        )
    )
    await anyio.to_thread.run_sync(lambda: entered.wait(5))
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert len(closed_responses) == 1 and closed_responses[0].is_closed
    assert not any(local_stream._STREAM_POOL._in_use.values())


# --------------------------------------------------------------------------- MEDIUM: /ready and PostgreSQL


def test_postgres_engine_gets_keepalives_and_tcp_user_timeout_without_overriding_the_url(monkeypatch):
    import matrix_server.storage.db as db_mod

    seen = []
    monkeypatch.setattr(db_mod, "create_engine", lambda url, **kw: seen.append((url, kw)) or object())
    monkeypatch.setattr(db_mod, "install_idle_ping", lambda *_a, **_k: None)
    db_mod.make_engine("postgresql://u:p@db:5432/matrix")
    args = seen[0][1]["connect_args"]
    assert args == db_mod.POSTGRES_CONNECTION_DEFAULTS
    assert args["keepalives"] == 1 and args["keepalives_idle"] > 0 and args["keepalives_interval"] > 0
    assert args["keepalives_count"] > 0 and args["tcp_user_timeout"] > 0
    # dead-peer detection well under the OS default (minutes)
    assert args["keepalives_idle"] + args["keepalives_interval"] * args["keepalives_count"] <= 120
    db_mod.make_engine("postgresql://u:p@db/matrix?keepalives_idle=5&tcp_user_timeout=1000")
    args = seen[1][1]["connect_args"]
    assert "keepalives_idle" not in args and "tcp_user_timeout" not in args
    assert args["keepalives"] == 1 and args["connect_timeout"] == db_mod.POSTGRES_CONNECT_TIMEOUT_SECONDS
    every = "&".join(f"{k}={v}" for k, v in db_mod.POSTGRES_CONNECTION_DEFAULTS.items())
    db_mod.make_engine(f"postgresql://u:p@db/matrix?{every}")
    assert "connect_args" not in seen[2][1]


class _SlowSession:
    def __init__(self, release: threading.Event, statements: list[str]) -> None:
        self.release, self.statements = release, statements

    def execute(self, statement, *_a, **_k):
        self.statements.append(str(statement))
        self.release.wait(10)  # a database that stopped answering on an open connection

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def _ready_check_threads() -> int:
    return sum(1 for t in threading.enumerate() if t.name == "matrix-ready-db" and t.is_alive())


def test_ready_answers_503_within_its_deadline_when_the_database_hangs(tmp_path, monkeypatch):
    monkeypatch.setattr(app_mod, "READY_DATABASE_TIMEOUT_SECONDS", 0.3)
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path}/ready.db", span_store="memory"))
    release = threading.Event()
    statements: list[str] = []
    app.state.session_factory = lambda: _SlowSession(release, statements)
    client = TestClient(app)
    try:
        started = time.monotonic()
        resp = client.get("/ready")
        elapsed = time.monotonic() - started
        assert resp.status_code == 503
        assert resp.json() == {"status": "unavailable", "dependencies": {"database": "unavailable"}}
        assert elapsed < 2.0
        assert statements == ["SELECT 1"]  # no statement timeout on SQLite
        # stuck checks are bounded: once every slot is taken, /ready answers 503 without a new thread.
        # Counted by the checks' own thread name and by the statements sent, not by the process's thread total
        # or a wall-clock bound: the TestClient's and the threadpool's threads come and go on their own, which
        # made this test flaky on a loaded CI runner (H1 of ciclo 7, fixed in its R1).
        for _ in range(app_mod.READY_MAX_PENDING_DATABASE_CHECKS):
            client.get("/ready")
        checks_before = _ready_check_threads()
        statements_before = len(statements)
        assert checks_before == app_mod.READY_MAX_PENDING_DATABASE_CHECKS  # every slot holds a stuck check
        assert client.get("/ready").status_code == 503
        assert _ready_check_threads() == checks_before  # no new check thread
        assert len(statements) == statements_before  # and no new query
    finally:
        release.set()
    # the database answers again: ready once the stuck checks have given their slots back
    app.state.session_factory = app_mod.make_session_factory(app.state.db_engine)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        resp = client.get("/ready")
        if resp.status_code == 200:
            break
        time.sleep(0.05)
    assert resp.status_code == 200
    app.state.db_engine.dispose()


def test_ready_database_check_sets_a_statement_timeout_on_postgres():
    release = threading.Event()
    release.set()
    statements: list[str] = []
    check = app_mod._DatabaseCheck(
        lambda: _SlowSession(release, statements), "postgresql", threading.BoundedSemaphore(1)
    )
    check.start()
    assert check.wait(time.monotonic() + 5) is None
    assert statements == [
        f"SET LOCAL statement_timeout = {app_mod.READY_POSTGRES_STATEMENT_TIMEOUT_MS}",
        "SELECT 1",
    ]
    assert 0 < app_mod.READY_POSTGRES_STATEMENT_TIMEOUT_MS < app_mod.READY_DATABASE_TIMEOUT_SECONDS * 1000
