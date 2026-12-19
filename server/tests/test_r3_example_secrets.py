"""R3 / audit S-6: the example password of deploy/.env.example is reported at start-up, never printed."""

from __future__ import annotations

import logging

from fastapi.testclient import TestClient

from matrix_server.app import create_app
from matrix_server.config import Settings, example_secret_warnings

PG = "postgresql+psycopg://matrix:{pw}@postgres:5432/matrix"
CH = "http://default:{pw}@clickhouse:8123"


def test_example_passwords_are_reported_by_name_without_the_value():
    s = Settings(
        database_url=PG.format(pw="change-me"),
        clickhouse_url=CH.format(pw="change-me"),
        admin_token="change-me",
        secret_key="change-me",
    )
    warnings = example_secret_warnings(s)
    assert len(warnings) == 4
    joined = " ".join(warnings)
    for name in ("MATRIX_DATABASE_URL", "MATRIX_CLICKHOUSE_URL", "MATRIX_ADMIN_TOKEN", "MATRIX_SECRET_KEY"):
        assert name in joined
    assert "change-me" not in joined and "@" not in joined


def test_real_looking_values_and_unset_values_are_quiet():
    s = Settings(database_url=PG.format(pw="a1b2c3d4"), clickhouse_url=CH.format(pw="e5f6a7b8"), admin_token=None)
    assert example_secret_warnings(s) == []
    assert example_secret_warnings(Settings(database_url="sqlite:///./x.db")) == []


def test_create_app_logs_the_warning(tmp_path, caplog):
    s = Settings(database_url=f"sqlite:///{tmp_path}/a.db", span_store="memory", admin_token="change-me")
    with caplog.at_level(logging.WARNING, logger="matrix_server.app"):
        TestClient(create_app(s))
    assert any("MATRIX_ADMIN_TOKEN" in r.getMessage() for r in caplog.records)
    assert not any("change-me" in r.getMessage() for r in caplog.records)
