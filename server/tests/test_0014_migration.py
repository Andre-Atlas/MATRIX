"""Tests for Alembic revision 0014 (`20261219_0014_ciclo5_d1.py`, D1).

`0013 -> 0014 -> 0013 -> 0014` with rows the 0012 and 0013 code wrote: online scores (one of a deleted eval, one whose key
only starts with an eval's id), "not evaluated" records, old safety scans and jobs. Checks the counter backfill
against the rows, the job indexes (and `ix_jobs_project_id` coming back on downgrade), the P-11 fix, the schema
against the models at head, on SQLite and on PostgreSQL (real Alembic chain, when `MATRIX_TEST_DATABASE_URL` is
set), and the offline SQL.
"""

from __future__ import annotations

import contextlib
import io

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from migration_helpers import HEAD, PG_URL, alembic_cfg, db_revision, private_pg_schema

from matrix_server.storage import models  # noqa: F401 - register every table on Base.metadata
from matrix_server.storage.db import Base, make_engine

EV_A, EV_B, EV_GONE = "a" * 32, "b" * 32, "f" * 32
NEW_INDEXES = {
    "ix_jobs_project_locked_at", "ix_jobs_queued_project_created", "ix_jobs_finished_purge", "ix_jobs_unfinished_purge"
}
P11 = "Recorded before real-target scans existed; no probe was counted and no model was called."
LEGACY = "Judged before real-target scans existed, on outputs supplied by the caller; no model was called."
EXPECTED = {
    EV_A: ("p1", 3, 1, 1),  # project, scored, scored_simulated, not_evaluated
    EV_B: ("p1", 0, 0, 2),
}


def _diff(eng: sa.Engine) -> list:
    with eng.connect() as conn:
        return compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)


