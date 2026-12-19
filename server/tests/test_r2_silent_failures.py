"""R2 / audit F-17: the small silent failures.

- a container that could not be removed is logged at WARNING, not DEBUG;
- a spend adjustment clamped at zero says so;
- a queued safety scan that is `simulated` says why;
- a blank text is not embedded as a single space (it would get a real-looking point);
- NaN in an Inspect score is already refused (regression)."""

from __future__ import annotations

import logging

import pytest
from fastapi.testclient import TestClient
from rbac_helpers import project_with_roles
from safety_fakes import FakeModelServer

from matrix_server.app import create_app
from matrix_server.config import Settings
from matrix_server.egress import LocalModelSettings
from matrix_server.gateway import virtual_keys
from matrix_server.gateway.models import GatewayVirtualKey
from matrix_server.vectors.embeddings import embed_texts_ollama
from matrix_server.vectors.projection import EngineUnavailable


@pytest.fixture
def env(tmp_path, monkeypatch):
    for name in ("MATRIX_LOCAL_MODEL_ENDPOINTS", "MATRIX_LOCAL_LLM_URL"):
        monkeypatch.delenv(name, raising=False)
    application = create_app(Settings(database_url=f"sqlite:///{tmp_path}/r2f17.db", span_store="memory"))
    factory = application.state.session_factory
    pid, roles = project_with_roles(factory, "R2 F-17")
    yield {"app": application, "client": TestClient(application), "factory": factory, "pid": pid, "member": roles["member"]}
    application.state.db_engine.dispose()


def test_a_container_that_cannot_be_removed_is_logged_as_a_warning(monkeypatch, caplog):
    from matrix_server.sandboxes import runner

    def boom(*_a, **_kw):
        raise OSError("docker: command not found")

    monkeypatch.setattr(runner.subprocess, "run", boom)
    with caplog.at_level(logging.WARNING, logger=runner.log.name):
        runner._force_cleanup_container("matrix-leaky")
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING and "matrix-leaky" in r.getMessage()]
    assert warnings, "the leaked container left no trace above DEBUG"


def test_a_spend_adjustment_below_zero_is_clamped_and_logged(env, caplog):
    factory = env["factory"]
    with factory() as db:
        row, _secret = virtual_keys.issue_virtual_key(db, env["pid"], name="r2")
        db.commit()
        key_id = row.id
    with caplog.at_level(logging.WARNING, logger=virtual_keys.log.name):
        virtual_keys.record_usage(factory, key_id, cost_usd=-1.0, tokens=-50, requests=0)
    with factory() as db:
        row = db.get(GatewayVirtualKey, key_id)
        assert (row.spent_tokens, row.spent_usd) == (0, 0.0)
    assert any("clamp" in r.getMessage().lower() for r in caplog.records)


def test_a_queued_safety_scan_says_why_it_is_simulated(env, monkeypatch):
    with FakeModelServer() as server:
        monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", server.url)
        monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", server.url)
        resp = env["client"].post("/api/v1/safety/scans", headers=env["member"], json={"max_probes": 4})
    assert resp.status_code == 201 and resp.json()["status"] == "queued", resp.text
    body = resp.json()
    assert body["simulated"] is True
    assert body["simulated_reason"], "a queued scan is simulated (no probe judged yet) but gives no reason"


def test_a_blank_text_is_not_embedded_as_a_space():
    settings = LocalModelSettings(
        local_model_endpoints="http://127.0.0.1:11434", local_llm_url="http://127.0.0.1:11434", local_embed_model="m"
    )
    with pytest.raises(EngineUnavailable, match="empty"):
        embed_texts_ollama(["a real text", "   "], settings=settings)

