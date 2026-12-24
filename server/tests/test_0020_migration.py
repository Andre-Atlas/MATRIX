"""Tests for Alembic revision 0020 (`20261220_0020_ciclo10_d1.py`, D1): the `synthetic_jobs` table.

`0019 -> 0020 -> 0019 -> 0020` with a dataset from 0019 and a synthetic job: the table and its index, the count the
downgrade logs, the dataset kept, and the schema against the models at head, on SQLite and on PostgreSQL (real
Alembic chain, when `MATRIX_TEST_DATABASE_URL` is set), and the offline SQL.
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

TABLE = "synthetic_jobs"
INDEX = "ix_synthetic_jobs_project_created"


def _diff(eng: sa.Engine) -> list:
    with eng.connect() as conn:
        return compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)


def _seed_0019(conn: sa.Connection) -> None:
    conn.execute(sa.text("INSERT INTO projects (id, name, created_at) VALUES ('p1', 'p', CURRENT_TIMESTAMP)"))
    conn.execute(sa.text("INSERT INTO datasets (id, project_id, name, created_at) VALUES ('d1', 'p1', 'g', "
                         "CURRENT_TIMESTAMP)"))


def _seed_0020(conn: sa.Connection) -> None:
    conn.execute(sa.text(
        "INSERT INTO synthetic_jobs (id, project_id, name, status, source, params, estimate, output_dataset_id, "
        "created_at) VALUES ('s1', 'p1', 's', 'done', '{\"type\": \"texts\", \"texts\": [\"t\"]}', "
        "'{\"seed\": 1}', '{}', 'd1', CURRENT_TIMESTAMP)"
    ))


def _has_table(eng: sa.Engine) -> bool:
    return TABLE in sa.inspect(eng).get_table_names()


def _assert_upgraded(eng: sa.Engine) -> None:
    assert db_revision(eng) >= "0020"
    assert _has_table(eng)
    assert INDEX in {i["name"] for i in sa.inspect(eng).get_indexes(TABLE)}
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
        assert "synthetic_jobs=1" in caplog.text
        assert db_revision(eng) == "0019"
        assert not _has_table(eng)
        with eng.connect() as conn:  # the dataset the job wrote stays
            assert conn.execute(sa.text("SELECT id FROM datasets")).scalars().all() == ["d1"]
        command.upgrade(cfg, "head")
        _assert_upgraded(eng)
        with eng.connect() as conn:
            assert conn.execute(sa.text(f"SELECT count(*) FROM {TABLE}")).scalar_one() == 0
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
    assert f"CREATE TABLE {TABLE}" in sql and f"DROP TABLE {TABLE}" in sql
    assert f"CREATE INDEX {INDEX}" in sql and f"DROP INDEX {INDEX}" in sql
    assert "UPDATE alembic_version SET version_num='0020'" in sql
    assert "UPDATE alembic_version SET version_num='0019'" in sql
