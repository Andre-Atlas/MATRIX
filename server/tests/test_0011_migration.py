"""Tests for Alembic revision 0011 (`20261217_0011_ciclo4.py`) as a whole.

`0010 -> 0011 -> 0010 -> 0011` with rows the 0010 code wrote (an old `http` benchmark that still claims
real numbers, a real `lm_eval` one, data-set files), the F-11 fix, the prefix index (R-6), the schema
against the models at head on SQLite and on PostgreSQL (real Alembic chain, when
`MATRIX_TEST_DATABASE_URL` is set), and the offline SQL (`alembic upgrade --sql`) on PostgreSQL.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import logging
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.operations import Operations
from migration_helpers import HEAD, PG_URL, alembic_cfg, db_revision, private_pg_schema

from matrix_server.storage import models  # noqa: F401 - register every table on Base.metadata
from matrix_server.storage.db import Base, make_engine

SERVER_DIR = Path(__file__).resolve().parents[1]
REV_0011 = SERVER_DIR / "migrations" / "versions" / "20261217_0011_ciclo4.py"
INDEX = "ix_data_set_files_version_path_pattern"


def _rev():
    spec = importlib.util.spec_from_file_location("rev_0011_ciclo4", REV_0011)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(eng: sa.Engine, fn) -> None:
    with eng.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        fn()


def _diff(eng: sa.Engine) -> list:
    with eng.connect() as conn:
        return compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)


def _seed_0010(conn: sa.Connection) -> None:
    """Rows as 0010 code left them: a pre-T7 `http` run whose rows say real, a `vllm` one already
    marked simulated, a real `lm_eval` run, and two files of a data-set version."""
    conn.execute(sa.text("INSERT INTO projects (id, name, created_at) VALUES ('p1', 'p', CURRENT_TIMESTAMP)"))
    for run_id, backend, simulated in (("br-http", "http", False), ("br-vllm", "vllm", True), ("br-real", "lm_eval", False)):
        conn.execute(
            sa.text(
                "INSERT INTO benchmark_runs (id, project_id, name, suite, tasks, runner_backend, runner_config, "
                "eval_mode, num_fewshot, target_model, status, summary_metrics, simulated, created_at) "
                "VALUES (:id, 'p1', :id, 'lm_eval', '[\"gsm8k\"]', :b, '{}', 'generate_until', 0, 'm', 'completed', "
                "'{}', :sim, CURRENT_TIMESTAMP)"
            ),
            {"id": run_id, "b": backend, "sim": simulated},
        )
        conn.execute(
            sa.text(
                "INSERT INTO benchmark_task_results (id, project_id, benchmark_run_id, task_name, modality, eval_mode, "
                "num_fewshot, sample_count, primary_metric, primary_score, metrics, simulated, created_at) "
                "VALUES (:id, 'p1', :run, 'gsm8k', 'text', 'generate_until', 0, 1, 'exact_match', 0.5, '{}', :sim, "
                "CURRENT_TIMESTAMP)"
            ),
            {"id": f"t-{run_id}", "run": run_id, "sim": simulated},
        )
    conn.execute(sa.text(
        "INSERT INTO data_sets (id, project_id, name, kind, created_at) VALUES ('d1', 'p1', 'c', 'files', CURRENT_TIMESTAMP)"))
    conn.execute(sa.text(
        "INSERT INTO data_set_versions (id, project_id, data_set_id, version, manifest_sha256, file_count, total_bytes, "
        "source_type, created_at) VALUES ('v1', 'p1', 'd1', 1, :h, 2, 2, 'upload', CURRENT_TIMESTAMP)"), {"h": "0" * 64})
    for path in ("a/1.txt", "a_b/2.txt"):
        conn.execute(sa.text(
            "INSERT INTO data_set_files (version_id, path, project_id, sha256, size) VALUES ('v1', :p, 'p1', :h, 1)"),
            {"p": path, "h": "1" * 64})


def _simulated(eng: sa.Engine) -> dict[str, tuple[bool, bool]]:
    with eng.connect() as conn:
        runs = dict(conn.execute(sa.text("SELECT id, simulated FROM benchmark_runs")).all())
        tasks = dict(conn.execute(sa.text("SELECT benchmark_run_id, simulated FROM benchmark_task_results")).all())
    return {k: (bool(v), bool(tasks[k])) for k, v in runs.items()}


def _indexes(eng: sa.Engine) -> set[str]:
    return {i["name"] for i in sa.inspect(eng).get_indexes("data_set_files")}


def _assert_upgraded(eng: sa.Engine) -> None:
    assert _simulated(eng) == {"br-http": (True, True), "br-vllm": (True, True), "br-real": (False, False)}
    assert INDEX in _indexes(eng)
    with eng.connect() as conn:
        assert conn.execute(sa.text("SELECT count(*) FROM data_set_files")).scalar_one() == 2
    assert _diff(eng) == []


def _assert_downgraded(eng: sa.Engine) -> None:
    assert INDEX not in _indexes(eng)
    # The F-11 fix stays: it removed a claim of real numbers that no model backed.
    assert _simulated(eng) == {"br-http": (True, True), "br-vllm": (True, True), "br-real": (False, False)}
    with eng.connect() as conn:
        assert conn.execute(sa.text("SELECT count(*) FROM data_set_files")).scalar_one() == 2


def test_0011_roundtrip_sqlite(tmp_path):
    rev = _rev()
    eng = make_engine(f"sqlite:///{tmp_path / 'mig_0011.db'}")
    try:
        Base.metadata.create_all(eng)  # head schema; its downgrade is the 0010 SQLite schema
        _run(eng, rev.downgrade)
        assert INDEX not in _indexes(eng)
        with eng.begin() as conn:
            _seed_0010(conn)
        _run(eng, rev.upgrade)
        _assert_upgraded(eng)
        _run(eng, rev.downgrade)
        _assert_downgraded(eng)
        _run(eng, rev.upgrade)  # again: idempotent data fix, index recreated
        _assert_upgraded(eng)
    finally:
        eng.dispose()


def test_offline_sql_for_postgres_renders_every_statement():
    """`alembic upgrade 0010:0011 --sql` renders without a database (nothing reads rows in Python)."""
    out = io.StringIO()
    cfg = alembic_cfg("postgresql+psycopg://u:p@127.0.0.1:1/x", ini=False)
    cfg.output_buffer = out
    with contextlib.redirect_stdout(out):
        command.upgrade(cfg, "0010:0011", sql=True)
        command.downgrade(cfg, "0011:0010", sql=True)
    sql = out.getvalue()
    assert "UPDATE benchmark_runs SET simulated=true" in sql
    assert "benchmark_runs.runner_backend IN ('http', 'vllm')" in sql
    assert f"CREATE INDEX {INDEX} ON data_set_files (version_id, path varchar_pattern_ops)" in sql
    assert f"DROP INDEX {INDEX}" in sql
    assert "UPDATE alembic_version SET version_num='0011'" in sql
    assert "UPDATE alembic_version SET version_num='0010'" in sql


@pytest.mark.skipif(not PG_URL, reason="MATRIX_TEST_DATABASE_URL not set")
def test_0011_real_alembic_chain_postgres():
    with private_pg_schema("m11") as url:
        cfg = alembic_cfg(url, ini=False)
        eng = make_engine(url)
        try:
            command.upgrade(cfg, "head")  # from an empty schema
            assert db_revision(eng) == HEAD and _diff(eng) == []
            command.downgrade(cfg, "0010")
            assert db_revision(eng) == "0010" and INDEX not in _indexes(eng)
            with eng.begin() as conn:
                _seed_0010(conn)
            command.upgrade(cfg, "head")
            _assert_upgraded(eng)
            with eng.connect() as conn:  # a prefix query over the index returns what it did before
                assert conn.execute(sa.text(
                    "SELECT path FROM data_set_files WHERE version_id = 'v1' AND path LIKE 'a/%'")).scalars().all() == ["a/1.txt"]
            command.downgrade(cfg, "0010")
            _assert_downgraded(eng)
            command.upgrade(cfg, "head")
            assert db_revision(eng) == HEAD
            _assert_upgraded(eng)
        finally:
            eng.dispose()


REV_0012 = SERVER_DIR / "migrations" / "versions" / "20261217_0012_ciclo4_backfill.py"


def test_0012_backfill_runs_in_its_own_transaction_offline():
    """The E2 backfill scans all of `scores`; it is revision 0012 and, with `transaction_per_migration`,
    starts only after 0011 (whose `ADD COLUMN`s take ACCESS EXCLUSIVE on `scores`) has committed."""
    out = io.StringIO()
    cfg = alembic_cfg("postgresql+psycopg://u:p@127.0.0.1:1/x", ini=False)
    cfg.output_buffer = out
    with contextlib.redirect_stdout(out):
        command.upgrade(cfg, "0010:0012", sql=True)
    sql = out.getvalue()
    add_col = sql.index("ALTER TABLE scores ADD COLUMN judge_kind")
    end_0011 = sql.index("UPDATE alembic_version SET version_num='0011'")
    backfill = sql.index("UPDATE scores SET judge_kind='heuristic'")
    assert add_col < end_0011 < backfill
    between = sql[end_0011:backfill]
    assert "COMMIT;" in between and "BEGIN;" in between, between
    assert "UPDATE scores" not in sql[:end_0011]


def test_0011_downgrade_logs_what_e2_discards(tmp_path):
    rev = _rev()
    eng = make_engine(f"sqlite:///{tmp_path / 'log.db'}")
    try:
        Base.metadata.create_all(eng)
        with eng.begin() as conn:
            conn.execute(sa.text(
                "INSERT INTO scores (id, project_id, trace_id, name, value, source, judge_kind, judge_model, simulated, "
                "created_at) VALUES ('s1', 'p', 't', 'n', 1.0, 'llm', 'llm', 'qwen', false, CURRENT_TIMESTAMP)"))
        logger = logging.getLogger("alembic.runtime.migration")
        records: list[str] = []
        handler = logging.Handler(logging.WARNING)
        handler.emit = lambda r: records.append(r.getMessage())  # type: ignore[method-assign]
        logger.addHandler(handler)
        try:
            _run(eng, rev.downgrade)
        finally:
            logger.removeHandler(handler)
        lines = [r for r in records if "downgrade 0011 -> 0010 discards" in r]
        assert lines == ["downgrade 0011 -> 0010 discards: scores (judge provenance)=1"], records
    finally:
        eng.dispose()


def test_0012_backfill_on_sqlite(tmp_path):
    spec = importlib.util.spec_from_file_location("rev_0012", REV_0012)
    assert spec is not None and spec.loader is not None
    rev12 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rev12)
    assert rev12.down_revision == "0011"
    eng = make_engine(f"sqlite:///{tmp_path / 'b.db'}")
    try:
        Base.metadata.create_all(eng)
        with eng.begin() as conn:
            conn.execute(sa.text(
                "INSERT INTO scores (id, project_id, trace_id, name, value, source, label, dedup_key, simulated, "
                "created_at) VALUES ('s1', 'p', 't', 'n', 1.0, 'llm', 'heuristic', 'online:e:t:s', false, "
                "CURRENT_TIMESTAMP)"))
        _run(eng, rev12.upgrade)
        with eng.connect() as conn:
            row = conn.execute(sa.text("SELECT judge_kind, simulated FROM scores WHERE id = 's1'")).one()
        assert (row[0], bool(row[1])) == ("heuristic", True)
        _run(eng, rev12.downgrade)  # nothing to undo
    finally:
        eng.dispose()
