"""D1 of ciclo 10 (AND-120) against the real local model: `qwen2.5:7b` and `all-minilm` on Ollama. Marker `engines`.

Skips with "Ollama not available" when the local model server does not answer, and with "Ollama model not
available" when the generator (`MATRIX_SYNTHETIC_MODEL`, default `qwen2.5:7b`) or the embedding model is missing
(`make llm-pull` pulls both). Three pairs, every evolution: about a dozen calls, under a minute on the Mac.
"""

from __future__ import annotations

import os

import pytest
from ollama_helpers import require_ollama
from test_d1c10_synthetic import DOC
from test_datasets_api import ADMIN, make_client

from matrix_server.evals.providers import DEFAULT_LOCAL_JUDGE_MODEL
from matrix_server.workers import runner

pytestmark = pytest.mark.engines

runner.load_handler_modules()


def test_real_local_generator_writes_a_critiqued_golden_dataset(tmp_path, monkeypatch):
    model = (os.environ.get("MATRIX_SYNTHETIC_MODEL") or "").strip() or DEFAULT_LOCAL_JUDGE_MODEL
    embed = (os.environ.get("MATRIX_LOCAL_EMBED_MODEL") or "").strip() or "all-minilm"
    require_ollama(monkeypatch, (model, embed))
    client = make_client(f"sqlite:///{tmp_path}/m.db")
    try:
        created = client.post("/api/v1/admin/projects", json={"name": "live"}, headers=ADMIN).json()
        auth = {"Authorization": f"Bearer {created['api_key']}"}
        body = {"source": {"type": "texts", "texts": DOC}, "num_samples": 3, "seed": 7, "chunk_chars": 400,
                "generator": {"provider": "ollama"}}
        dry = client.post("/api/v1/synthetic/jobs", json={**body, "dry_run": True}, headers=auth)
        assert dry.status_code == 200 and dry.json()["estimate"]["calls_max"] <= 13
        resp = client.post("/api/v1/synthetic/jobs", json=body, headers=auth)
        assert resp.status_code == 202, resp.text
        factory = client.app.state.session_factory
        while runner.run_once(factory, "live-worker"):
            pass
        out = client.get(f"/api/v1/synthetic/jobs/{resp.json()['id']}", headers=auth).json()
        print("synthetic live summary:", out["summary"], "error:", out["error"])
        # A real 7b model may drop pairs, but an easy, factual source must give at least one critiqued pair.
        assert out["status"] == "done", out["error"]
        assert out["simulated"] is False and out["generator_kind"] == "llm" and model in out["generator_model"]
        assert out["summary"]["kept"] >= 1 and out["summary"]["calls"]["embedding"] >= 1
        items = client.get(f"/api/v1/datasets/{out['output']['dataset_id']}/commits/{out['output']['commit_id']}"
                           "/items", headers=auth).json()["items"]
        assert items and all(it["metadata"]["synthetic"]["source_chunks"] for it in items)
        assert all(it["input"]["question"].strip() and it["expected_output"].strip() for it in items)
    finally:
        client.app.state.db_engine.dispose()
