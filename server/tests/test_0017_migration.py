"""Tests for Alembic revision 0017 (`20261219_0017_ciclo9.py`, S1): `mlops_model_versions.serving_*`.

`0016 -> 0017 -> 0016 -> 0017` with registered versions (one in production) and a bound one: the five columns, the
count the downgrade logs, the versions kept, the partial unique index on production kept through SQLite's table
rebuild, and the schema against the models at head, on SQLite and on PostgreSQL (real Alembic chain, when
`MATRIX_TEST_DATABASE_URL` is set), and the offline SQL.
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

COLUMNS = {"serving_provider", "serving_model", "serving_digest", "serving_bound_at", "serving_bound_by"}
PRODUCTION_INDEX = "uq_mlops_model_versions_one_production"


def _diff(eng: sa.Engine) -> list:
    with eng.connect() as conn:
        return compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)


def _seed_0016(conn: sa.Connection) -> None:
    conn.execute(sa.text("INSERT INTO projects (id, name, created_at) VALUES ('p1', 'p', CURRENT_TIMESTAMP)"))
    conn.execute(
        sa.text(
            "INSERT INTO mlops_registered_models (id, project_id, name, model_type, tags, created_at, updated_at) "
            "VALUES ('m1', 'p1', 'demo', 'lora', '[]', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        )
    )
    for version, stage in ((1, "production"), (2, "none")):
        conn.execute(
            sa.text(
                "INSERT INTO mlops_model_versions (id, project_id, model_id, version, stage, metrics_snapshot, "
                "created_at) VALUES (:id, 'p1', 'm1', :v, :stage, '{}', CURRENT_TIMESTAMP)"
            ),
            {"id": f"v{version}", "v": version, "stage": stage},
        )


def _columns(eng: sa.Engine) -> set[str]:
    return {c["name"] for c in sa.inspect(eng).get_columns("mlops_model_versions")}


def _production_index_is_partial_and_unique(eng: sa.Engine) -> None:
    indexes = {i["name"]: i for i in sa.inspect(eng).get_indexes("mlops_model_versions")}
    assert indexes[PRODUCTION_INDEX]["unique"]
    with eng.connect() as conn:
        if eng.dialect.name == "sqlite":
            sql = conn.execute(
                sa.text("SELECT sql FROM sqlite_master WHERE name = :n"), {"n": PRODUCTION_INDEX}
            ).scalar_one()
        else:
            sql = conn.execute(sa.text("SELECT indexdef FROM pg_indexes WHERE indexname = :n"), {"n": PRODUCTION_INDEX}).scalar_one()
    assert "WHERE" in sql.upper() and "production" in sql


def _assert_upgraded(eng: sa.Engine) -> None:
    assert db_revision(eng) == HEAD
    assert COLUMNS <= _columns(eng)
    _production_index_is_partial_and_unique(eng)
    assert _diff(eng) == []


def _assert_downgraded(eng: sa.Engine) -> None:
    assert db_revision(eng) == "0016"
    assert not (COLUMNS & _columns(eng))
    _production_index_is_partial_and_unique(eng)
    with eng.connect() as conn:
        rows = conn.execute(sa.text("SELECT id, stage FROM mlops_model_versions ORDER BY version")).all()
    assert [tuple(r) for r in rows] == [("v1", "production"), ("v2", "none")]


def _round_trip(url: str, caplog) -> None:
    cfg = alembic_cfg(url, ini=False)
    eng = make_engine(url)
    try:
        command.upgrade(cfg, "0016")
        with eng.begin() as conn:
            _seed_0016(conn)
        command.upgrade(cfg, "head")
        _assert_upgraded(eng)
        with eng.begin() as conn:
            conn.execute(
                sa.text(
                    "UPDATE mlops_model_versions SET serving_provider = 'ollama', serving_model = 'matrix-demo:v2' "
                    "WHERE id = 'v2'"
                )
            )
        with caplog.at_level(logging.WARNING, logger="alembic.runtime.migration"):
            command.downgrade(cfg, "0016")
        assert "mlops_model_versions (serving binding)=1" in caplog.text
        _assert_downgraded(eng)
        # The production index still refuses a second production version after the rebuild.
        with pytest.raises(sa.exc.IntegrityError), eng.begin() as conn:
            conn.execute(sa.text("UPDATE mlops_model_versions SET stage = 'production' WHERE id = 'v2'"))
        command.upgrade(cfg, "head")
        _assert_upgraded(eng)
        with eng.connect() as conn:
            assert conn.execute(sa.text("SELECT count(*) FROM mlops_model_versions WHERE serving_model IS NOT NULL")).scalar_one() == 0
    finally:
        eng.dispose()


def test_0017_round_trip_with_0016_data_sqlite(tmp_path, caplog):
    _round_trip(f"sqlite:///{tmp_path / 'mig_0017.db'}", caplog)


@pytest.mark.skipif(not PG_URL, reason="MATRIX_TEST_DATABASE_URL not set")
def test_0017_round_trip_with_0016_data_postgres(caplog):
    with private_pg_schema("m17") as url:
        _round_trip(url, caplog)


def test_offline_sql_for_postgres_renders_every_statement():
    out = io.StringIO()
    cfg = alembic_cfg("postgresql+psycopg://u:p@127.0.0.1:1/x", ini=False)
    cfg.output_buffer = out
    with contextlib.redirect_stdout(out):
        command.upgrade(cfg, "0016:0017", sql=True)
        command.downgrade(cfg, "0017:0016", sql=True)
    sql = out.getvalue()
    assert "ALTER TABLE mlops_model_versions ADD COLUMN serving_model VARCHAR(200)" in sql
    assert "ALTER TABLE mlops_model_versions ADD COLUMN serving_bound_at TIMESTAMP WITH TIME ZONE" in sql
    for column in COLUMNS:
        assert f"ALTER TABLE mlops_model_versions DROP COLUMN {column}" in sql
    assert "UPDATE alembic_version SET version_num='0017'" in sql
    assert "UPDATE alembic_version SET version_num='0016'" in sql
