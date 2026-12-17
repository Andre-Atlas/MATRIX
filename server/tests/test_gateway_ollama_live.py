"""L2 against the real local Ollama (ADR-016): chat, SSE streaming end to end, cancellation and
embeddings through the gateway. Needs Ollama with `qwen2.5:0.5b` and `all-minilm` on
`MATRIX_LOCAL_MODEL_ENDPOINTS` (default here `http://127.0.0.1:11434`); skipped otherwise."""

from __future__ import annotations

import json
import os
import socket
import threading
import time

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from ollama_helpers import require_ollama
from rbac_helpers import add_membership, make_user, session_token
from sqlalchemy import select

from matrix_server.app import create_app
from matrix_server.auth import Role, create_project
from matrix_server.config import Settings
from matrix_server.gateway.models import GatewayRequest

OLLAMA_URL = os.environ.get("MATRIX_TEST_OLLAMA_URL", "http://127.0.0.1:11434")
CHAT = "/api/v1/gateway/chat/completions"
MSG = [{"role": "user", "content": "Reply with one short word."}]


@pytest.fixture(autouse=True)
def _local_endpoints(monkeypatch):
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "MATRIX_GATEWAY_LOCAL_MODELS",
                 "MATRIX_LOCAL_CHAT_MODEL", "MATRIX_LOCAL_EMBED_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MATRIX_TEST_OLLAMA_URL", OLLAMA_URL)
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", OLLAMA_URL)
    monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", OLLAMA_URL)
    require_ollama(monkeypatch, models=("qwen2.5:0.5b", "all-minilm"))


def _app(tmp_path):
    application = create_app(Settings(database_url=f"sqlite:///{tmp_path}/live.db", span_store="memory"))
    factory = application.state.session_factory
    with factory() as db:
        project, _ = create_project(db, "live", with_key=False)
        db.commit()
        pid = project.id
    uid = make_user(factory)
    add_membership(factory, uid, pid, Role.MEMBER)
    headers = {"Authorization": f"Bearer {session_token(factory, uid)}", "X-Matrix-Project": pid}
    return application, pid, headers


def _rows(application, pid):
    with application.state.session_factory() as db:
        return db.scalars(select(GatewayRequest).where(GatewayRequest.project_id == pid).order_by(GatewayRequest.ts)).all()


def test_live_chat_is_real_and_not_simulated(tmp_path):
    application, pid, headers = _app(tmp_path)
    resp = TestClient(application).post(CHAT, headers=headers, json={"model": "local", "messages": MSG, "max_tokens": 8})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["choices"][0]["message"]["content"].strip()
    assert data["model"].startswith("qwen2.5")
    assert data["usage"]["prompt_tokens"] > 0 and data["usage"]["completion_tokens"] > 0
    assert data["x_matrix"]["simulated"] is False and resp.headers["x-matrix-simulated"] == "false"
    [row] = _rows(application, pid)
    assert row.provider == "ollama" and row.simulated is False and row.status == "DIRECT"


def test_live_stream_through_the_gateway(tmp_path):
    application, pid, headers = _app(tmp_path)
    resp = TestClient(application).post(
        CHAT, headers=headers, json={"model": "qwen2.5:0.5b", "stream": True, "messages": MSG, "max_tokens": 12}
    )
    assert resp.status_code == 200, resp.text
    events = [b[len("data: "):] for b in resp.text.split("\n\n") if b.strip()]
    assert events[-1] == "[DONE]"
    final = json.loads(events[-2])
    assert final["usage"]["completion_tokens"] > 0 and final["x_matrix"]["simulated"] is False
    assert final["x_matrix"]["usage_estimated"] is False  # Ollama sends usage when asked
    assert len(events) >= 4
    assert _rows(application, pid)[-1].status == "DIRECT"


def test_live_embeddings(tmp_path):
    application, _pid, headers = _app(tmp_path)
    resp = TestClient(application).post("/api/v1/gateway/embeddings", headers=headers,
                                         json={"model": "local", "input": ["hello", "world"]})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert len(data["data"]) == 2 and len(data["data"][0]["embedding"]) == 384  # all-minilm
    assert data["x_matrix"]["simulated"] is False


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def live_server(tmp_path):
    application, pid, headers = _app(tmp_path)
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(application, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    assert server.started
    yield application, pid, headers, f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


def test_live_end_to_end_sse_arrives_incrementally_and_cancels_cleanly(live_server):
    """Client -> uvicorn -> gateway -> Ollama: chunks arrive before the answer is complete, and
    closing the client connection ends the request as CANCELLED (no 50-token run to the end)."""
    application, pid, headers, base = live_server
    body = {"model": "local", "stream": True, "max_tokens": 200,
            "messages": [{"role": "user", "content": "Count from 1 to 100, one number per line."}]}
    with httpx.Client(base_url=base, trust_env=False, timeout=60) as client:
        # full stream: several data chunks, then usage and [DONE]
        with client.stream("POST", CHAT, headers=headers, json={**body, "max_tokens": 10}) as resp:
            assert resp.status_code == 200
            assert resp.headers["content-type"].startswith("text/event-stream")
            lines = [ln for ln in resp.iter_lines() if ln.startswith("data: ")]
        assert lines[-1] == "data: [DONE]" and len(lines) >= 4

        # cancellation: read two chunks, then drop the connection
        started = time.monotonic()
        with client.stream("POST", CHAT, headers=headers, json=body) as resp:
            got = 0
            for line in resp.iter_lines():
                if line.startswith("data: ") and line != "data: [DONE]":
                    got += 1
                    if got == 2:
                        break
        first_two = time.monotonic() - started
    assert got == 2

    deadline = time.time() + 30
    while time.time() < deadline:
        rows = _rows(application, pid)
        if len(rows) == 2:
            break
        time.sleep(0.2)
    rows = _rows(application, pid)
    assert [r.status for r in rows] == ["DIRECT", "CANCELLED"], [(r.status, r.output_tokens) for r in rows]
    assert rows[1].output_tokens < 200 and rows[1].simulated is False
    assert first_two < 60
