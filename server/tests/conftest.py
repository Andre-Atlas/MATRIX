"""Shared pytest configuration (no global settings: each test builds its own `Settings`)."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _gateway_stats_cache_off(monkeypatch):
    """`GET /gateway/stats` caches for a few seconds in production (R-7); tests that log a request and
    read the stats right away need fresh numbers. The cache tests turn it back on explicitly."""
    monkeypatch.setenv("MATRIX_GATEWAY_STATS_TTL_S", "0")


@pytest.fixture(autouse=True)
def _vector_cache_off(monkeypatch):
    """`/vectors/projection` and `/vectors/drift` cache for seconds in production (S-4); tests that ingest
    traces and read again need fresh results. The cache tests turn it back on explicitly."""
    monkeypatch.setenv("MATRIX_VECTOR_CACHE_SECONDS", "0")


@pytest.fixture(autouse=True)
def _api_docs_on(monkeypatch):
    """`/docs` and `/openapi.json` are off by default (S-8); several tests read the OpenAPI schema. The
    exposure tests set `api_docs` explicitly."""
    monkeypatch.setenv("MATRIX_API_DOCS", "1")


# Modules that assert the offline (heuristic) judge is the default. `make verify-local` exports the live
# Ollama endpoint for the real-engine tests, which turns the default judge into an Ollama one (V1, ciclo 5).
_NEEDS_NO_AMBIENT_MODEL = frozenset({
    "test_d1_online_eval_stats", "test_e2_experiments_judge", "test_e2_online_judge",
    "test_e3_faithfulness_statements", "test_experiments", "test_j1_judge_calibration",
    "test_j3_judge_observability", "test_online_evals", "test_z1c5_experiment_audit",
})


@pytest.fixture(autouse=True)
def _no_ambient_local_model(request, monkeypatch):
    """Drop the machine's local model endpoint for the modules that test the heuristic default. Tests that
    want a local judge set the variables themselves, as they always did."""
    if request.module.__name__.rsplit(".", 1)[-1] in _NEEDS_NO_AMBIENT_MODEL:
        monkeypatch.delenv("MATRIX_LOCAL_MODEL_ENDPOINTS", raising=False)
        monkeypatch.delenv("MATRIX_LOCAL_LLM_URL", raising=False)
