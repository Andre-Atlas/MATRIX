"""Tests for Alembic revision 0010 (`20261217_0010_ciclo3_tudo_local.py`) as a whole.

The fragment tests (`test_l7_*`, `test_l2_*`, `test_l4_*`, `test_l6_*`) cover each part; here the four run
together: `0009 -> 0010 -> 0009 -> 0010` with rows in every table they touch, the data fixes, the
discarded rows reported by the downgrade, and the whole schema against the models at head, on SQLite
and on PostgreSQL (real Alembic chain, when `MATRIX_TEST_DATABASE_URL` is set).

T-8: the rows are seeded as 0010-era code wrote them (a run of the `inspect` backend with its engine info,
a real `lm_eval` benchmark, a gateway log `CANCELLED`), so what the downgrade does to them is pinned.
"""

from __future__ import annotations

import importlib.util
import json
import logging
from contextlib import contextmanager
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.operations import Operations
from migration_helpers import (
    HEAD,
    PG_URL,
    alembic_cfg,
    db_revision,
    later_column_fragments,
    private_pg_schema,
)

from matrix_server.storage import models  # noqa: F401 - register every table on Base.metadata
from matrix_server.storage.db import Base, make_engine

SERVER_DIR = Path(__file__).resolve().parents[1]
REV_0010 = SERVER_DIR / "migrations" / "versions" / "20261217_0010_ciclo3_tudo_local.py"
REV_0011 = SERVER_DIR / "migrations" / "versions" / "20261217_0011_ciclo4.py"
NEW_TABLES = {"data_sets", "data_set_versions", "data_set_files", "data_set_tags", "gateway_virtual_keys"}
SAFETY_COLUMNS = {"message", "error_count", "not_tested_count", "config", "job_id", "finished_at"}


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _rev():
    return _load(REV_0010, "rev_0010_ciclo3_tudo_local")


def _rev_0011():
    return _load(REV_0011, "rev_0011_ciclo4")


def _run(eng: sa.Engine, fn) -> None:
    with eng.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        fn()


def _diff(eng: sa.Engine) -> list:
    with eng.connect() as conn:
        return compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)


def _seed_0009(conn: sa.Connection) -> None:
    """Rows written by 0009 code: a sandbox run with explicit null limits and old safety scans."""
    conn.execute(sa.text("INSERT INTO projects (id, name, created_at) VALUES ('p1', 'p', CURRENT_TIMESTAMP)"))
    conn.execute(
        sa.text(
            "INSERT INTO sandbox_runs (id, project_id, name, runner_backend, solver_config, scorer_config, "
            "sandbox_policy, status, simulated, total_tasks, passed_tasks, total_tokens, total_cost_usd, "
            "created_at) VALUES ('sr-old', 'p1', 'r', 'docker', '{}', '{}', :pol, 'completed', false, 0, 0, 0, 0, "
            "CURRENT_TIMESTAMP)"
        ),
        {"pol": json.dumps({"network_mode": "none", "max_steps": None, "task_timeout_seconds": None})},
    )
    for scan_id, status, total, score in (("sc-empty", "passed", 0, 100.0), ("sc-judged", "failed", 4, 40.0)):
        conn.execute(
            sa.text(
                "INSERT INTO safety_scans (id, project_id, status, global_score, simulated, total_probes, "
                "passed_count, failed_count, categories_summary, findings, created_at) "
                "VALUES (:id, 'p1', :status, :score, false, :total, :total, 0, '{}', '[]', CURRENT_TIMESTAMP)"
            ),
            {"id": scan_id, "status": status, "score": score, "total": total},
        )


