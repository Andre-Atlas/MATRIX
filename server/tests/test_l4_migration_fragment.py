"""The L4 migration fragment (`l4_sandboxes.py`, assembled into revision 0010) over the 0009
schema, and revision 0010 in the real Alembic chain."""

from __future__ import annotations

import importlib.util
import json
import os
import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.operations import Operations
from migration_helpers import HEAD, alembic_cfg, db_revision, private_pg_schema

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


def _schema_0009(engine: sa.Engine, url: str) -> None:
    """Revision 0009: `alembic upgrade 0009` on PostgreSQL; on SQLite the models without the L4 column."""
    if engine.dialect.name == "postgresql":
        command.upgrade(alembic_cfg(url), "0009")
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
def test_postgres_cleanup_is_one_statement_not_a_loop():
    """P-10: on PostgreSQL the clean-up is a set-based UPDATE, so the statement count does not grow with
    the rows (the loop took ~20 s per 100k rows under `ADD COLUMN`'s exclusive lock). A policy stored as a
    JSON string holding the JSON text is still cleaned (the Python fallback, on those rows only)."""
    with private_pg_schema("l4p") as url:
        eng = make_engine(url)
        try:
            _check_set_based_cleanup(eng, url)
        finally:
            eng.dispose()


def _check_set_based_cleanup(eng: sa.Engine, url: str) -> None:
    fragment = _fragment()
    _schema_0009(eng, url)
    with eng.begin() as conn:
        for i in range(40):
            _insert_run(conn, f"n{i}", {"max_steps": None, "cpus": i, "note": None})
        conn.execute(
            sa.text("UPDATE sandbox_runs SET sandbox_policy = to_json(CAST(:t AS text)) WHERE id = 'n0'"),
            {"t": json.dumps({"memory": None, "cpus": 0})},
        )
        # `\u0000` in a `json` value cannot be cast to `jsonb`: that row takes the Python fallback.
        _insert_run(conn, "nul", {"note": "a\u0000b", "max_steps": None, "cpus": 3})
    statements: list[str] = []

    def _count(_conn, _cursor, statement, *_args) -> None:
        statements.append(statement)

    sa.event.listen(eng, "before_cursor_execute", _count)
    try:
        with eng.begin() as conn:
            assert fragment._drop_null_limits(conn) == 41
    finally:
        sa.event.remove(eng, "before_cursor_execute", _count)
    assert sum(s.lstrip().upper().startswith("UPDATE") for s in statements) <= 3, statements
    with eng.connect() as conn:
        assert _policy(conn, "n1") == {"cpus": 1, "note": None}  # only limit keys go
        assert _policy(conn, "n0") == {"cpus": 0}
        assert _policy(conn, "nul") == {"note": "a\u0000b", "cpus": 3}
    with eng.begin() as conn:
        assert fragment._drop_null_limits(conn) == 0


def test_offline_sql_of_the_fragment_is_one_update():
    """`alembic upgrade --sql` cannot run the Python loop; the PostgreSQL statement is emitted instead."""
    import io

    from sqlalchemy.dialects import postgresql

    buf = io.StringIO()
    ctx = MigrationContext.configure(dialect=postgresql.dialect(), opts={"as_sql": True, "output_buffer": buf})
    with Operations.context(ctx):
        _fragment().upgrade()
    sql = buf.getvalue()
    assert "ADD COLUMN engine_info JSON" in sql
    assert "json_each(r.sandbox_policy)" in sql and "::jsonb - ARRAY(" in sql


@pytest.mark.skipif(not PG_URL, reason="MATRIX_TEST_DATABASE_URL not set")
def test_revision_0010_in_the_real_alembic_chain():
    """The real revision 0010 on PostgreSQL: `upgrade head` from an empty schema; and from 0009 with an old
    run whose policy holds null limits: `upgrade head` cleans it, `downgrade 0009` drops `engine_info` and
    keeps the run, `upgrade head` again matches the models."""
    with private_pg_schema("l4a") as url:
        cfg = alembic_cfg(url)
        eng = make_engine(url)
        try:
            command.upgrade(cfg, "head")
            assert db_revision(eng) == HEAD and "engine_info" in _columns(eng) and _diffs(eng) == []
            command.downgrade(cfg, "0009")
            assert db_revision(eng) == "0009" and "engine_info" not in _columns(eng)
            with eng.begin() as conn:
                _insert_run(conn, "legacy", {"max_steps": None, "task_timeout_seconds": None, "cpus": 1})
            command.upgrade(cfg, "head")
            assert db_revision(eng) == HEAD and _diffs(eng) == []
            with eng.connect() as conn:
                assert _policy(conn, "legacy") == {"cpus": 1}
            with eng.begin() as conn:
                conn.execute(sa.text("UPDATE sandbox_runs SET engine_info = :e WHERE id = 'legacy'"),
                             {"e": json.dumps({"engine": "inspect"})})
            command.downgrade(cfg, "0009")
            assert "engine_info" not in _columns(eng)
            with eng.connect() as conn:
                assert _policy(conn, "legacy") == {"cpus": 1}  # the removed null keys are not restored
            command.upgrade(cfg, "head")
            assert db_revision(eng) == HEAD and _diffs(eng) == []
        finally:
            eng.dispose()
