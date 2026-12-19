"""R5 / audit T-5: the local model degrades (cut stream, empty answer, no choices, bad JSON) and the
gateway must not hand that over as a normal, billed success. Uses the shared `FakeLocalModelServer`."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from gateway_fakes import FakeLocalModelServer
from rbac_helpers import add_membership, make_user, session_token
from sqlalchemy import select

from matrix_server.app import create_app
from matrix_server.auth import Role, create_project
from matrix_server.config import Settings
from matrix_server.gateway.models import GatewayRequest

CHAT = "/api/v1/gateway/chat/completions"
MSG = [{"role": "user", "content": "hi"}]


@pytest.fixture
def env(monkeypatch, tmp_path):
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "MATRIX_LOCAL_CHAT_MODEL", "MATRIX_LOCAL_EMBED_MODEL"):
        monkeypatch.delenv(name, raising=False)
    with FakeLocalModelServer() as srv:
        monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", srv.url)
        monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", srv.url)
        monkeypatch.setenv("MATRIX_GATEWAY_LOCAL_MODELS", "truncated,empty,nochoices,badjson")
        application = create_app(Settings(database_url=f"sqlite:///{tmp_path}/r5.db", span_store="memory"))
        factory = application.state.session_factory
        with factory() as db:
            project, _ = create_project(db, "R5", with_key=False)
            db.commit()
            pid = project.id
        uid = make_user(factory)
        add_membership(factory, uid, pid, Role.MEMBER)
        headers = {"Authorization": f"Bearer {session_token(factory, uid)}", "X-Matrix-Project": pid}
        yield application, TestClient(application), pid, headers
        application.state.db_engine.dispose()


def _rows(application, pid, *, attempts=False):
    """The request rows; with `attempts=True`, the failed cascade attempt rows (`ATTEMPT_ERROR`, M1)."""
    status = GatewayRequest.status == "ATTEMPT_ERROR"
    with application.state.session_factory() as db:
        q = select(GatewayRequest).where(GatewayRequest.project_id == pid, status if attempts else ~status)
        return db.scalars(q).all()


def _ask(client, headers, model, *, stream):
    return client.post(CHAT, headers=headers, json={"model": f"ollama/{model}", "stream": stream, "messages": MSG})


def _error_event(text: str) -> dict | None:
    for block in text.split("\n\n"):
        if block.startswith("data: {"):
            obj = json.loads(block[len("data: "):])
            if "error" in obj:
                return obj["error"]
    return None


def test_buffered_invalid_json_from_the_local_model_is_a_logged_503(env):
    application, client, pid, headers = env
    resp = _ask(client, headers, "badjson", stream=False)
    assert resp.status_code == 503 and "invalid JSON" in resp.text
    [row] = _rows(application, pid)
    assert row.status == "ERROR" and row.output_tokens == 0
    [attempt] = _rows(application, pid, attempts=True)  # the failed local call, counted for ollama
    assert attempt.provider == "ollama" and attempt.output_tokens == 0 and attempt.cost_usd == 0.0


def test_stream_with_a_chunk_that_is_not_json_ends_in_an_error_event_and_an_error_log(env):
    application, client, pid, headers = env
    resp = _ask(client, headers, "badjson", stream=True)
    assert resp.status_code == 200  # headers are out before the first byte
    err = _error_event(resp.text)
    assert err is not None and err["code"] == "upstream_stream_error"
    assert "[DONE]" not in resp.text
    [row] = _rows(application, pid)
    assert row.status == "ERROR" and row.output_tokens == 0


def test_stream_cut_before_done_is_an_upstream_stream_error_not_a_success(env):
    application, client, pid, headers = env
    resp = _ask(client, headers, "truncated", stream=True)
    err = _error_event(resp.text)
    assert err is not None and err["code"] == "upstream_stream_error"
    assert "[DONE]" not in resp.text
    [row] = _rows(application, pid)
    assert row.status == "ERROR"


@pytest.mark.parametrize("model", ["empty", "nochoices"])
@pytest.mark.parametrize("stream", [False, True])
def test_empty_local_answer_is_not_a_billed_direct_success(env, model, stream):
    application, client, pid, headers = env
    resp = _ask(client, headers, model, stream=stream)
    [row] = _rows(application, pid)
    assert resp.status_code != 200 or row.status != "DIRECT"
