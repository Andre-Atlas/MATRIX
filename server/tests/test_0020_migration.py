"""Tests for Alembic revision 0020 (`20261220_0020_ciclo10_p1.py`, P1): the playground runs table.

`0019 -> 0020 -> 0019 -> 0020` with a dataset item from 0019 and a run: the table and its indexes, the count the
downgrade logs, the dataset item kept, and the schema against the models at head, on SQLite and on PostgreSQL
(real Alembic chain, when `MATRIX_TEST_DATABASE_URL` is set), and the offline SQL.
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

TABLE = "playground_runs"
INDEXES = {"ix_playground_runs_project_created", "ix_playground_runs_project_span"}


def _diff(eng: sa.Engine) -> list:
    with eng.connect() as conn:
        return compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)


def _seed_0019(conn: sa.Connection) -> None:
    conn.execute(sa.text("INSERT INTO projects (id, name, created_at) VALUES ('p1', 'p', CURRENT_TIMESTAMP)"))
    conn.execute(sa.text("INSERT INTO datasets (id, project_id, name, created_at) VALUES ('d1', 'p1', 'g', "
                         "CURRENT_TIMESTAMP)"))
    conn.execute(sa.text(
        "INSERT INTO dataset_items (id, dataset_id, project_id, input, context, media, metadata, source_span_id, "
        "created_at) VALUES ('i1', 'd1', 'p1', '{}', '[]', '[]', '{\"playground_run_id\": \"r1\"}', 's1', "
        "CURRENT_TIMESTAMP)"
    ))


def _seed_0020(conn: sa.Connection) -> None:
    conn.execute(sa.text(
        "INSERT INTO playground_runs (id, project_id, source_kind, source_trace_id, source_span_id, messages, "
        "variables, params, results, created_at) VALUES ('r1', 'p1', 'span', 't1', 's1', '[]', '{}', '{}', '[]', "
        "CURRENT_TIMESTAMP)"
    ))


def _has_table(eng: sa.Engine) -> bool:
    return TABLE in sa.inspect(eng).get_table_names()


def _assert_upgraded(eng: sa.Engine) -> None:
    assert db_revision(eng) >= "0020"
    assert _has_table(eng)
    assert {ix["name"] for ix in sa.inspect(eng).get_indexes(TABLE)} >= INDEXES
    if db_revision(eng) == HEAD:
        assert _diff(eng) == []


def _round_trip(url: str, caplog) -> None:
    cfg = alembic_cfg(url, ini=False)
    eng = make_engine(url)
    try:
        command.upgrade(cfg, "0019")
        with eng.begin() as conn:
            _seed_0019(conn)
        command.upgrade(cfg, "head")
        _assert_upgraded(eng)
        command.downgrade(cfg, "0020")
        with eng.begin() as conn:
            _seed_0020(conn)
        with caplog.at_level(logging.WARNING, logger="alembic.runtime.migration"):
            command.downgrade(cfg, "0019")
        assert "playground_runs=1" in caplog.text
        assert db_revision(eng) == "0019"
        assert not _has_table(eng)
        with eng.connect() as conn:
            assert conn.execute(sa.text("SELECT id FROM dataset_items")).scalars().all() == ["i1"]
        command.upgrade(cfg, "head")
        _assert_upgraded(eng)
        with eng.connect() as conn:
            assert conn.execute(sa.text("SELECT count(*) FROM playground_runs")).scalar_one() == 0
    finally:
        eng.dispose()


def test_0020_round_trip_with_0019_data_sqlite(tmp_path, caplog):
    _round_trip(f"sqlite:///{tmp_path / 'mig_0020.db'}", caplog)


@pytest.mark.skipif(not PG_URL, reason="MATRIX_TEST_DATABASE_URL not set")
def test_0020_round_trip_with_0019_data_postgres(caplog):
    with private_pg_schema("m20") as url:
        _round_trip(url, caplog)


def test_offline_sql_for_postgres_renders_every_statement():
    out = io.StringIO()
    cfg = alembic_cfg("postgresql+psycopg://u:p@127.0.0.1:1/x", ini=False)
    cfg.output_buffer = out
    with contextlib.redirect_stdout(out):
        command.upgrade(cfg, "0019:0020", sql=True)
        command.downgrade(cfg, "0020:0019", sql=True)
    sql = out.getvalue()
    assert f"CREATE TABLE {TABLE}" in sql
    assert f"DROP TABLE {TABLE}" in sql
    assert "CREATE INDEX ix_playground_runs_project_created ON playground_runs (project_id, created_at)" in sql
    assert ("CREATE INDEX ix_playground_runs_project_span ON playground_runs "
            "(project_id, source_trace_id, source_span_id)") in sql
    assert "UPDATE alembic_version SET version_num='0020'" in sql
    assert "UPDATE alembic_version SET version_num='0019'" in sql
