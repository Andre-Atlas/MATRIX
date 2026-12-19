"""Tests for Alembic revision 0015 (`20261219_0015_ciclo6.py`, F1).

`0014 -> 0015 -> 0014 -> 0015` with a `running` job claimed by the 0014 code (no `lease_expires_at`) and scores.
Checks the column and the `scores` index, that the job keeps the old lease rule until its holder renews it, that the
downgrade keeps the partial `jobs` indexes of 0014 (SQLite rebuilds the table to drop a column), the schema against
the models at head, on SQLite and on PostgreSQL (real Alembic chain, when `MATRIX_TEST_DATABASE_URL` is set), and
the offline SQL.
"""

from __future__ import annotations

import contextlib
import io
from datetime import timedelta

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from migration_helpers import HEAD, PG_URL, alembic_cfg, db_revision, private_pg_schema

from matrix_server.storage import (
    jobs,
    models,  # noqa: F401 - register every table on Base.metadata
)
from matrix_server.storage.db import Base, make_engine, make_session_factory, utcnow
from matrix_server.storage.models import Job

SCORES_INDEX = "ix_scores_project_name_created"
PARTIAL_JOB_INDEXES = {"ix_jobs_queued_project_created", "ix_jobs_finished_purge", "ix_jobs_unfinished_purge"}


def _diff(eng: sa.Engine) -> list:
    with eng.connect() as conn:
        return compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)


def _seed_0014(conn: sa.Connection) -> None:
    conn.execute(sa.text("INSERT INTO projects (id, name, created_at) VALUES ('p1', 'p', CURRENT_TIMESTAMP)"))
    # Claimed by a 0014 worker 60 s ago, on its last attempt.
    conn.execute(
        sa.text(
            "INSERT INTO jobs (id, project_id, kind, payload, status, attempts, max_attempts, run_after, locked_by, "
            "locked_at, created_at) VALUES ('j1', 'p1', 'k', '{}', 'running', 1, 1, :t, 'old-worker', :t, :t)"
        ).bindparams(sa.bindparam("t", type_=sa.DateTime(timezone=True))),
        {"t": utcnow() - timedelta(seconds=60)},
    )
    for i in range(3):
        conn.execute(
            sa.text(
                "INSERT INTO scores (id, project_id, trace_id, name, value, source, simulated, created_at) "
                "VALUES (:id, 'p1', 't', 'faithfulness', 1.0, 'llm', false, CURRENT_TIMESTAMP)"
            ),
            {"id": f"s{i}"},
        )


def _job_columns(eng: sa.Engine) -> set[str]:
    return {c["name"] for c in sa.inspect(eng).get_columns("jobs")}


def _score_indexes(eng: sa.Engine) -> dict[str, list[str]]:
    return {i["name"]: i["column_names"] for i in sa.inspect(eng).get_indexes("scores")}


def _partial_job_indexes_keep_their_filter(eng: sa.Engine) -> None:
    if eng.dialect.name != "sqlite":
        return
    with eng.connect() as conn:
        sql = dict(conn.execute(sa.text("SELECT name, sql FROM sqlite_master WHERE tbl_name = 'jobs'")).all())
    for name in PARTIAL_JOB_INDEXES:
        assert " WHERE " in sql[name], name


def _assert_upgraded(eng: sa.Engine) -> None:
    assert db_revision(eng) == HEAD
    assert "lease_expires_at" in _job_columns(eng)
    assert _score_indexes(eng)[SCORES_INDEX] == ["project_id", "name", "created_at"]
    with eng.connect() as conn:
        assert conn.execute(sa.text("SELECT count(*) FROM scores")).scalar_one() == 3
        assert conn.execute(sa.text("SELECT lease_expires_at FROM jobs WHERE id = 'j1'")).scalar_one() is None
    _partial_job_indexes_keep_their_filter(eng)
    assert _diff(eng) == []


def _assert_downgraded(eng: sa.Engine) -> None:
    assert db_revision(eng) == "0014"
    assert "lease_expires_at" not in _job_columns(eng)
    assert SCORES_INDEX not in _score_indexes(eng)
    assert PARTIAL_JOB_INDEXES <= {i["name"] for i in sa.inspect(eng).get_indexes("jobs")}
    _partial_job_indexes_keep_their_filter(eng)
    with eng.connect() as conn:
        assert conn.execute(sa.text("SELECT status, locked_by FROM jobs WHERE id = 'j1'")).one() == (
            "running", "old-worker"
        )


def _round_trip(url: str) -> None:
    cfg = alembic_cfg(url, ini=False)
    eng = make_engine(url)
    try:
        command.upgrade(cfg, "0014")
        with eng.begin() as conn:
            _seed_0014(conn)
        command.upgrade(cfg, "head")
        _assert_upgraded(eng)
        factory = make_session_factory(eng)
        # The job claimed before 0015 has no lease end: the old rule applies (claimed 60 s ago).
        assert jobs.claim(factory, "new-worker", lease_seconds=300) is None  # its holder may still be alive
        command.downgrade(cfg, "0014")
        _assert_downgraded(eng)
        command.upgrade(cfg, "head")
        _assert_upgraded(eng)
        expired: list[str] = []
        assert jobs.claim(factory, "new-worker", lease_seconds=30, on_expired=lambda j: expired.append(j.id)) is None
        assert expired == ["j1"]  # 60 s > 30 s, last attempt: failed, as before 0015
        with factory() as s:
            row = s.get(Job, "j1")
            assert row.status == "failed" and row.error == jobs.LEASE_EXPIRED_ERROR
    finally:
        eng.dispose()


def test_0015_round_trip_with_0014_data_sqlite(tmp_path):
    _round_trip(f"sqlite:///{tmp_path / 'mig_0015.db'}")


@pytest.mark.skipif(not PG_URL, reason="MATRIX_TEST_DATABASE_URL not set")
def test_0015_round_trip_with_0014_data_postgres():
    with private_pg_schema("m15") as url:
        _round_trip(url)


def test_offline_sql_for_postgres_renders_every_statement():
    out = io.StringIO()
    cfg = alembic_cfg("postgresql+psycopg://u:p@127.0.0.1:1/x", ini=False)
    cfg.output_buffer = out
    with contextlib.redirect_stdout(out):
        command.upgrade(cfg, "0014:0015", sql=True)
        command.downgrade(cfg, "0015:0014", sql=True)
    sql = out.getvalue()
    assert "ALTER TABLE jobs ADD COLUMN lease_expires_at TIMESTAMP WITH TIME ZONE" in sql
    assert f"CREATE INDEX {SCORES_INDEX} ON scores (project_id, name, created_at)" in sql
    assert f"DROP INDEX {SCORES_INDEX}" in sql
    assert "ALTER TABLE jobs DROP COLUMN lease_expires_at" in sql
    assert "UPDATE alembic_version SET version_num='0015'" in sql
    assert "UPDATE alembic_version SET version_num='0014'" in sql
