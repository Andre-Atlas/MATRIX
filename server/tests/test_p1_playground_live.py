"""P1 (ciclo 10, AND-122) against the real local Ollama: the playground runs one request on two local models
side by side, through the gateway, with real output, tokens, latency and TTFT. Needs Ollama with
`qwen2.5:0.5b` on `MATRIX_LOCAL_MODEL_ENDPOINTS` (default here `http://127.0.0.1:11434`); skipped otherwise.
The proof on the MacBook (qwen2.5:7b and a served `@champion`, Metal) is in the V1 of ciclo 10 (AND-128)."""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient
from ollama_helpers import require_ollama
from rbac_helpers import project_with_roles

from matrix_server.app import create_app
from matrix_server.config import Settings

pytestmark = pytest.mark.engines

OLLAMA_URL = os.environ.get("MATRIX_TEST_OLLAMA_URL", "http://127.0.0.1:11434")
MODEL = "qwen2.5:0.5b"


@pytest.fixture(autouse=True)
def _local_endpoints(monkeypatch):
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "MATRIX_LOCAL_CHAT_MODEL", "MATRIX_LOCAL_EMBED_MODEL",
                 "MATRIX_PLAYGROUND_MAX_PARALLEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MATRIX_TEST_OLLAMA_URL", OLLAMA_URL)
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", OLLAMA_URL)
    monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", OLLAMA_URL)
    monkeypatch.setenv("MATRIX_GATEWAY_LOCAL_MODELS", MODEL)
    require_ollama(monkeypatch, models=(MODEL,))


def test_live_two_local_models_side_by_side(tmp_path):
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path}/live.db", span_store="memory"))
    try:
        _pid, roles = project_with_roles(app.state.session_factory, "live")
        resp = TestClient(app).post("/api/v1/playground/runs", headers=roles["member"], json={
            "messages": [{"role": "user", "content": "Reply with one short word."}],
            "models": [{"model": MODEL, "label": "tag"}, {"model": f"ollama/{MODEL}", "label": "prefixed"}],
            "max_tokens": 16,
            "temperature": 0,
        })
        assert resp.status_code == 201, resp.text
        for result in resp.json()["results"]:
            assert result["status"] == "ok", result
            assert result["provider"] == "ollama" and result["simulated"] is False
            assert result["output"].strip()
            assert result["completion_tokens"] > 0
            assert result["ttft_ms"] is not None and 0 < result["ttft_ms"] <= result["latency_ms"]
    finally:
        app.state.db_engine.dispose()
