"""Tests for Alembic revision 0018 (`20261219_0018_ciclo10.py`, C1): the blind comparison tables.

`0017 -> 0018 -> 0017 -> 0018` with an experiment from 0017 and a comparison with pairs and votes: the three tables,
their unique constraints and cascade, the counts the downgrade logs, the experiment kept, and the schema against
the models at head, on SQLite and on PostgreSQL (real Alembic chain, when `MATRIX_TEST_DATABASE_URL` is set), and
the offline SQL.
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

TABLES = {"blind_comparisons", "blind_comparison_pairs", "blind_comparison_votes"}


def _diff(eng: sa.Engine) -> list:
    with eng.connect() as conn:
        return compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)


def _seed_0017(conn: sa.Connection) -> None:
    conn.execute(sa.text("INSERT INTO projects (id, name, created_at) VALUES ('p1', 'p', CURRENT_TIMESTAMP)"))
    conn.execute(sa.text("INSERT INTO datasets (id, project_id, name, created_at) VALUES ('d1', 'p1', 'g', "
                         "CURRENT_TIMESTAMP)"))
    conn.execute(sa.text(
        "INSERT INTO experiments (id, project_id, name, dataset_id, variants, metrics, status, created_at) "
        "VALUES ('e1', 'p1', 'e', 'd1', '[]', '[]', 'done', CURRENT_TIMESTAMP)"
    ))


def _seed_0018(conn: sa.Connection) -> None:
    conn.execute(sa.text(
        "INSERT INTO blind_comparisons (id, project_id, name, dataset_id, experiment_a_id, variant_a, "
        "experiment_b_id, variant_b, votes_per_item, pair_count, skipped_count, status, created_at) "
        "VALUES ('c1', 'p1', 'c', 'd1', 'e1', 'v1', 'e1', 'v2', 1, 2, 0, 'open', CURRENT_TIMESTAMP)"
    ))
    for pos, item in enumerate(("i1", "i2")):
        conn.execute(sa.text(
            "INSERT INTO blind_comparison_pairs (id, comparison_id, project_id, item_id, position, x_side, output_a, "
            "output_b, input, context) VALUES (:id, 'c1', 'p1', :item, :pos, 'a', 'oa', 'ob', '{}', '[]')"
        ), {"id": f"pr{pos}", "item": item, "pos": pos})
    conn.execute(sa.text(
        "INSERT INTO blind_comparison_votes (id, comparison_id, project_id, item_id, evaluator, choice, created_at) "
        "VALUES ('v1', 'c1', 'p1', 'i1', 'user:u1', 'x', CURRENT_TIMESTAMP)"
    ))


def _tables(eng: sa.Engine) -> set[str]:
    return set(sa.inspect(eng).get_table_names()) & TABLES


def _assert_upgraded(eng: sa.Engine) -> None:
    assert db_revision(eng) >= "0018"
    assert _tables(eng) == TABLES
    if db_revision(eng) == HEAD:
        assert _diff(eng) == []


def _round_trip(url: str, caplog) -> None:
    cfg = alembic_cfg(url, ini=False)
    eng = make_engine(url)
    try:
        command.upgrade(cfg, "0017")
        with eng.begin() as conn:
            _seed_0017(conn)
        command.upgrade(cfg, "head")
        _assert_upgraded(eng)
        command.downgrade(cfg, "0018")
        with eng.begin() as conn:
            _seed_0018(conn)
        # One vote per evaluator and item, one pair per item.
        with pytest.raises(sa.exc.IntegrityError), eng.begin() as conn:
            conn.execute(sa.text(
                "INSERT INTO blind_comparison_votes (id, comparison_id, project_id, item_id, evaluator, choice, "
                "created_at) VALUES ('v2', 'c1', 'p1', 'i1', 'user:u1', 'y', CURRENT_TIMESTAMP)"
            ))
        with pytest.raises(sa.exc.IntegrityError), eng.begin() as conn:
            conn.execute(sa.text(
                "INSERT INTO blind_comparison_pairs (id, comparison_id, project_id, item_id, position, x_side, "
                "output_a, output_b, input, context) VALUES ('pr9', 'c1', 'p1', 'i1', 9, 'b', 'a', 'b', '{}', '[]')"
            ))
        with caplog.at_level(logging.WARNING, logger="alembic.runtime.migration"):
            command.downgrade(cfg, "0017")
        assert "blind_comparisons=1" in caplog.text
        assert "blind_comparison_pairs=2" in caplog.text
        assert "blind_comparison_votes=1" in caplog.text
        assert db_revision(eng) == "0017"
        assert _tables(eng) == set()
        with eng.connect() as conn:
            assert conn.execute(sa.text("SELECT id FROM experiments")).scalars().all() == ["e1"]
        command.upgrade(cfg, "head")
        _assert_upgraded(eng)
        with eng.connect() as conn:
            assert conn.execute(sa.text("SELECT count(*) FROM blind_comparisons")).scalar_one() == 0
    finally:
        eng.dispose()


def test_0018_round_trip_with_0017_data_sqlite(tmp_path, caplog):
    _round_trip(f"sqlite:///{tmp_path / 'mig_0018.db'}", caplog)


@pytest.mark.skipif(not PG_URL, reason="MATRIX_TEST_DATABASE_URL not set")
def test_0018_round_trip_with_0017_data_postgres(caplog):
    with private_pg_schema("m18") as url:
        _round_trip(url, caplog)


@pytest.mark.skipif(not PG_URL, reason="MATRIX_TEST_DATABASE_URL not set")
def test_0018_cascade_on_postgres():
    with private_pg_schema("m18c") as url:
        cfg = alembic_cfg(url, ini=False)
        eng = make_engine(url)
        try:
            command.upgrade(cfg, "0018")
            with eng.begin() as conn:
                _seed_0017(conn)
                _seed_0018(conn)
                conn.execute(sa.text("DELETE FROM blind_comparisons WHERE id = 'c1'"))
                assert conn.execute(sa.text("SELECT count(*) FROM blind_comparison_pairs")).scalar_one() == 0
                assert conn.execute(sa.text("SELECT count(*) FROM blind_comparison_votes")).scalar_one() == 0
        finally:
            eng.dispose()


def test_offline_sql_for_postgres_renders_every_statement():
    out = io.StringIO()
    cfg = alembic_cfg("postgresql+psycopg://u:p@127.0.0.1:1/x", ini=False)
    cfg.output_buffer = out
    with contextlib.redirect_stdout(out):
        command.upgrade(cfg, "0017:0018", sql=True)
        command.downgrade(cfg, "0018:0017", sql=True)
    sql = out.getvalue()
    for table in TABLES:
        assert f"CREATE TABLE {table}" in sql
        assert f"DROP TABLE {table}" in sql
    assert "ON DELETE CASCADE" in sql
    assert "CONSTRAINT uq_blind_comparison_votes_evaluator UNIQUE (comparison_id, item_id, evaluator)" in sql
    assert "CREATE INDEX ix_blind_comparisons_project_created" in sql
    assert "CREATE INDEX ix_blind_comparison_votes_comparison_evaluator" in sql
    assert "UPDATE alembic_version SET version_num='0018'" in sql
    assert "UPDATE alembic_version SET version_num='0017'" in sql
