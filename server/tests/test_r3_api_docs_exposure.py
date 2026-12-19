"""R3 / audit S-8: `/docs`, `/redoc` and `/openapi.json` are configurable and off by default."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from matrix_server.app import create_app
from matrix_server.config import Settings

PATHS = ("/docs", "/redoc", "/openapi.json")


def _client(tmp_path, **kw) -> TestClient:
    return TestClient(create_app(Settings(database_url=f"sqlite:///{tmp_path}/d.db", span_store="memory", **kw)))


def test_default_setting_is_off(monkeypatch):
    monkeypatch.delenv("MATRIX_API_DOCS", raising=False)
    assert Settings().api_docs is False


@pytest.mark.parametrize("path", PATHS)
def test_off_hides_the_docs_but_not_the_api(tmp_path, path):
    client = _client(tmp_path, api_docs=False)
    assert client.get(path).status_code == 404
    assert client.get("/health").status_code == 200
    assert client.get("/api/v1/auth/me").status_code in (401, 403)  # routes are untouched


@pytest.mark.parametrize("path", PATHS)
def test_on_serves_the_docs(tmp_path, path):
    assert _client(tmp_path, api_docs=True).get(path).status_code == 200


def test_env_turns_it_on(tmp_path, monkeypatch):
    monkeypatch.setenv("MATRIX_API_DOCS", "1")
    assert Settings().api_docs is True
