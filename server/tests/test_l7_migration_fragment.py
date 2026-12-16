"""The L7 migration fragment (`l7_data_sets.py`) applied over the current schema (head 0009)."""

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
FRAGMENT = SERVER_DIR / "migrations" / "fragments" / "l7_data_sets.py"
PG_URL = os.environ.get("MATRIX_TEST_DATABASE_URL")


def _fragment():
    spec = importlib.util.spec_from_file_location("l7_data_sets", FRAGMENT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _current_schema(engine: sa.Engine, url: str, fragment) -> None:
    """The schema at head 0009: `alembic upgrade head` on PostgreSQL (the migrations are not
    SQLite-compatible), every other table of the models on SQLite."""
    if engine.dialect.name == "postgresql":
        _alembic_head(url)
        return
    tables = [t for t in Base.metadata.sorted_tables if t.name not in fragment.TABLES]
    Base.metadata.create_all(engine, tables=tables)


def _alembic_head(url: str) -> None:
    cfg = Config(str(SERVER_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVER_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(cfg, "head")


def _apply(engine: sa.Engine, fn) -> None:
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        fn()


def _l7_diffs(engine: sa.Engine, tables: tuple[str, ...]) -> list:
    def include(obj, name, type_, reflected, compare_to) -> bool:
        table = name if type_ == "table" else getattr(getattr(obj, "table", None), "name", None)
        return table in tables

    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"include_object": include, "compare_type": True})
        return compare_metadata(ctx, Base.metadata)


@pytest.fixture(params=["sqlite", "postgres"])
def engine(request, tmp_path):
    if request.param == "sqlite":
        eng = make_engine(f"sqlite:///{tmp_path}/l7.db")
        url = f"sqlite:///{tmp_path}/l7.db"
        yield eng, url
        eng.dispose()
        return
    if not PG_URL:
        pytest.skip("MATRIX_TEST_DATABASE_URL not set")
    schema = f"l7m_{uuid.uuid4().hex[:10]}"  # private schema: parallel runs share the database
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


def test_fragment_over_head_0009_matches_models_and_round_trips(engine):
    eng, url = engine
    fragment = _fragment()
    _current_schema(eng, url, fragment)  # revision 0009
    tables = set(sa.inspect(eng).get_table_names())
    assert "projects" in tables and "runs" in tables and not tables & set(fragment.TABLES)

    _apply(eng, fragment.upgrade)
    insp = sa.inspect(eng)
    assert set(fragment.TABLES) <= set(insp.get_table_names())
    assert _l7_diffs(eng, fragment.TABLES) == []  # same schema as the SQLAlchemy models

    with eng.begin() as conn:
        conn.execute(sa.text(
            "INSERT INTO data_sets (id, project_id, name, kind, created_at) "
            "VALUES ('d1', 'p1', 'corpus', 'files', CURRENT_TIMESTAMP)"))
        conn.execute(sa.text(
            "INSERT INTO data_set_versions (id, project_id, data_set_id, version, manifest_sha256, file_count, "
            "total_bytes, source_type, created_at) VALUES ('v1', 'p1', 'd1', 1, :h, 1, 3, 'upload', CURRENT_TIMESTAMP)"),
            {"h": "0" * 64})
        conn.execute(sa.text(
            "INSERT INTO data_set_files (version_id, path, project_id, sha256, size) "
            "VALUES ('v1', 'a/b.txt', 'p1', :h, 3)"), {"h": "1" * 64})
        conn.execute(sa.text(
            "INSERT INTO data_set_tags (data_set_id, tag, project_id, version, updated_at) "
            "VALUES ('d1', 'prod', 'p1', 1, CURRENT_TIMESTAMP)"))
    with eng.begin() as conn, pytest.raises(sa.exc.IntegrityError):  # constraints are in place
        conn.execute(sa.text(
            "INSERT INTO data_sets (id, project_id, name, kind, created_at) "
            "VALUES ('d2', 'p1', 'corpus', 'files', CURRENT_TIMESTAMP)"))
    with eng.begin() as conn:  # deleting the data-set cascades to versions, files and tags
        if eng.dialect.name == "sqlite":
            conn.execute(sa.text("PRAGMA foreign_keys=ON"))
        conn.execute(sa.text("DELETE FROM data_sets WHERE id = 'd1'"))
        for table in ("data_set_versions", "data_set_files", "data_set_tags"):
            assert conn.execute(sa.text(f"SELECT count(*) FROM {table}")).scalar_one() == 0

    _apply(eng, fragment.downgrade)
    assert not set(sa.inspect(eng).get_table_names()) & set(fragment.TABLES)
    _apply(eng, fragment.upgrade)  # re-applicable after a downgrade
    assert _l7_diffs(eng, fragment.TABLES) == []
    _apply(eng, fragment.downgrade)


# --- more checks on the fragment (C2): exact downgrade, populated downgrade, real alembic chain ------


def _snapshot(eng: sa.Engine) -> dict:
    """Tables with columns, primary keys, uniques, foreign keys and indexes, comparable across states."""
    insp = sa.inspect(eng)
    out = {}
    for table in sorted(insp.get_table_names()):
        out[table] = {
            "columns": [(c["name"], str(c["type"]), c["nullable"]) for c in insp.get_columns(table)],
            "pk": insp.get_pk_constraint(table)["constrained_columns"],
            "unique": sorted((u["name"], tuple(u["column_names"])) for u in insp.get_unique_constraints(table)),
            "fks": sorted(
                (tuple(f["constrained_columns"]), f["referred_table"], f.get("options", {}).get("ondelete"))
                for f in insp.get_foreign_keys(table)
            ),
            "indexes": sorted((i["name"], tuple(i["column_names"]), bool(i["unique"])) for i in insp.get_indexes(table)),
        }
    return out


def test_downgrade_restores_the_schema_exactly_and_upgrade_adds_only_its_tables(engine):
    eng, url = engine
    fragment = _fragment()
    _current_schema(eng, url, fragment)
    before = _snapshot(eng)
    _apply(eng, fragment.upgrade)
    during = _snapshot(eng)
    assert set(during) - set(before) == set(fragment.TABLES)
    assert {t: during[t] for t in before} == before  # nothing else was touched (no column or index added elsewhere)
    _apply(eng, fragment.downgrade)
    assert _snapshot(eng) == before


def test_foreign_keys_cascade_and_every_table_is_reachable_by_project(engine):
    eng, url = engine
    fragment = _fragment()
    _current_schema(eng, url, fragment)
    _apply(eng, fragment.upgrade)
    snap = _snapshot(eng)
    assert snap["data_set_versions"]["fks"] == [(("data_set_id",), "data_sets", "CASCADE")]
    assert snap["data_set_files"]["fks"] == [(("version_id",), "data_set_versions", "CASCADE")]
    assert snap["data_set_tags"]["fks"] == [(("data_set_id",), "data_sets", "CASCADE")]
    for table in fragment.TABLES:  # `projects.delete_project` sweeps by `project_id`
        assert "project_id" in [c[0] for c in snap[table]["columns"]], table
        assert any("project_id" in cols for _n, cols, _u in snap[table]["indexes"]), table
    _apply(eng, fragment.downgrade)


def test_downgrade_with_data_drops_the_four_tables_and_keeps_everything_else(engine):
    eng, url = engine
    fragment = _fragment()
    _current_schema(eng, url, fragment)
    _apply(eng, fragment.upgrade)
    with eng.begin() as conn:
        conn.execute(sa.text(
            "INSERT INTO data_sets (id, project_id, name, kind, created_at) VALUES ('d1', 'p1', 'c', 'files', CURRENT_TIMESTAMP)"))
        conn.execute(sa.text(
            "INSERT INTO data_set_versions (id, project_id, data_set_id, version, manifest_sha256, file_count, total_bytes, "
            "source_type, created_at) VALUES ('v1', 'p1', 'd1', 1, :h, 1, 3, 'upload', CURRENT_TIMESTAMP)"), {"h": "0" * 64})
        conn.execute(sa.text(
            "INSERT INTO data_set_files (version_id, path, project_id, sha256, size) VALUES ('v1', 'a', 'p1', :h, 3)"),
            {"h": "1" * 64})
        conn.execute(sa.text(
            "INSERT INTO data_set_tags (data_set_id, tag, project_id, version, updated_at) VALUES ('d1', 't', 'p1', 1, CURRENT_TIMESTAMP)"))
    other = sorted(set(sa.inspect(eng).get_table_names()) - set(fragment.TABLES))
    _apply(eng, fragment.downgrade)  # rows and all: children are dropped before parents
    assert sorted(sa.inspect(eng).get_table_names()) == other


@pytest.mark.skipif(not PG_URL, reason="MATRIX_TEST_DATABASE_URL not set")
def test_fragment_runs_inside_a_real_alembic_revision_chain(tmp_path):
    """A throw-away revision (not in the repository) that loads the fragment the way `0009` loads its
    own, chained after the real `0009`: `alembic upgrade head`, `downgrade -1` and `upgrade head`
    again on PostgreSQL, with the version table following. This is what the coordinator's `0010`
    will do, without assembling it."""
    import re
    import shutil

    versions = SERVER_DIR / "migrations" / "versions"
    script = tmp_path / "migrations"
    shutil.copytree(SERVER_DIR / "migrations", script, ignore=shutil.ignore_patterns("__pycache__", "versions"))
    (script / "versions").mkdir()
    for f in versions.glob("*.py"):
        shutil.copy(f, script / "versions" / f.name)
    head = max(f.name for f in versions.glob("*.py"))
    assert re.search(r"_0009_", head), f"head moved to {head}: re-check the fragment's `Requires revision` note"
    (script / "versions" / "20261201_0010_tmp_l7.py").write_text(
        "import importlib.util\n"
        "revision = '0010tmp'\n"
        "down_revision = '0009'\n"
        "branch_labels = None\n"
        "depends_on = None\n"
        f"_path = {str(FRAGMENT)!r}\n"
        "def _fragment():\n"
        "    spec = importlib.util.spec_from_file_location('tmp_l7', _path)\n"
        "    module = importlib.util.module_from_spec(spec)\n"
        "    spec.loader.exec_module(module)\n"
        "    return module\n"
        "def upgrade():\n"
        "    _fragment().upgrade()\n"
        "def downgrade():\n"
        "    _fragment().downgrade()\n"
    )
    schema = f"l7a_{uuid.uuid4().hex[:10]}"
    admin = sa.create_engine(PG_URL)
    with admin.begin() as conn:
        conn.execute(sa.text(f"CREATE SCHEMA {schema}"))
    sep = "&" if "?" in PG_URL else "?"
    url = f"{PG_URL}{sep}options=-csearch_path%3D{schema}"
    cfg = Config(str(SERVER_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(script))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    eng = make_engine(url)
    try:
        def state():
            tables = set(sa.inspect(eng).get_table_names())
            with eng.connect() as conn:
                version = conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one()
            return tables, version

        command.upgrade(cfg, "head")
        tables, version = state()
        assert version == "0010tmp" and set(_fragment().TABLES) <= tables
        command.downgrade(cfg, "-1")
        tables, version = state()
        assert version == "0009" and not tables & set(_fragment().TABLES) and "runs" in tables
        command.upgrade(cfg, "head")
        tables, version = state()
        assert version == "0010tmp" and set(_fragment().TABLES) <= tables
        assert _l7_diffs(eng, _fragment().TABLES) == []
        command.downgrade(cfg, "0009")
        assert not set(sa.inspect(eng).get_table_names()) & set(_fragment().TABLES)
    finally:
        eng.dispose()
        with admin.begin() as conn:
            conn.execute(sa.text(f"DROP SCHEMA {schema} CASCADE"))
        admin.dispose()
