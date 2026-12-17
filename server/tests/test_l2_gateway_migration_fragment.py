"""The L2 migration fragment (`l2_gateway.py`) applied over the current schema (head 0009)."""

from __future__ import annotations

import importlib.util
import os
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
FRAGMENT = SERVER_DIR / "migrations" / "fragments" / "l2_gateway.py"
PG_URL = os.environ.get("MATRIX_TEST_DATABASE_URL")


def _fragment():
    spec = importlib.util.spec_from_file_location("l2_gateway", FRAGMENT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _current_schema(engine: sa.Engine, url: str, fragment) -> None:
    """Head 0009 (`alembic upgrade head`) on PostgreSQL; every other model table on SQLite."""
    if engine.dialect.name == "postgresql":
        cfg = Config(str(SERVER_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(SERVER_DIR / "migrations"))
        cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
        command.upgrade(cfg, "head")
        return
    tables = [t for t in Base.metadata.sorted_tables if t.name not in fragment.TABLES]
    Base.metadata.create_all(engine, tables=tables)


def _apply(engine: sa.Engine, fn) -> None:
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        fn()


def _diffs(engine: sa.Engine, tables: tuple[str, ...]) -> list:
    def include(obj, name, type_, reflected, compare_to) -> bool:
        table = name if type_ == "table" else getattr(getattr(obj, "table", None), "name", None)
        return table in tables

    with engine.connect() as conn:
        ctx = MigrationContext.configure(
            conn, opts={"include_object": include, "compare_type": True, "compare_server_default": False}
        )
        return compare_metadata(ctx, Base.metadata)


def _snapshot(eng: sa.Engine) -> dict:
    insp = sa.inspect(eng)
    out = {}
    for table in sorted(insp.get_table_names()):
        out[table] = {
            "columns": [(c["name"], str(c["type"]), c["nullable"]) for c in insp.get_columns(table)],
            "indexes": sorted((i["name"], tuple(i["column_names"]), bool(i["unique"])) for i in insp.get_indexes(table)),
            "fks": sorted(
                (tuple(f["constrained_columns"]), f["referred_table"], f.get("options", {}).get("ondelete"))
                for f in insp.get_foreign_keys(table)
            ),
        }
    return out


@pytest.fixture(params=["sqlite", "postgres"])
def engine(request, tmp_path):
    if request.param == "sqlite":
        url = f"sqlite:///{tmp_path}/l2.db"
        eng = make_engine(url)
        yield eng, url
        eng.dispose()
        return
    if not PG_URL:
        pytest.skip("MATRIX_TEST_DATABASE_URL not set")
    schema = f"l2m_{uuid.uuid4().hex[:10]}"  # private schema: parallel runs share the database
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


def test_fragment_matches_models_round_trips_and_touches_nothing_else(engine):
    eng, url = engine
    fragment = _fragment()
    _current_schema(eng, url, fragment)
    before = _snapshot(eng)
    assert "projects" in before and "gateway_requests" in before and not set(before) & set(fragment.TABLES)

    _apply(eng, fragment.upgrade)
    during = _snapshot(eng)
    assert set(during) - set(before) == set(fragment.TABLES)
    assert {t: during[t] for t in before} == before
    assert _diffs(eng, fragment.TABLES) == []  # same schema as the SQLAlchemy model
    assert during["gateway_virtual_keys"]["fks"] == [
        (("created_by",), "users", "SET NULL"),
        (("project_id",), "projects", "CASCADE"),
    ]

    with eng.begin() as conn:
        conn.execute(sa.text("INSERT INTO projects (id, name, created_at) VALUES ('p1', 'p', CURRENT_TIMESTAMP)"))
        conn.execute(sa.text(
            "INSERT INTO gateway_virtual_keys (id, project_id, name, prefix, key_hash, created_at) "
            "VALUES ('k1', 'p1', 'ci', 'abcd1234', :h, CURRENT_TIMESTAMP)"), {"h": "0" * 64})
        row = conn.execute(sa.text(
            "SELECT spent_usd, spent_tokens, request_count FROM gateway_virtual_keys WHERE id = 'k1'")).one()
        assert (float(row[0]), int(row[1]), int(row[2])) == (0.0, 0, 0)  # server defaults
    with eng.begin() as conn, pytest.raises(sa.exc.IntegrityError):  # prefix is unique
        conn.execute(sa.text(
            "INSERT INTO gateway_virtual_keys (id, project_id, name, prefix, key_hash, created_at) "
            "VALUES ('k2', 'p1', 'ci', 'abcd1234', :h, CURRENT_TIMESTAMP)"), {"h": "1" * 64})
    with eng.begin() as conn:  # deleting the project cascades to its keys
        if eng.dialect.name == "sqlite":
            conn.execute(sa.text("PRAGMA foreign_keys=ON"))
        conn.execute(sa.text("DELETE FROM projects WHERE id = 'p1'"))
        assert conn.execute(sa.text("SELECT count(*) FROM gateway_virtual_keys")).scalar_one() == 0

    _apply(eng, fragment.downgrade)
    assert _snapshot(eng) == before
    _apply(eng, fragment.upgrade)  # re-applicable after a downgrade
    assert _diffs(eng, fragment.TABLES) == []
    _apply(eng, fragment.downgrade)
