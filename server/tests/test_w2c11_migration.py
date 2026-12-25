"""Tests for Alembic revision 0028 (`20261225_0028_ciclo11_w2.py`, W2): `gateway_requests.cache_similarity`.

`0027 -> 0028 -> 0027 -> 0028` with log rows written before the column: they stay with NULL, the downgrade logs how many
semantic hits lose their mark and keeps the rows, and the schema matches the models at head, on SQLite and on PostgreSQL
(when `MATRIX_TEST_DATABASE_URL` is set), and the offline SQL.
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


def _diff(eng: sa.Engine) -> list:
    with eng.connect() as conn:
        return compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)


def _seed_0027(conn: sa.Connection) -> None:
    conn.execute(sa.text("INSERT INTO projects (id, name, created_at) VALUES ('p1', 'p', CURRENT_TIMESTAMP)"))
    for i in (1, 2):
        conn.execute(
            sa.text(
                "INSERT INTO gateway_requests (id, project_id, ts, route, model, provider, status, latency_ms, "
                "input_tokens, output_tokens, cost_usd, cache_hit, simulated) VALUES (:id, 'p1', CURRENT_TIMESTAMP, "
                "'/chat', 'm', 'cache', 'CACHE_HIT', 1.0, 1, 1, 0.0, :hit, :sim)"
            ),
            {"id": f"r{i}", "hit": True, "sim": False},
        )


def _columns(eng: sa.Engine) -> set[str]:
    return {c["name"] for c in sa.inspect(eng).get_columns("gateway_requests")}


def _scores(eng: sa.Engine) -> list[tuple[str, float | None]]:
    with eng.connect() as conn:
        return [tuple(r) for r in conn.execute(sa.text("SELECT id, cache_similarity FROM gateway_requests ORDER BY id"))]


def _round_trip(url: str, caplog) -> None:
    cfg = alembic_cfg(url, ini=False)
    eng = make_engine(url)
    try:
        command.upgrade(cfg, "0027")
        with eng.begin() as conn:
            _seed_0027(conn)
        command.upgrade(cfg, "head")
        assert db_revision(eng) == HEAD
        assert _scores(eng) == [("r1", None), ("r2", None)]
        assert _diff(eng) == []
        with eng.begin() as conn:
            conn.execute(sa.text("UPDATE gateway_requests SET cache_similarity = 0.97 WHERE id = 'r2'"))
        with caplog.at_level(logging.WARNING, logger="alembic.runtime.migration"):
            command.downgrade(cfg, "0027")
        assert "gateway_requests (cache_similarity)=1" in caplog.text
        assert db_revision(eng) == "0027" and "cache_similarity" not in _columns(eng)
        with eng.connect() as conn:
            assert conn.execute(sa.text("SELECT count(*) FROM gateway_requests")).scalar_one() == 2
        command.upgrade(cfg, "head")
        assert _scores(eng) == [("r1", None), ("r2", None)]
        assert _diff(eng) == []
    finally:
        eng.dispose()


def test_0028_round_trip_with_rows_of_before_sqlite(tmp_path, caplog):
    _round_trip(f"sqlite:///{tmp_path / 'mig_0028.db'}", caplog)


@pytest.mark.skipif(not PG_URL, reason="MATRIX_TEST_DATABASE_URL not set")
def test_0028_round_trip_with_rows_of_before_postgres(caplog):
    with private_pg_schema("m28") as url:
        _round_trip(url, caplog)


def test_offline_sql_for_postgres_renders_every_statement():
    out = io.StringIO()
    cfg = alembic_cfg("postgresql+psycopg://u:p@127.0.0.1:1/x", ini=False)
    cfg.output_buffer = out
    with contextlib.redirect_stdout(out):
        command.upgrade(cfg, "0027:0028", sql=True)
        command.downgrade(cfg, "0028:0027", sql=True)
    sql = out.getvalue()
    assert "ALTER TABLE gateway_requests ADD COLUMN cache_similarity" in sql
    assert "ALTER TABLE gateway_requests DROP COLUMN cache_similarity" in sql
    assert "UPDATE alembic_version SET version_num='0028'" in sql
    assert "UPDATE alembic_version SET version_num='0027'" in sql
