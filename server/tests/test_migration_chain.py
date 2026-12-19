"""The whole Alembic chain from an empty database (T2, ciclo 5).

`base -> head -> base -> head` on SQLite and on PostgreSQL (when `MATRIX_TEST_DATABASE_URL` is set, in a private
schema), with the schema at head checked against the models each time and nothing but `alembic_version` left at
base. Before T2 the SQLite chain stopped at 0003 (`ALTER` of a constraint) and again at 0008 (`_repoint_fk`).
The `migrations` CI job runs the same round trip through the `alembic` command line.
"""

from __future__ import annotations

from datetime import UTC, datetime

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


def _tables(eng: sa.Engine) -> set[str]:
    return set(sa.inspect(eng).get_table_names())


def _round_trip(url: str) -> None:
    cfg = alembic_cfg(url, ini=False)
    eng = make_engine(url)
    try:
        assert _tables(eng) == set()
        for _ in range(2):
            command.upgrade(cfg, "head")
            assert db_revision(eng) == HEAD
            assert _diff(eng) == []
            assert _tables(eng) >= set(Base.metadata.tables)
            command.downgrade(cfg, "base")
            assert _tables(eng) == {"alembic_version"}
        command.upgrade(cfg, "head")
        assert db_revision(eng) == HEAD
        assert _diff(eng) == []
    finally:
        eng.dispose()


def test_chain_from_zero_sqlite(tmp_path):
    _round_trip(f"sqlite:///{tmp_path / 'chain.db'}")


@pytest.mark.skipif(not PG_URL, reason="MATRIX_TEST_DATABASE_URL not set")
def test_chain_from_zero_postgres():
    with private_pg_schema("chain") as url:
        _round_trip(url)


def test_sqlite_0008_keeps_registry_foreign_keys(tmp_path):
    """0008 moves `mlops_model_versions.run_id` / `.artifact_id` to `runs` / `model_artifacts`; on SQLite the batch
    copy must keep both foreign keys with their names (and give them back to the old tables on downgrade)."""
    url = f"sqlite:///{tmp_path / 'fk.db'}"
    cfg = alembic_cfg(url, ini=False)
    eng = make_engine(url)
    try:
        command.upgrade(cfg, "0008")
        fks = {fk["constrained_columns"][0]: fk for fk in sa.inspect(eng).get_foreign_keys("mlops_model_versions")}
        assert fks["run_id"]["referred_table"] == "runs"
        assert fks["run_id"]["name"] == "mlops_model_versions_run_id_fkey"
        assert fks["artifact_id"]["referred_table"] == "model_artifacts"
        assert fks["artifact_id"]["name"] == "mlops_model_versions_artifact_id_fkey"
        command.downgrade(cfg, "0007")
        eng.dispose()
        fks = {fk["constrained_columns"][0]: fk for fk in sa.inspect(eng).get_foreign_keys("mlops_model_versions")}
        assert fks["run_id"]["referred_table"] == "mlops_training_runs"
        assert fks["artifact_id"]["referred_table"] == "mlops_artifacts"
    finally:
        eng.dispose()


def _insert(conn: sa.Connection, table: str, **values) -> None:
    """A row with `values` and a filler for every other NOT NULL column without a server default."""
    row = dict(values)
    for col in sa.inspect(conn).get_columns(table):
        if col["name"] in row or col["nullable"] or col.get("default") is not None or col.get("autoincrement") is True:
            continue
        kind = col["type"]
        if isinstance(kind, sa.JSON):
            row[col["name"]] = {}
        elif isinstance(kind, (sa.DateTime, sa.Date)):
            row[col["name"]] = datetime(2026, 11, 14, tzinfo=UTC)
        elif isinstance(kind, sa.Boolean):
            row[col["name"]] = False
        elif isinstance(kind, (sa.Integer, sa.Float, sa.Numeric)):
            row[col["name"]] = 0
        else:
            row[col["name"]] = "x"
    tbl = sa.Table(table, sa.MetaData(), autoload_with=conn)
    conn.execute(tbl.insert().values(**{k: v for k, v in row.items()}))


def test_sqlite_batch_copies_keep_dependent_rows(tmp_path):
    """The batch copies of 0008 (`mlops_model_versions`) and 0009 (`sandbox_runs`) drop and recreate the table. With
    foreign keys enforced that DROP would null `benchmark_runs.model_version_id` (SET NULL) and delete the transcripts
    of `sandbox_task_transcripts` (CASCADE); `env.py` turns them off around the migrations, and back on afterwards."""
    url = f"sqlite:///{tmp_path / 'keep.db'}"
    cfg = alembic_cfg(url, ini=False)
    eng = make_engine(url)
    try:
        command.upgrade(cfg, "0007")
        with eng.begin() as conn:
            _insert(conn, "projects", id="p1", name="p")
            _insert(conn, "mlops_registered_models", id="m1", project_id="p1")
            _insert(conn, "mlops_model_versions", id="mv1", project_id="p1", model_id="m1")
            _insert(conn, "benchmark_runs", id="br1", project_id="p1", model_version_id="mv1")
            _insert(conn, "sandbox_runs", id="sr1", project_id="p1")
            _insert(conn, "sandbox_task_transcripts", id="st1", project_id="p1", sandbox_run_id="sr1")
        command.upgrade(cfg, "head")
        with eng.connect() as conn:
            assert conn.execute(sa.text("SELECT model_version_id FROM benchmark_runs WHERE id = 'br1'")).scalar_one() == "mv1"
            assert conn.execute(sa.text("SELECT sandbox_run_id FROM sandbox_task_transcripts")).scalars().all() == ["sr1"]
            assert conn.execute(sa.text("PRAGMA foreign_keys")).scalar_one() == 1
        command.downgrade(cfg, "0007")
        with eng.connect() as conn:
            assert conn.execute(sa.text("SELECT model_version_id FROM benchmark_runs WHERE id = 'br1'")).scalar_one() == "mv1"
            assert conn.execute(sa.text("SELECT sandbox_run_id FROM sandbox_task_transcripts")).scalars().all() == ["sr1"]
    finally:
        eng.dispose()