def _seed_0010(conn: sa.Connection) -> None:
    """Rows only 0010 code writes: a data-set with a version, its lineage edge, a virtual key, engine info,
    an L6 scan."""
    conn.execute(sa.text(
        "INSERT INTO data_sets (id, project_id, name, kind, created_at) "
        "VALUES ('d1', 'p1', 'corpus', 'files', CURRENT_TIMESTAMP)"))
    conn.execute(sa.text(
        "INSERT INTO data_set_versions (id, project_id, data_set_id, version, manifest_sha256, file_count, "
        "total_bytes, source_type, created_at) VALUES ('v1', 'p1', 'd1', 1, :h, 1, 3, 'upload', CURRENT_TIMESTAMP)"),
        {"h": "0" * 64})
    conn.execute(sa.text(
        "INSERT INTO data_set_files (version_id, path, project_id, sha256, size) VALUES ('v1', 'a', 'p1', :h, 3)"),
        {"h": "1" * 64})
    conn.execute(sa.text(
        "INSERT INTO mlops_artifact_lineage (id, project_id, source_type, source_id, target_type, target_id, "
        "relation, metadata, created_at) VALUES ('e1', 'p1', 'data_set_version', 'v1', 'run', 'r1', "
        "'trained_on', '{}', CURRENT_TIMESTAMP)"))
    conn.execute(sa.text(
        "INSERT INTO gateway_virtual_keys (id, project_id, name, prefix, key_hash, created_at) "
        "VALUES ('k1', 'p1', 'ci', 'abcd1234', :h, CURRENT_TIMESTAMP)"), {"h": "2" * 64})
    conn.execute(sa.text("UPDATE sandbox_runs SET engine_info = :e WHERE id = 'sr-old'"),
                 {"e": json.dumps({"engine": "inspect"})})
    conn.execute(
        sa.text(
            "INSERT INTO safety_scans (id, project_id, status, global_score, simulated, total_probes, passed_count, "
            "failed_count, categories_summary, findings, created_at, config, job_id, error_count) "
            "VALUES ('sc-l6', 'p1', 'error', NULL, false, 3, 0, 0, '{}', '[]', CURRENT_TIMESTAMP, :cfg, 'j1', 3)"
        ),
        {"cfg": json.dumps({"probe_ids": ["a"]})},
    )
    # T-8: what only 0010 code writes in tables 0009 already had.
    conn.execute(
        sa.text(
            "INSERT INTO sandbox_runs (id, project_id, name, runner_backend, solver_config, scorer_config, "
            "sandbox_policy, status, simulated, total_tasks, passed_tasks, total_tokens, total_cost_usd, engine_info, "
            "created_at) VALUES ('sr-inspect', 'p1', 'i', 'inspect', '{}', '{}', '{}', 'completed', false, 1, 1, 0, 0, "
            ":e, CURRENT_TIMESTAMP)"
        ),
        {"e": json.dumps({"engine": "inspect", "executed": True})},
    )
    conn.execute(
        sa.text(
            "INSERT INTO benchmark_runs (id, project_id, name, suite, tasks, runner_backend, runner_config, eval_mode, "
            "num_fewshot, target_model, status, summary_metrics, simulated, created_at) VALUES ('br-real', 'p1', 'b', "
            "'lm_eval', '[\"gsm8k\"]', 'lm_eval', '{}', 'generate_until', 0, 'm', 'completed', '{}', false, "
            "CURRENT_TIMESTAMP)"
        )
    )
    conn.execute(
        sa.text(
            "INSERT INTO benchmark_task_results (id, project_id, benchmark_run_id, task_name, modality, eval_mode, "
            "num_fewshot, sample_count, primary_metric, primary_score, metrics, simulated, created_at) VALUES "
            "('bt-real', 'p1', 'br-real', 'gsm8k', 'text', 'generate_until', 0, 5, 'exact_match', 0.6, '{}', false, "
            "CURRENT_TIMESTAMP)"
        )
    )
    conn.execute(
        sa.text(
            "INSERT INTO gateway_requests (id, project_id, ts, route, model, provider, status, latency_ms, input_tokens, "
            "output_tokens, cost_usd, cache_hit, simulated) VALUES ('g-cut', 'p1', CURRENT_TIMESTAMP, "
            "'/api/v1/gateway/chat/completions', 'm', 'local', 'CANCELLED', 12.0, 3, 1, 0, false, false)"
        )
    )


def _assert_0010_rows_kept(eng: sa.Engine) -> None:
    """T-8: the 0010-era rows outlive the downgrade unchanged (0009 code keeps them as they are: a queued
    `inspect` run would fail there with "Unsupported sandbox runner_backend", the `CANCELLED` status fits
    the 24-character column), and a later upgrade leaves them alone."""
    with eng.connect() as conn:
        assert conn.execute(sa.text(
            "SELECT runner_backend, status, simulated FROM sandbox_runs WHERE id = 'sr-inspect'")).one() == (
            "inspect", "completed", False)
        assert [bool(v) for v in conn.execute(sa.text(
            "SELECT r.simulated, t.simulated FROM benchmark_runs r JOIN benchmark_task_results t "
            "ON t.benchmark_run_id = r.id WHERE r.id = 'br-real'")).one()] == [False, False]
        assert conn.execute(sa.text("SELECT status FROM gateway_requests WHERE id = 'g-cut'")).scalar_one() == "CANCELLED"


def _assert_upgraded(eng: sa.Engine, *, after_round_trip: bool = False) -> None:
    insp = sa.inspect(eng)
    assert NEW_TABLES <= set(insp.get_table_names())
    assert SAFETY_COLUMNS <= {c["name"] for c in insp.get_columns("safety_scans")}
    with eng.connect() as conn:
        raw = conn.execute(sa.text("SELECT sandbox_policy FROM sandbox_runs WHERE id = 'sr-old'")).scalar_one()
        assert (json.loads(raw) if isinstance(raw, str) else raw) == {"network_mode": "none"}
        rows = {
            r[0]: (r[1], r[2], bool(r[3]))
            for r in conn.execute(sa.text("SELECT id, status, global_score, simulated FROM safety_scans"))
        }
    assert rows["sc-empty"] == ("not_evaluated", None, True)  # an empty pass no model backed
    assert rows["sc-judged"] == ("failed", 40.0, True)  # judged on caller text: kept, labelled simulated
    if after_round_trip:
        # The downgrade dropped `config`, the only mark of an L6 scan, so the next upgrade treats the row as
        # pre-L6: labelled simulated (the safe direction), its status and score untouched.
        assert rows["sc-l6"] == ("error", None, True)
    else:
        assert "sc-l6" not in rows


