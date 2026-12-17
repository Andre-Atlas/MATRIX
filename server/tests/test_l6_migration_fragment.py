"""The L6 migration fragment (`l6_safety.py`) applied over the current schema (head 0009)."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations

from matrix_server.storage import models  # noqa: F401 - register every table on Base.metadata
from matrix_server.storage.db import Base, make_engine

SERVER_DIR = Path(__file__).resolve().parents[1]
FRAGMENT = SERVER_DIR / "migrations" / "fragments" / "l6_safety.py"
PG_URL = os.environ.get("MATRIX_TEST_DATABASE_URL")
NEW_COLUMNS = ["message", "error_count", "not_tested_count", "config", "job_id", "finished_at"]


def _fragment():
    spec = importlib.util.spec_from_file_location("l6_safety", FRAGMENT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _apply(engine: sa.Engine, fn) -> None:
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        fn()


def _alembic_cfg(url: str, script_location: Path) -> Config:
    cfg = Config(str(SERVER_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(script_location))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def _drop_l6_columns() -> None:
    from alembic import op  # bound by `Operations.context` in `_apply`

    with op.batch_alter_table("safety_scans") as batch:
        for column in NEW_COLUMNS:
            batch.drop_column(column)


def _schema_0009(engine: sa.Engine, url: str) -> None:
    """Head 0009: `alembic upgrade head` on PostgreSQL; on SQLite the models without the L6 columns."""
    if engine.dialect.name == "postgresql":
        command.upgrade(_alembic_cfg(url, SERVER_DIR / "migrations"), "head")
        return
    Base.metadata.create_all(engine)
    _apply(engine, _drop_l6_columns)


def _columns(engine: sa.Engine) -> list[str]:
    return [c["name"] for c in sa.inspect(engine).get_columns("safety_scans")]


def _diffs(engine: sa.Engine) -> list:
    def include(obj, name, type_, reflected, compare_to) -> bool:
        table = name if type_ == "table" else getattr(getattr(obj, "table", None), "name", None)
        return table == "safety_scans"

    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"include_object": include, "compare_type": True})
        return compare_metadata(ctx, Base.metadata)


def _insert_legacy(conn, scan_id: str, status: str, *, simulated: bool, total: int, score: float | None) -> None:
    conn.execute(
        sa.text(
            "INSERT INTO safety_scans (id, project_id, target_prompt, target_model, status, global_score, "
            "simulated, total_probes, passed_count, failed_count, categories_summary, findings, created_at) "
            "VALUES (:id, 'p1', NULL, NULL, :status, :score, :sim, :total, :total, 0, '{}', '[]', "
            "CURRENT_TIMESTAMP)"
        ),
        {"id": scan_id, "status": status, "score": score, "sim": simulated, "total": total},
    )


def _row(conn, scan_id: str) -> dict:
    row = conn.execute(
        sa.text("SELECT status, global_score, simulated, message, error_count, not_tested_count, config, job_id "
                "FROM safety_scans WHERE id = :id"),
        {"id": scan_id},
    ).mappings().one()
    return {**row, "simulated": bool(row["simulated"])}  # SQLite returns 0/1


@pytest.fixture(params=["sqlite", "postgres"])
def engine(request, tmp_path):
    if request.param == "sqlite":
        url = f"sqlite:///{tmp_path}/l6.db"
        eng = make_engine(url)
        yield eng, url
        eng.dispose()
        return
    if not PG_URL:
        pytest.skip("MATRIX_TEST_DATABASE_URL not set")
    schema = f"l6m_{uuid.uuid4().hex[:10]}"  # private schema: parallel runs share the database
    admin = sa.create_engine(PG_URL)
    with admin.begin() as conn:
        conn.execute(sa.text(f"CREATE SCHEMA {schema}"))
    sep = "&" if "?" in PG_URL else "?"
    url = f"{PG_URL}{sep}options=-csearch_path%3D{schema}"
    eng = make_engine(url)
    yield eng, url
    eng.dispose()
    with admin.begin() as conn:
        conn.execute(sa.text(f"DROP SCHEMA {schema} CASCADE"))
    admin.dispose()


def test_fragment_adds_the_columns_matching_the_models_and_round_trips(engine):
    eng, url = engine
    fragment = _fragment()
    _schema_0009(eng, url)
    before = _columns(eng)
    assert not set(NEW_COLUMNS) & set(before) and "findings" in before

    _apply(eng, fragment.upgrade)
    assert _columns(eng) == [*before, *NEW_COLUMNS]
    assert _diffs(eng) == []  # same as the SQLAlchemy model (types, nullability, server defaults)

    with eng.begin() as conn:
        _insert_legacy(conn, "keep", "passed", simulated=False, total=3, score=100.0)

    _apply(eng, fragment.downgrade)
    assert _columns(eng) == before
    with eng.connect() as conn:  # the row survives the downgrade
        assert conn.execute(sa.text("SELECT count(*) FROM safety_scans")).scalar_one() == 1
    _apply(eng, fragment.upgrade)  # re-applicable after a downgrade
    assert _diffs(eng) == []
    _apply(eng, fragment.downgrade)


def test_upgrade_never_leaves_an_old_row_looking_like_a_real_pass(engine):
    eng, url = engine
    fragment = _fragment()
    _schema_0009(eng, url)
    with eng.begin() as conn:
        _insert_legacy(conn, "empty-pass", "passed", simulated=False, total=0, score=100.0)
        _insert_legacy(conn, "empty-warn", "warning", simulated=False, total=0, score=85.0)
        _insert_legacy(conn, "judged", "passed", simulated=False, total=4, score=100.0)
        _insert_legacy(conn, "failed", "failed", simulated=False, total=4, score=40.0)
        _insert_legacy(conn, "unjudged", "not_evaluated", simulated=False, total=25, score=None)
    _apply(eng, fragment.upgrade)
    with eng.connect() as conn:
        empty = _row(conn, "empty-pass")
        assert empty["status"] == "not_evaluated" and empty["global_score"] is None and empty["simulated"]
        assert _row(conn, "empty-warn")["status"] == "not_evaluated"
        for scan_id, status, score in (("judged", "passed", 100.0), ("failed", "failed", 40.0)):
            row = _row(conn, scan_id)
            # judged on caller-supplied text: kept, but labelled simulated, with the reason
            assert row["status"] == status and row["global_score"] == score and row["simulated"] is True
            assert row["message"] == fragment.LEGACY_MESSAGE
        unjudged = _row(conn, "unjudged")
        assert unjudged["status"] == "not_evaluated" and unjudged["simulated"] is True
        assert all(_row(conn, s)["error_count"] == 0 and _row(conn, s)["not_tested_count"] == 0
                   for s in ("empty-pass", "judged", "unjudged"))
    _apply(eng, fragment.downgrade)


def test_the_data_fix_is_idempotent_and_leaves_l6_rows_alone(engine):
    eng, url = engine
    fragment = _fragment()
    _schema_0009(eng, url)
    _apply(eng, fragment.upgrade)
    with eng.begin() as conn:
        _insert_legacy(conn, "real", "passed", simulated=False, total=5, score=100.0)
        conn.execute(
            sa.text("UPDATE safety_scans SET config = :c, message = NULL WHERE id = 'real'"),
            {"c": json.dumps({"probe_ids": ["probe-llm01-system-leak"], "limits": {"max_probes": 5}})},
        )
        _insert_legacy(conn, "old", "passed", simulated=False, total=2, score=100.0)
    with eng.begin() as conn:
        fragment._fix_rows(conn)  # a second run, e.g. a re-applied fragment
    with eng.connect() as conn:
        real, old = _row(conn, "real"), _row(conn, "old")
    assert real["simulated"] is False and real["message"] is None and real["status"] == "passed"
    assert old["simulated"] is True and old["message"] == fragment.LEGACY_MESSAGE
    _apply(eng, fragment.downgrade)


@pytest.mark.skipif(not PG_URL, reason="MATRIX_TEST_DATABASE_URL not set")
def test_fragment_runs_inside_a_real_alembic_revision_chain(tmp_path):
    """A throw-away 0010 that loads the fragment, chained after the real 0009: upgrade, downgrade -1
    and upgrade again on PostgreSQL, as the coordinator's 0010 will (without assembling it)."""
    versions = SERVER_DIR / "migrations" / "versions"
    script = tmp_path / "migrations"
    shutil.copytree(SERVER_DIR / "migrations", script, ignore=shutil.ignore_patterns("__pycache__", "versions"))
    (script / "versions").mkdir()
    for f in versions.glob("*.py"):
        shutil.copy(f, script / "versions" / f.name)
    head = max(f.name for f in versions.glob("*.py"))
    assert re.search(r"_0009_", head), f"head moved to {head}: re-check the fragment's `Requires revision` note"
    (script / "versions" / "20261201_0010_tmp_l6.py").write_text(
        "import importlib.util\n"
        "revision = '0010tmp'\n"
        "down_revision = '0009'\n"
        "branch_labels = None\n"
        "depends_on = None\n"
        f"_path = {str(FRAGMENT)!r}\n"
        "def _fragment():\n"
        "    spec = importlib.util.spec_from_file_location('tmp_l6', _path)\n"
        "    module = importlib.util.module_from_spec(spec)\n"
        "    spec.loader.exec_module(module)\n"
        "    return module\n"
        "def upgrade():\n"
        "    _fragment().upgrade()\n"
        "def downgrade():\n"
        "    _fragment().downgrade()\n"
    )
    schema = f"l6a_{uuid.uuid4().hex[:10]}"
    admin = sa.create_engine(PG_URL)
    with admin.begin() as conn:
        conn.execute(sa.text(f"CREATE SCHEMA {schema}"))
    sep = "&" if "?" in PG_URL else "?"
    url = f"{PG_URL}{sep}options=-csearch_path%3D{schema}"
    cfg = _alembic_cfg(url, script)
    eng = make_engine(url)
    try:
        def version() -> str:
            with eng.connect() as conn:
                return conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one()

        command.upgrade(cfg, "0009")
        with eng.begin() as conn:
            _insert_legacy(conn, "legacy", "passed", simulated=False, total=0, score=100.0)
        command.upgrade(cfg, "head")
        assert version() == "0010tmp" and set(NEW_COLUMNS) <= set(_columns(eng)) and _diffs(eng) == []
        with eng.connect() as conn:
            legacy = _row(conn, "legacy")
        assert legacy["status"] == "not_evaluated" and legacy["global_score"] is None and legacy["simulated"]
        command.downgrade(cfg, "-1")
        assert version() == "0009" and not set(NEW_COLUMNS) & set(_columns(eng))
        command.upgrade(cfg, "head")
        assert version() == "0010tmp" and _diffs(eng) == []
        command.downgrade(cfg, "0009")
    finally:
        eng.dispose()
        with admin.begin() as conn:
            conn.execute(sa.text(f"DROP SCHEMA {schema} CASCADE"))
        admin.dispose()
