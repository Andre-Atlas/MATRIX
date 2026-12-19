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
