"""Migration of D1 of the ciclo 11: the `drift_reports` table.

Previous revision -> this one -> back -> head, with data on both sides, on SQLite and on PostgreSQL (real Alembic
chain, when `MATRIX_TEST_DATABASE_URL` is set): the table and its index, the count the downgrade logs, what existed
before kept, the schema against the models at head, and the offline SQL.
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

REVISION, PREVIOUS = "0022", "0021"
TABLE = "drift_reports"
INDEX = "ix_drift_reports_project_created"


def _diff(eng: sa.Engine) -> list:
    with eng.connect() as conn:
        return compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)


def _has_table(eng: sa.Engine) -> bool:
    return TABLE in sa.inspect(eng).get_table_names()


def _round_trip(url: str, caplog) -> None:
    cfg = alembic_cfg(url, ini=False)
    eng = make_engine(url)
    try:
        command.upgrade(cfg, PREVIOUS)
        assert not _has_table(eng)
        with eng.begin() as conn:
            conn.execute(sa.text("INSERT INTO projects (id, name, created_at) VALUES ('p1', 'p', CURRENT_TIMESTAMP)"))
        command.upgrade(cfg, REVISION)
        assert db_revision(eng) == REVISION
        assert [i["column_names"] for i in sa.inspect(eng).get_indexes(TABLE) if i["name"] == INDEX] == [
            ["project_id", "created_at"]
        ]
        with eng.begin() as conn:
            conn.execute(sa.text(
                "INSERT INTO drift_reports (id, project_id, name, config, status, created_at) "
                "VALUES ('r1', 'p1', 'r', '{}', 'queued', CURRENT_TIMESTAMP)"
            ))
        with caplog.at_level(logging.WARNING, logger="alembic.runtime.migration"):
            command.downgrade(cfg, PREVIOUS)
        assert "drift_reports=1" in caplog.text
        assert db_revision(eng) == PREVIOUS and not _has_table(eng)
        with eng.connect() as conn:
            assert conn.execute(sa.text("SELECT id FROM projects")).scalars().all() == ["p1"]
        command.upgrade(cfg, "head")
        assert db_revision(eng) == HEAD
        assert _diff(eng) == []
    finally:
        eng.dispose()


def test_round_trip_sqlite(tmp_path, caplog):
    _round_trip(f"sqlite:///{tmp_path / 'mig.db'}", caplog)


@pytest.mark.skipif(not PG_URL, reason="MATRIX_TEST_DATABASE_URL not set")
def test_round_trip_postgres(caplog):
    with private_pg_schema("mc11d1") as url:
        _round_trip(url, caplog)


def test_offline_sql_for_postgres_renders_every_statement():
    out = io.StringIO()
    cfg = alembic_cfg("postgresql+psycopg://u:p@127.0.0.1:1/x", ini=False)
    cfg.output_buffer = out
    with contextlib.redirect_stdout(out):
        command.upgrade(cfg, f"{PREVIOUS}:{REVISION}", sql=True)
        command.downgrade(cfg, f"{REVISION}:{PREVIOUS}", sql=True)
    sql = out.getvalue()
    assert f"CREATE TABLE {TABLE}" in sql and f"DROP TABLE {TABLE}" in sql
    assert f"CREATE INDEX {INDEX}" in sql
    assert f"UPDATE alembic_version SET version_num='{REVISION}'" in sql
    assert f"UPDATE alembic_version SET version_num='{PREVIOUS}'" in sql