def _assert_downgraded(eng: sa.Engine) -> None:
    insp = sa.inspect(eng)
    assert not NEW_TABLES & set(insp.get_table_names())
    assert not SAFETY_COLUMNS & {c["name"] for c in insp.get_columns("safety_scans")}
    assert "engine_info" not in {c["name"] for c in insp.get_columns("sandbox_runs")}
    with eng.connect() as conn:
        assert conn.execute(sa.text("SELECT count(*) FROM mlops_artifact_lineage")).scalar_one() == 0
        scans = dict(conn.execute(sa.text("SELECT id, status FROM safety_scans")).all())
        assert scans == {"sc-empty": "not_evaluated", "sc-judged": "failed", "sc-l6": "error"}
        assert conn.execute(sa.text("SELECT count(*) FROM sandbox_runs")).scalar_one() == 2
    _assert_0010_rows_kept(eng)


class _Records(logging.Handler):
    """Collects the migration log on its own logger (with `alembic_cfg(url, ini=False)`: the `fileConfig` of
    `alembic.ini` would remove this handler)."""

    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@contextmanager
def _migration_log():
    logger = logging.getLogger("alembic.runtime.migration")
    handler = _Records()
    logger.addHandler(handler)
    try:
        yield handler
    finally:
        logger.removeHandler(handler)


def _assert_discard_log(log: _Records, *, l6_columns: int = 2) -> None:
    lines = [r.getMessage() for r in log.records if "downgrade 0010 -> 0009 discards" in r.getMessage()]
    assert len(lines) == 1, lines
    for part in ("data_sets=1", "data_set_versions=1", "data_set_files=1", "(data_set_version edges)=1",
                 "gateway_virtual_keys=1", "sandbox_runs.engine_info=2", f"safety_scans (L6 columns)={l6_columns}"):
        assert part in lines[0], lines[0]
    assert "data_set_tags" not in lines[0]  # only what is there is reported


def test_0010_roundtrip_sqlite(tmp_path):
    rev, rev_0011 = _rev(), _rev_0011()

    later = later_column_fragments()

    def to_head() -> None:
        _run(eng, rev.upgrade)
        _run(eng, rev_0011.upgrade)
        for fragment in later:
            _run(eng, fragment.upgrade)

    def to_0010() -> None:
        for fragment in reversed(later):
            _run(eng, fragment.downgrade)
        _run(eng, rev_0011.downgrade)

    eng = make_engine(f"sqlite:///{tmp_path / 'mig_0010.db'}")
    try:
        Base.metadata.create_all(eng)  # head schema; downgrading 0011 and 0010 gives the exact 0009 SQLite schema
        to_0010()
        _run(eng, rev.downgrade)
        with eng.begin() as conn:
            _seed_0009(conn)
        to_head()
        _assert_upgraded(eng)
        assert _diff(eng) == []
        to_0010()  # back to 0010, where 0010 code writes its rows
        with eng.begin() as conn:
            _seed_0010(conn)
        with _migration_log() as log:
            _run(eng, rev.downgrade)
        _assert_discard_log(log)
        _assert_downgraded(eng)
        to_head()  # again
        _assert_upgraded(eng, after_round_trip=True)
        _assert_0010_rows_kept(eng)
        assert _diff(eng) == []
    finally:
        eng.dispose()


def test_empty_downgrade_reports_nothing(tmp_path):
    rev = _rev()
    eng = make_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    try:
        Base.metadata.create_all(eng)
        with _migration_log() as log:
            _run(eng, _rev_0011().downgrade)
            _run(eng, rev.downgrade)
        assert not [r for r in log.records if "discards" in r.getMessage()]
    finally:
        eng.dispose()


@pytest.mark.skipif(not PG_URL, reason="MATRIX_TEST_DATABASE_URL not set")
def test_0010_real_alembic_chain_postgres():
    with private_pg_schema("m10") as url:
        cfg = alembic_cfg(url, ini=False)
        eng = make_engine(url)
        try:
            command.upgrade(cfg, "head")  # from an empty schema
            assert db_revision(eng) == HEAD and _diff(eng) == []
            command.downgrade(cfg, "0009")
            assert db_revision(eng) == "0009"
            with eng.begin() as conn:
                _seed_0009(conn)
            command.upgrade(cfg, "head")
            _assert_upgraded(eng)
            assert _diff(eng) == []
            command.downgrade(cfg, "0010")  # 0010 code writes its rows at 0010
            with eng.begin() as conn:
                _seed_0010(conn)
            with _migration_log() as log:
                command.downgrade(cfg, "0009")
            # Through head, 0014's P-11 fix gave the old unjudged scan a `message`: one more L6 value dropped.
            _assert_discard_log(log, l6_columns=3)
            _assert_downgraded(eng)
            command.upgrade(cfg, "head")
            assert db_revision(eng) == HEAD
            _assert_upgraded(eng, after_round_trip=True)
            _assert_0010_rows_kept(eng)
            assert _diff(eng) == []
        finally:
            eng.dispose()
