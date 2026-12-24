"""Tests for the Alembic revision of U1 (`20261224_0024_ciclo10_u1.py`): `rules.webhook` and the deliveries table.

`PREV -> REV -> PREV -> REV` with a rule created before: it is kept, with no webhook; the unique (rule, trace), the
cascade from the rule, the counts the downgrade logs, the queued delivery jobs it deletes, and the schema against the
models at head, on SQLite and on PostgreSQL (when `MATRIX_TEST_DATABASE_URL` is set), and the offline SQL.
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

PREV, REV = "0023", "0024"
TABLE = "rule_webhook_deliveries"


def _delivery(conn: sa.Connection, id: str, rule_id: str, trace_id: str) -> None:
    conn.execute(
        sa.text(
            f"INSERT INTO {TABLE} (id, project_id, rule_id, trace_id, reason, status, attempts, attempt_log, created_at) "
            "VALUES (:id, 'p1', :rule, :trace, 'why', 'queued', 0, '[]', CURRENT_TIMESTAMP)"
        ),
        {"id": id, "rule": rule_id, "trace": trace_id},
    )


def _rule(conn: sa.Connection, id: str) -> None:
    conn.execute(
        sa.text(
            "INSERT INTO rules (id, project_id, name, enabled, condition, actions, created_at) "
            "VALUES (:id, 'p1', 'r', :on, '{}', '[\"alert\"]', CURRENT_TIMESTAMP)"
        ),
        {"id": id, "on": True},
    )


def _job(conn: sa.Connection, id: str, kind: str, status: str) -> None:
    conn.execute(
        sa.text(
            "INSERT INTO jobs (id, project_id, kind, payload, status, attempts, max_attempts, run_after, created_at) "
            "VALUES (:id, 'p1', :kind, '{}', :status, 0, 5, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ),
        {"id": id, "kind": kind, "status": status},
    )


def _round_trip(url: str, caplog) -> None:
    cfg = alembic_cfg(url, ini=False)
    eng = make_engine(url)
    try:
        command.upgrade(cfg, PREV)
        with eng.begin() as conn:
            _rule(conn, "old")
        command.upgrade(cfg, REV)
        with eng.begin() as conn:
            assert conn.execute(sa.text("SELECT id, webhook FROM rules")).all() == [("old", None)]
            _rule(conn, "gone")
            conn.execute(sa.text("UPDATE rules SET webhook = '{\"url\": \"x\"}' WHERE id = 'old'"))
            _delivery(conn, "d1", "old", "t1")
            _delivery(conn, "d2", "gone", "t1")
            _job(conn, "j1", "webhooks.rule_deliver", "queued")
            _job(conn, "j2", "webhooks.rule_deliver", "done")
            _job(conn, "j3", "webhooks.deliver", "queued")
        with pytest.raises(sa.exc.IntegrityError), eng.begin() as conn:
            _delivery(conn, "d3", "old", "t1")
        with eng.begin() as conn:
            conn.execute(sa.text("DELETE FROM rules WHERE id = 'gone'"))
            assert conn.execute(sa.text(f"SELECT id FROM {TABLE}")).scalars().all() == ["d1"]
        with caplog.at_level(logging.WARNING, logger="alembic.runtime.migration"):
            command.downgrade(cfg, PREV)
        assert "rules (webhook)=1" in caplog.text and f"{TABLE}=1" in caplog.text
        assert db_revision(eng) == PREV and TABLE not in sa.inspect(eng).get_table_names()
        with eng.connect() as conn:
            assert conn.execute(sa.text("SELECT id FROM rules")).scalars().all() == ["old"]
            assert conn.execute(sa.text("SELECT id FROM jobs ORDER BY id")).scalars().all() == ["j2", "j3"]
        command.upgrade(cfg, "head")
        assert db_revision(eng) == HEAD
        with eng.connect() as conn:
            opts = {"compare_type": True}
            assert compare_metadata(MigrationContext.configure(conn, opts=opts), Base.metadata) == []
    finally:
        eng.dispose()


def test_round_trip_sqlite(tmp_path, caplog):
    _round_trip(f"sqlite:///{tmp_path / 'mig_u1.db'}", caplog)


@pytest.mark.skipif(not PG_URL, reason="MATRIX_TEST_DATABASE_URL not set")
def test_round_trip_postgres(caplog):
    with private_pg_schema("mu1") as url:
        _round_trip(url, caplog)


def test_offline_sql_for_postgres_renders_every_statement():
    out = io.StringIO()
    cfg = alembic_cfg("postgresql+psycopg://u:p@127.0.0.1:1/x", ini=False)
    cfg.output_buffer = out
    with contextlib.redirect_stdout(out):
        command.upgrade(cfg, f"{PREV}:{REV}", sql=True)
        command.downgrade(cfg, f"{REV}:{PREV}", sql=True)
    sql = out.getvalue()
    assert "ALTER TABLE rules ADD COLUMN webhook JSON" in sql and "ALTER TABLE rules DROP COLUMN webhook" in sql
    assert f"CREATE TABLE {TABLE}" in sql and f"DROP TABLE {TABLE}" in sql
    assert "DELETE FROM jobs WHERE kind = 'webhooks.rule_deliver' AND status = 'queued'" in sql