def _seed_0013(conn: sa.Connection) -> None:
    conn.execute(sa.text("INSERT INTO projects (id, name, created_at) VALUES ('p1', 'p', CURRENT_TIMESTAMP)"))
    for eval_id in (EV_A, EV_B):
        conn.execute(
            sa.text(
                "INSERT INTO online_evals (id, project_id, name, metric, params, sampling_rate, filter, enabled, "
                "created_at) VALUES (:id, 'p1', :id, 'contains', '{}', 1.0, '{}', true, CURRENT_TIMESTAMP)"
            ),
            {"id": eval_id},
        )
    scores = [
        ("s1", f"online:{EV_A}:t:1", False),
        ("s2", f"online:{EV_A}:t:2", True),
        ("s3", f"online:{EV_A}:t:3", False),
        ("s4", f"online:{EV_GONE}:t:1", False),  # its eval was deleted
        ("s5", f"online:{EV_B}x:t:1", False),  # an id that only starts with EV_B
        ("s6", None, False),  # a human score
    ]
    for score_id, key, simulated in scores:
        conn.execute(
            sa.text(
                "INSERT INTO scores (id, project_id, trace_id, span_id, name, value, source, dedup_key, simulated, "
                "created_at) VALUES (:id, 'p1', 't', '1', 'n', 1.0, 'llm', :k, :sim, CURRENT_TIMESTAMP)"
            ),
            {"id": score_id, "k": key, "sim": simulated},
        )
    for record_id, eval_id in (("n1", EV_A), ("n2", EV_B), ("n3", EV_B)):
        conn.execute(
            sa.text(
                "INSERT INTO online_eval_not_evaluated (id, project_id, online_eval_id, trace_id, span_id, reason, "
                "simulated, created_at) VALUES (:id, 'p1', :e, 't', :id, 'r', false, CURRENT_TIMESTAMP)"
            ),
            {"id": record_id, "e": eval_id},
        )
    # Safety scans: an old unjudged one (P-11), an old verdict 0010 already labelled, an L6 one (has config).
    for scan_id, status, message, config in (
        ("sc-old", "not_evaluated", None, None),
        ("sc-legacy", "failed", LEGACY, None),
        ("sc-l6", "not_evaluated", None, '{"name": "x"}'),
    ):
        conn.execute(
            sa.text(
                "INSERT INTO safety_scans (id, project_id, status, simulated, total_probes, passed_count, failed_count,"
                " categories_summary, findings, created_at, message, error_count, not_tested_count, config) VALUES "
                "(:id, 'p1', :st, true, 0, 0, 0, '{}', '[]', CURRENT_TIMESTAMP, :m, 0, 0, :c)"
            ),
            {"id": scan_id, "st": status, "m": message, "c": config},
        )
    conn.execute(
        sa.text(
            "INSERT INTO jobs (id, project_id, kind, payload, status, attempts, max_attempts, run_after, created_at) "
            "VALUES ('j1', 'p1', 'k', '{}', 'queued', 0, 3, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        )
    )


def _stats(eng: sa.Engine) -> dict[str, tuple]:
    with eng.connect() as conn:
        rows = conn.execute(
            sa.text("SELECT online_eval_id, project_id, scored, scored_simulated, not_evaluated FROM online_eval_stats")
        ).all()
    return {r[0]: tuple(r[1:]) for r in rows}


def _messages(eng: sa.Engine) -> dict[str, str | None]:
    with eng.connect() as conn:
        return dict(conn.execute(sa.text("SELECT id, message FROM safety_scans")).all())


def _job_indexes(eng: sa.Engine) -> set[str]:
    return {i["name"] for i in sa.inspect(eng).get_indexes("jobs")}


def _assert_upgraded(eng: sa.Engine) -> None:
    assert db_revision(eng) == HEAD
    assert _stats(eng) == EXPECTED
    assert _messages(eng) == {"sc-old": P11, "sc-legacy": LEGACY, "sc-l6": None}
    indexes = _job_indexes(eng)
    assert NEW_INDEXES <= indexes and "ix_jobs_project_id" not in indexes
    with eng.connect() as conn:
        assert conn.execute(sa.text("SELECT count(*) FROM jobs")).scalar_one() == 1
        assert conn.execute(sa.text("SELECT count(*) FROM scores")).scalar_one() == 6
    assert _diff(eng) == []


def _assert_downgraded(eng: sa.Engine) -> None:
    assert db_revision(eng) == "0013"
    assert "online_eval_stats" not in sa.inspect(eng).get_table_names()
    indexes = _job_indexes(eng)
    assert "ix_jobs_project_id" in indexes and not NEW_INDEXES & indexes
    assert _messages(eng)["sc-old"] == P11  # the P-11 fix stays
    with eng.connect() as conn:
        assert conn.execute(sa.text("SELECT count(*) FROM online_eval_not_evaluated")).scalar_one() == 3


def _round_trip(url: str) -> None:
    cfg = alembic_cfg(url, ini=False)
    eng = make_engine(url)
    try:
        command.upgrade(cfg, "0013")
        with eng.begin() as conn:
            _seed_0013(conn)
        command.upgrade(cfg, "head")
        _assert_upgraded(eng)
        command.downgrade(cfg, "0013")
        _assert_downgraded(eng)
        with eng.begin() as conn:  # a record written while at 0013 is counted by the next upgrade
            conn.execute(
                sa.text(
                    "INSERT INTO online_eval_not_evaluated (id, project_id, online_eval_id, trace_id, span_id, reason,"
                    " simulated, created_at) VALUES ('n4', 'p1', :e, 't', 'n4', 'r', false, CURRENT_TIMESTAMP)"
                ),
                {"e": EV_A},
            )
        command.upgrade(cfg, "head")
        assert _stats(eng)[EV_A] == ("p1", 3, 1, 2)
        with eng.begin() as conn:
            conn.execute(sa.text("DELETE FROM online_eval_not_evaluated WHERE id = 'n4'"))
            conn.execute(sa.text("UPDATE online_eval_stats SET not_evaluated = 1 WHERE online_eval_id = :e"), {"e": EV_A})
        _assert_upgraded(eng)
        with eng.begin() as conn:  # the counters go with their eval
            conn.execute(sa.text("DELETE FROM online_evals WHERE id = :e"), {"e": EV_B})
        assert set(_stats(eng)) == {EV_A}
    finally:
        eng.dispose()


def test_0014_round_trip_with_0013_data_sqlite(tmp_path):
    _round_trip(f"sqlite:///{tmp_path / 'mig_0014.db'}")


@pytest.mark.skipif(not PG_URL, reason="MATRIX_TEST_DATABASE_URL not set")
def test_0014_round_trip_with_0013_data_postgres():
    with private_pg_schema("m14") as url:
        _round_trip(url)


def test_offline_sql_for_postgres_renders_every_statement():
    """`alembic upgrade 0013:0014 --sql` renders without a database; the backfill needs rows, so it is left to
    `matrix-admin recount-online-eval-stats` there, and the P-11 fix is printed."""
    out = io.StringIO()
    cfg = alembic_cfg("postgresql+psycopg://u:p@127.0.0.1:1/x", ini=False)
    cfg.output_buffer = out
    with contextlib.redirect_stdout(out):
        command.upgrade(cfg, "0013:0014", sql=True)
        command.downgrade(cfg, "0014:0013", sql=True)
    sql = out.getvalue()
    assert "CREATE TABLE online_eval_stats" in sql
    assert "ON DELETE CASCADE" in sql
    assert "CREATE INDEX ix_jobs_queued_project_created ON jobs (project_id, created_at) WHERE status = 'queued'" in sql
    assert "CREATE INDEX ix_jobs_finished_purge ON jobs (status, finished_at, created_at) WHERE status IN" in sql
    assert "CREATE INDEX ix_jobs_project_locked_at ON jobs (project_id, locked_at)" in sql
    assert "CREATE INDEX ix_jobs_unfinished_purge ON jobs (status, created_at) WHERE finished_at IS NULL" in sql
    assert "DROP INDEX ix_jobs_project_id" in sql
    assert "UPDATE safety_scans SET message=" in sql
    assert "CREATE INDEX ix_jobs_project_id ON jobs (project_id)" in sql
    assert "DROP TABLE online_eval_stats" in sql
    assert "UPDATE alembic_version SET version_num='0014'" in sql
    assert "UPDATE alembic_version SET version_num='0013'" in sql
