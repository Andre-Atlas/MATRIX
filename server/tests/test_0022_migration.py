"""Tests for Alembic revision 0022 (`20261224_0022_ciclo11_g1.py`, G1): `gateway_routes` and the route columns of
`gateway_requests`.

`0021 -> 0022 -> 0021 -> 0022` with a log row written before the columns: the row survives both ways, the downgrade
logs what it drops, and the schema matches the models at head, on SQLite and on PostgreSQL (real Alembic chain, when
`MATRIX_TEST_DATABASE_URL` is set), and the offline SQL.
"""

from __future__ import annotations

import contextlib
import io
import logging

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from migration_helpers import HEAD, PG_URL, alembic_cfg, db_revision, private_pg_schema

from matrix_server.storage import models  # noqa: F401 - register every table on Base.metadata
from matrix_server.storage.db import Base, make_engine

NEW_COLUMNS = {"ttft_ms", "route_name", "route_arm", "trace_id"}
INDEX = "ix_gateway_requests_project_route_ts"


def _diff(eng: sa.Engine) -> list:
    with eng.connect() as conn:
        return compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)


def _exec(eng: sa.Engine, *statements: str) -> None:
    with eng.begin() as conn:
        for statement in statements:
            conn.execute(sa.text(statement))


def _request(rid: str, extra_columns: str = "", extra_values: str = "") -> str:
    return (
        "INSERT INTO gateway_requests (id, project_id, ts, route, model, provider, status, latency_ms, input_tokens, "
        f"output_tokens, cost_usd, cache_hit, simulated{extra_columns}) VALUES ('{rid}', 'p1', CURRENT_TIMESTAMP, '/r', "
        f"'m', 'ollama', 'DIRECT', 1.5, 1, 1, 0, false, false{extra_values})"
    )


def _columns(eng: sa.Engine) -> set[str]:
    return {c["name"] for c in sa.inspect(eng).get_columns("gateway_requests")}


def _indexes(eng: sa.Engine) -> set[str | None]:
    return {i["name"] for i in sa.inspect(eng).get_indexes("gateway_requests")}


def _round_trip(url: str, caplog) -> None:
    cfg = alembic_cfg(url, ini=False)
    eng = make_engine(url)
    try:
        command.upgrade(cfg, "0021")
        before = (_columns(eng), _indexes(eng))
        _exec(eng, "INSERT INTO projects (id, name, created_at) VALUES ('p1', 'p', CURRENT_TIMESTAMP)", _request("old"))
        command.upgrade(cfg, "0022")
        assert _columns(eng) - before[0] == NEW_COLUMNS and INDEX in _indexes(eng)
        _exec(
            eng,
            _request("new", ", route_name, route_arm, trace_id, ttft_ms", ", 'chat', 'a', 't1', 3.5"),
            "INSERT INTO gateway_routes (id, project_id, name, arms, created_at, updated_at) "
            "VALUES ('r1', 'p1', 'chat', '[]', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
        )
        with caplog.at_level(logging.WARNING, logger="alembic.runtime.migration"):
            command.downgrade(cfg, "0021")
        assert "gateway_routes=1" in caplog.text and "gateway_requests (route_name)=1" in caplog.text
        assert db_revision(eng) == "0021" and "gateway_routes" not in sa.inspect(eng).get_table_names()
        assert (_columns(eng), _indexes(eng)) == before
        command.upgrade(cfg, "head")
        assert db_revision(eng) == HEAD and _diff(eng) == []
        with eng.connect() as conn:
            rows = conn.execute(sa.text("SELECT id, latency_ms, route_name FROM gateway_requests ORDER BY id")).all()
        assert [tuple(r) for r in rows] == [("new", 1.5, None), ("old", 1.5, None)]
    finally:
        eng.dispose()


def test_0022_round_trip_with_0021_data_sqlite(tmp_path, caplog):
    _round_trip(f"sqlite:///{tmp_path / 'mig_0022.db'}", caplog)


@pytest.mark.skipif(not PG_URL, reason="MATRIX_TEST_DATABASE_URL not set")
def test_0022_round_trip_with_0021_data_postgres(caplog):
    with private_pg_schema("m22") as url:
        _round_trip(url, caplog)


def test_offline_sql_for_postgres_renders_every_statement():
    out = io.StringIO()
    cfg = alembic_cfg("postgresql+psycopg://u:p@127.0.0.1:1/x", ini=False)
    cfg.output_buffer = out
    with contextlib.redirect_stdout(out):
        command.upgrade(cfg, "0021:0022", sql=True)
        command.downgrade(cfg, "0022:0021", sql=True)
    sql = out.getvalue()
    assert "CREATE TABLE gateway_routes" in sql and "DROP TABLE gateway_routes" in sql
    for column in NEW_COLUMNS:
        assert f"ALTER TABLE gateway_requests ADD COLUMN {column} " in sql
        assert f"ALTER TABLE gateway_requests DROP COLUMN {column}" in sql
    assert f"CREATE INDEX {INDEX} ON gateway_requests (project_id, route_name, ts) WHERE route_name IS NOT NULL" in sql
