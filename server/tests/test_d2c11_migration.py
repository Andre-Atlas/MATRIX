"""Migration of D2 of the ciclo 11: the drift monitors and what links reports, alerts and deliveries to them.

Previous revision -> this one -> back -> head, with data on both sides, on SQLite and on PostgreSQL (real Alembic chain,
when `MATRIX_TEST_DATABASE_URL` is set): what existed before is kept, what 0025 cannot hold is dropped and counted, the
schema matches the models at head, and the offline SQL renders.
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

REVISION, PREVIOUS = "0026", "0025"
NOW = "CURRENT_TIMESTAMP"


def _run(eng: sa.Engine, *statements: str) -> None:
    with eng.begin() as conn:
        for statement in statements:
            conn.execute(sa.text(statement))


def _rows(eng: sa.Engine, query: str) -> list[tuple]:
    with eng.connect() as conn:
        return [tuple(r) for r in conn.execute(sa.text(query))]


def _delivery(id_: str, trace: str, more: str = "", values: str = "") -> str:
    return (f"INSERT INTO rule_webhook_deliveries (id, project_id, rule_id, trace_id, reason, status, attempts, attempt_log, "
            f"created_at{more}) VALUES ('{id_}', 'p1', 'ru1', {trace}, 'why', 'queued', 0, '[]', {NOW}{values})")


def _report(id_: str, more: str = "", values: str = "") -> str:
    return (f"INSERT INTO drift_reports (id, project_id, name, config, status, created_at{more}) "
            f"VALUES ('{id_}', 'p1', 'r', '{{}}', 'done', {NOW}{values})")


def _round_trip(url: str, caplog) -> None:
    cfg = alembic_cfg(url, ini=False)
    eng = make_engine(url)
    try:
        command.upgrade(cfg, PREVIOUS)
        _run(
            eng,
            f"INSERT INTO projects (id, name, created_at) VALUES ('p1', 'p', {NOW})",
            "INSERT INTO rules (id, project_id, name, enabled, condition, actions, created_at) "
            f"VALUES ('ru1', 'p1', 'r', true, '{{}}', '[]', {NOW})",
            f"INSERT INTO alerts (id, project_id, rule_id, trace_id, message, created_at) VALUES ('a1', 'p1', 'ru1', 't1', 'm', {NOW})",
            _delivery("d1", "'t1'"),
            _report("r1"),
        )
        command.upgrade(cfg, REVISION)
        assert db_revision(eng) == REVISION
        assert _rows(eng, "SELECT id, monitor_id FROM drift_reports") == [("r1", None)]
        assert _rows(eng, "SELECT id, rule_id, trace_id, drift_monitor_id, resolved_at FROM alerts") == [
            ("a1", "ru1", "t1", None, None)]
        assert _rows(eng, "SELECT id, trace_id, drift_report_id FROM rule_webhook_deliveries") == [("d1", "t1", None)]
        _run(
            eng,
            "INSERT INTO drift_monitors (id, project_id, name, config, every_minutes, enabled, created_at, updated_at) "
            f"VALUES ('m1', 'p1', 'm', '{{}}', 60, true, {NOW}, {NOW})",
            _report("r2", ", monitor_id", ", 'm1'"),
            _report("r3", ", monitor_id", ", 'm1'").replace("'done'", "'running'"),
            "INSERT INTO drift_monitor_events (id, project_id, monitor_id, rule_id, kind, share, report_id, created_at) "
            f"VALUES ('e1', 'p1', 'm1', 'ru1', 'drift', 0.5, 'r2', {NOW})",
            "INSERT INTO alerts (id, project_id, rule_id, drift_monitor_id, drift_report_id, message, created_at) "
            f"VALUES ('a2', 'p1', 'ru1', 'm1', 'r2', 'm', {NOW})",
            _delivery("d2", "NULL", ", drift_report_id", ", 'r2'"),
            "INSERT INTO jobs (id, project_id, kind, payload, status, attempts, max_attempts, run_after, created_at) "
            f"VALUES ('j1', 'p1', 'drift.tick', '{{}}', 'queued', 0, 3, {NOW}, {NOW}), "
            f"('j2', 'p1', 'drift.report', '{{}}', 'queued', 0, 3, {NOW}, {NOW})",
        )
        with pytest.raises(sa.exc.IntegrityError):  # one delivery per rule and report
            _run(eng, _delivery("d3", "NULL", ", drift_report_id", ", 'r2'"))
        with caplog.at_level(logging.WARNING, logger="alembic.runtime.migration"):
            command.downgrade(cfg, PREVIOUS)
        for text in ("drift_monitors=1", "drift_monitor_events=1", "rule_webhook_deliveries (drift)=1"):
            assert text in caplog.text
        assert db_revision(eng) == PREVIOUS
        assert not {"drift_monitors", "drift_monitor_events"} & set(sa.inspect(eng).get_table_names())
        assert _rows(eng, "SELECT id, status FROM drift_reports ORDER BY id") == [
            ("r1", "done"), ("r2", "done"), ("r3", "failed")]
        assert _rows(eng, "SELECT id FROM alerts ORDER BY id") == [("a1",), ("a2",)]
        assert _rows(eng, "SELECT id FROM rule_webhook_deliveries") == [("d1",)]
        assert _rows(eng, "SELECT id FROM jobs") == [("j2",)]
        assert next(c for c in sa.inspect(eng).get_columns("rule_webhook_deliveries") if c["name"] == "trace_id")["nullable"] is False
        command.upgrade(cfg, "head")
        assert db_revision(eng) == HEAD
        with eng.connect() as conn:
            assert compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata) == []
    finally:
        eng.dispose()


def test_round_trip_sqlite(tmp_path, caplog):
    _round_trip(f"sqlite:///{tmp_path / 'mig.db'}", caplog)


@pytest.mark.skipif(not PG_URL, reason="MATRIX_TEST_DATABASE_URL not set")
def test_round_trip_postgres(caplog):
    with private_pg_schema("md2c11") as url:
        _round_trip(url, caplog)


def test_offline_sql_for_postgres_renders_every_statement():
    out = io.StringIO()
    cfg = alembic_cfg("postgresql+psycopg://u:p@127.0.0.1:1/x", ini=False)
    cfg.output_buffer = out
    with contextlib.redirect_stdout(out):
        command.upgrade(cfg, f"{PREVIOUS}:{REVISION}", sql=True)
        command.downgrade(cfg, f"{REVISION}:{PREVIOUS}", sql=True)
    sql = out.getvalue()
    for table in ("drift_monitors", "drift_monitor_events"):
        assert f"CREATE TABLE {table}" in sql and f"DROP TABLE {table}" in sql
    assert "ALTER TABLE rule_webhook_deliveries ALTER COLUMN trace_id DROP NOT NULL" in sql
    assert f"UPDATE alembic_version SET version_num='{REVISION}'" in sql
    assert f"UPDATE alembic_version SET version_num='{PREVIOUS}'" in sql
