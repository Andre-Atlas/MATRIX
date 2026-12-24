"""Tests for Alembic revision 0020 (`20261224_0020_ciclo10_n2.py`, N2): conversations and tool calls.

`0019 -> 0020 -> 0019 -> 0020` with rows created before the columns: existing rows get NULL, the counts the
downgrade logs (rows with a value), the rows kept, and the schema against the models at head, on SQLite and on
PostgreSQL (real Alembic chain, when `MATRIX_TEST_DATABASE_URL` is set), and the offline SQL.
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

COLUMNS = {
    "dataset_items": ("conversation", "expected_tool_calls"),
    "dataset_commit_items": ("conversation", "expected_tool_calls"),
    "experiment_results": ("tool_calls",),
}
SEED = (
    "INSERT INTO projects (id, name, created_at) VALUES ('p1', 'p', CURRENT_TIMESTAMP)",
    "INSERT INTO datasets (id, project_id, name, created_at) VALUES ('d1', 'p1', 'd', CURRENT_TIMESTAMP)",
    ("INSERT INTO dataset_items (id, dataset_id, project_id, input, context, media, metadata, created_at) "
    "VALUES ('{i}', 'd1', 'p1', '{{}}', '[]', '[]', '{{}}', CURRENT_TIMESTAMP)"),
    ("INSERT INTO dataset_commits (id, project_id, dataset_id, tree_hash, message, item_count, stats, created_at) "
    "VALUES ('c1', 'p1', 'd1', 'h', 'm', 2, '{{}}', CURRENT_TIMESTAMP)"),
    ("INSERT INTO dataset_commit_items (id, project_id, commit_id, item_key, content_hash, input, context, media, "
    "metadata, artifact_refs, created_at) "
    "VALUES ('{i}', 'p1', 'c1', '{i}', 'h', '{{}}', '[]', '[]', '{{}}', '[]', CURRENT_TIMESTAMP)"),
    ("INSERT INTO experiments (id, project_id, name, dataset_id, variants, metrics, status, created_at) "
    "VALUES ('e1', 'p1', 'e', 'd1', '[]', '[]', 'done', CURRENT_TIMESTAMP)"),
    ("INSERT INTO experiment_results (id, experiment_id, project_id, item_id, variant, scores, created_at) "
    "VALUES ('{i}', 'e1', 'p1', '{i}', 'v', '{{}}', CURRENT_TIMESTAMP)"),
)


def _diff(eng: sa.Engine) -> list:
    with eng.connect() as conn:
        return compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)


def _seed_0019(conn: sa.Connection) -> None:
    for sql in SEED:
        for i in ("r1", "r2") if "{i}" in sql else ("",):
            conn.exec_driver_sql(sql.format(i=i))


def _new_columns(eng: sa.Engine) -> set[tuple[str, str]]:
    found = {(t, c["name"]) for t in COLUMNS for c in sa.inspect(eng).get_columns(t)}
    return found & {(t, c) for t, columns in COLUMNS.items() for c in columns}


def _given(eng: sa.Engine) -> dict[str, int]:
    """Rows of each table, and how many have a value in a new column."""
    with eng.connect() as conn:
        return {t: conn.execute(sa.text(
            f"SELECT count(*) FROM {t} WHERE {' OR '.join(f'{c} IS NOT NULL' for c in columns)}")).scalar_one()
            for t, columns in COLUMNS.items()}


def _round_trip(url: str, caplog) -> None:
    cfg = alembic_cfg(url, ini=False)
    eng = make_engine(url)
    everything = {(t, c) for t, columns in COLUMNS.items() for c in columns}
    try:
        command.upgrade(cfg, "0019")
        with eng.begin() as conn:
            _seed_0019(conn)
        command.upgrade(cfg, "head")
        assert db_revision(eng) == HEAD
        assert _new_columns(eng) == everything and set(_given(eng).values()) == {0}
        assert _diff(eng) == []
        with eng.begin() as conn:
            for table, columns in COLUMNS.items():
                conn.exec_driver_sql(f"UPDATE {table} SET {columns[-1]} = '[]' WHERE id = 'r2'")
        with caplog.at_level(logging.WARNING, logger="alembic.runtime.migration"):
            command.downgrade(cfg, "0019")
        for table, columns in COLUMNS.items():
            assert f"{table} ({', '.join(columns)})=1" in caplog.text
        assert db_revision(eng) == "0019" and _new_columns(eng) == set()
        with eng.connect() as conn:
            for table in COLUMNS:
                assert conn.execute(sa.text(f"SELECT count(*) FROM {table}")).scalar_one() == 2
        command.upgrade(cfg, "head")
        assert _new_columns(eng) == everything and set(_given(eng).values()) == {0}
        assert _diff(eng) == []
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
    for table, columns in COLUMNS.items():
        for column in columns:
            assert f"ALTER TABLE {table} ADD COLUMN {column} JSON;" in sql
            assert f"ALTER TABLE {table} DROP COLUMN {column}" in sql
    assert "UPDATE alembic_version SET version_num='0020'" in sql
    assert "UPDATE alembic_version SET version_num='0019'" in sql
