"""Tests for Alembic revision 0019 (`20261220_0019_ciclo10_x1.py`, X1): `gateway_virtual_keys.trace_mode`.

`0018 -> 0019 -> 0018 -> 0019` with keys created before the column: existing keys get `full`, the count the
downgrade logs (keys whose mode is not the default), the keys kept, and the schema against the models at head, on
SQLite and on PostgreSQL (real Alembic chain, when `MATRIX_TEST_DATABASE_URL` is set), and the offline SQL.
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


def _seed_0018(conn: sa.Connection) -> None:
    conn.execute(sa.text("INSERT INTO projects (id, name, created_at) VALUES ('p1', 'p', CURRENT_TIMESTAMP)"))
    for i in (1, 2):
        conn.execute(
            sa.text(
                "INSERT INTO gateway_virtual_keys (id, project_id, name, prefix, key_hash, created_at) "
                "VALUES (:id, 'p1', 'k', :prefix, :hash, CURRENT_TIMESTAMP)"
            ),
            {"id": f"k{i}", "prefix": f"0000000{i}", "hash": str(i) * 64},
        )


def _columns(eng: sa.Engine) -> set[str]:
    return {c["name"] for c in sa.inspect(eng).get_columns("gateway_virtual_keys")}


def _modes(eng: sa.Engine) -> list[tuple[str, str]]:
    with eng.connect() as conn:
        return [tuple(r) for r in conn.execute(sa.text("SELECT id, trace_mode FROM gateway_virtual_keys ORDER BY id"))]


def _round_trip(url: str, caplog) -> None:
    cfg = alembic_cfg(url, ini=False)
    eng = make_engine(url)
    try:
        command.upgrade(cfg, "0018")
        with eng.begin() as conn:
            _seed_0018(conn)
        command.upgrade(cfg, "head")
        assert db_revision(eng) == HEAD
        assert _modes(eng) == [("k1", "full"), ("k2", "full")]
        assert _diff(eng) == []
        with eng.begin() as conn:
            conn.execute(sa.text("UPDATE gateway_virtual_keys SET trace_mode = 'off' WHERE id = 'k2'"))
        with caplog.at_level(logging.WARNING, logger="alembic.runtime.migration"):
            command.downgrade(cfg, "0018")
        assert "gateway_virtual_keys (trace_mode not full)=1" in caplog.text
        assert db_revision(eng) == "0018" and "trace_mode" not in _columns(eng)
        with eng.connect() as conn:
            assert conn.execute(sa.text("SELECT count(*) FROM gateway_virtual_keys")).scalar_one() == 2
        command.upgrade(cfg, "head")
        assert _modes(eng) == [("k1", "full"), ("k2", "full")]
        assert _diff(eng) == []
    finally:
        eng.dispose()


def test_0019_round_trip_with_0018_data_sqlite(tmp_path, caplog):
    _round_trip(f"sqlite:///{tmp_path / 'mig_0019.db'}", caplog)


@pytest.mark.skipif(not PG_URL, reason="MATRIX_TEST_DATABASE_URL not set")
def test_0019_round_trip_with_0018_data_postgres(caplog):
    with private_pg_schema("m19") as url:
        _round_trip(url, caplog)


def test_offline_sql_for_postgres_renders_every_statement():
    out = io.StringIO()
    cfg = alembic_cfg("postgresql+psycopg://u:p@127.0.0.1:1/x", ini=False)
    cfg.output_buffer = out
    with contextlib.redirect_stdout(out):
        command.upgrade(cfg, "0018:0019", sql=True)
        command.downgrade(cfg, "0019:0018", sql=True)
    sql = out.getvalue()
    assert "ALTER TABLE gateway_virtual_keys ADD COLUMN trace_mode VARCHAR(16) DEFAULT 'full' NOT NULL" in sql
    assert "ALTER TABLE gateway_virtual_keys DROP COLUMN trace_mode" in sql
    assert "UPDATE alembic_version SET version_num='0019'" in sql
    assert "UPDATE alembic_version SET version_num='0018'" in sql
