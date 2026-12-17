"""The L4 migration fragment (`l4_sandboxes.py`) applied over the current schema (head 0009)."""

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
FRAGMENT = SERVER_DIR / "migrations" / "fragments" / "l4_sandboxes.py"
PG_URL = os.environ.get("MATRIX_TEST_DATABASE_URL")


def _fragment():
    spec = importlib.util.spec_from_file_location("l4_sandboxes", FRAGMENT)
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


def _schema_0009(engine: sa.Engine, url: str) -> None:
    """Head 0009: `alembic upgrade head` on PostgreSQL; on SQLite the models without the L4 column."""
    if engine.dialect.name == "postgresql":
        command.upgrade(_alembic_cfg(url, SERVER_DIR / "migrations"), "head")
        return
    Base.metadata.create_all(engine)
    _apply(engine, lambda: _drop_engine_info())


def _drop_engine_info() -> None:
    from alembic import op  # bound by `Operations.context` in `_apply`

    with op.batch_alter_table("sandbox_runs") as batch:
        batch.drop_column("engine_info")


def _columns(engine: sa.Engine) -> list[str]:
    return [c["name"] for c in sa.inspect(engine).get_columns("sandbox_runs")]


def _diffs(engine: sa.Engine) -> list:
    def include(obj, name, type_, reflected, compare_to) -> bool:
        table = name if type_ == "table" else getattr(getattr(obj, "table", None), "name", None)
        return table == "sandbox_runs"

    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"include_object": include, "compare_type": True})
        return compare_metadata(ctx, Base.metadata)


def _insert_run(conn, run_id: str, policy) -> None:
    conn.execute(
        sa.text(
            "INSERT INTO sandbox_runs (id, project_id, name, runner_backend, solver_config, scorer_config, "
            "sandbox_policy, status, simulated, total_tasks, passed_tasks, total_tokens, total_cost_usd, "
            "created_at) VALUES (:id, 'p1', 'r', 'docker', '{}', '{}', :pol, 'queued', false, 0, 0, 0, 0, "
            "CURRENT_TIMESTAMP)"
        ),
        {"id": run_id, "pol": json.dumps(policy)},
    )


def _policy(conn, run_id: str):
    raw = conn.execute(sa.text("SELECT sandbox_policy FROM sandbox_runs WHERE id = :id"), {"id": run_id}).scalar_one()
    return json.loads(raw) if isinstance(raw, str) else raw


@pytest.fixture(params=["sqlite", "postgres"])
def engine(request, tmp_path):
    if request.param == "sqlite":
        url = f"sqlite:///{tmp_path}/l4.db"
        eng = make_engine(url)
        yield eng, url
        eng.dispose()
        return
    if not PG_URL:
        pytest.skip("MATRIX_TEST_DATABASE_URL not set")
    schema = f"l4m_{uuid.uuid4().hex[:10]}"  # private schema: parallel runs share the database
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


def test_fragment_adds_engine_info_matching_the_models_and_round_trips(engine):
    eng, url = engine
    fragment = _fragment()
    _schema_0009(eng, url)
    before = _columns(eng)
    assert "engine_info" not in before and "sandbox_policy" in before

    _apply(eng, fragment.upgrade)
    assert _columns(eng) == [*before, "engine_info"]
    assert _diffs(eng) == []  # same as the SQLAlchemy model

    with eng.begin() as conn:
        _insert_run(conn, "r1", {})
        conn.execute(sa.text("UPDATE sandbox_runs SET engine_info = :e WHERE id = 'r1'"),
                     {"e": json.dumps({"engine": "inspect", "executed": True})})

    _apply(eng, fragment.downgrade)
    assert _columns(eng) == before
    with eng.connect() as conn:  # the row survives the downgrade
        assert conn.execute(sa.text("SELECT count(*) FROM sandbox_runs")).scalar_one() == 1
    _apply(eng, fragment.upgrade)  # re-applicable after a downgrade
    assert _diffs(eng) == []
    _apply(eng, fragment.downgrade)


def test_upgrade_removes_only_null_limit_keys(engine):
    eng, url = engine
    fragment = _fragment()
    _schema_0009(eng, url)
    with eng.begin() as conn:
        _insert_run(conn, "nulls", {"network_mode": "none", "task_timeout_seconds": None, "max_steps": None,
                                    "cpus": 2, "memory": None})
        _insert_run(conn, "clean", {"max_steps": 5, "timeout_seconds": 60})
        _insert_run(conn, "empty", {})
        _insert_run(conn, "other-null", {"note": None})  # not a limit key: left alone
    _apply(eng, fragment.upgrade)
    with eng.connect() as conn:
        assert _policy(conn, "nulls") == {"network_mode": "none", "cpus": 2}
        assert _policy(conn, "clean") == {"max_steps": 5, "timeout_seconds": 60}
        assert _policy(conn, "empty") == {}
        assert _policy(conn, "other-null") == {"note": None}
    with eng.begin() as conn:  # idempotent
        assert fragment._drop_null_limits(conn) == 0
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
    (script / "versions" / "20261201_0010_tmp_l4.py").write_text(
        "import importlib.util\n"
        "revision = '0010tmp'\n"
        "down_revision = '0009'\n"
        "branch_labels = None\n"
        "depends_on = None\n"
        f"_path = {str(FRAGMENT)!r}\n"
        "def _fragment():\n"
        "    spec = importlib.util.spec_from_file_location('tmp_l4', _path)\n"
        "    module = importlib.util.module_from_spec(spec)\n"
        "    spec.loader.exec_module(module)\n"
        "    return module\n"
        "def upgrade():\n"
        "    _fragment().upgrade()\n"
        "def downgrade():\n"
        "    _fragment().downgrade()\n"
    )
    schema = f"l4a_{uuid.uuid4().hex[:10]}"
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
            _insert_run(conn, "legacy", {"max_steps": None})
        command.upgrade(cfg, "head")
        assert version() == "0010tmp" and "engine_info" in _columns(eng) and _diffs(eng) == []
        with eng.connect() as conn:
            assert _policy(conn, "legacy") == {}
        command.downgrade(cfg, "-1")
        assert version() == "0009" and "engine_info" not in _columns(eng)
        command.upgrade(cfg, "head")
        assert version() == "0010tmp" and _diffs(eng) == []
        command.downgrade(cfg, "0009")
    finally:
        eng.dispose()
        with admin.begin() as conn:
            conn.execute(sa.text(f"DROP SCHEMA {schema} CASCADE"))
        admin.dispose()
