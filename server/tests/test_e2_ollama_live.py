"""E2 (AND-57): an experiment judged end to end by the real local model (ADR-018). Marker `engines`.

Skips with "Ollama not available" or "Ollama model not available" (`ollama_helpers.require_ollama`).
"""

from __future__ import annotations

import os

import pytest
from ollama_helpers import require_ollama
from test_experiments import _run, _variants, db_url, env  # noqa: F401  (db_url and env are fixtures)

from matrix_server.evals.providers import DEFAULT_LOCAL_JUDGE_MODEL

pytestmark = pytest.mark.engines


def test_real_experiment_carries_real_provenance(env, monkeypatch):  # noqa: F811
    model = (os.environ.get("MATRIX_JUDGE_MODEL") or "").strip() or DEFAULT_LOCAL_JUDGE_MODEL
    embed = (os.environ.get("MATRIX_LOCAL_EMBED_MODEL") or "").strip() or "all-minilm"
    require_ollama(monkeypatch, (model, embed))
    variants = _variants(prompts={"inline": {"template": "{{question}}", "type": "text"}}, models=("model-a",))
    body = _run(env, variants=variants, metrics=[{"type": "faithfulness"}])
    assert body["experiment"]["status"] == "done"
    assert body["experiment"]["judge_model"] == model and body["experiment"]["simulated"] is False
    for row in body["results"]:
        score = row["scores"]["faithfulness"]
        assert score["judge_kind"] == "llm" and score["simulated"] is False
        # A real run must measure: `None` would mean the real judge did not work (pré-auditoria, ciclo 4).
        assert not score.get("not_evaluated"), score["reason"]
        assert score["value"] is not None and 0.0 <= score["value"] <= 1.0, score
