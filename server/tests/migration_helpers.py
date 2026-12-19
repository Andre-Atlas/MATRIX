"""Helpers for the tests that run the real Alembic chain (`migrations/versions/`) on PostgreSQL."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import sqlalchemy as sa
from alembic.config import Config

SERVER_DIR = Path(__file__).resolve().parents[1]
PG_URL = os.environ.get("MATRIX_TEST_DATABASE_URL")
HEAD = "0017"


def alembic_cfg(url: str, *, ini: bool = True) -> Config:
    """`ini=False` leaves out `alembic.ini`, so `env.py` does not run its `fileConfig`, which resets the
    handlers of every `alembic.*` logger (and the root ones, pytest's among them)."""
    cfg = Config(str(SERVER_DIR / "alembic.ini")) if ini else Config()
    cfg.set_main_option("script_location", str(SERVER_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


@contextmanager
def private_pg_schema(prefix: str) -> Iterator[str]:
    """A throw-away schema in the test database (parallel runs share it); yields a URL bound to it."""
    assert PG_URL, "MATRIX_TEST_DATABASE_URL not set"
    schema = f"{prefix}_{uuid.uuid4().hex[:10]}"
    admin = sa.create_engine(PG_URL)
    with admin.begin() as conn:
        conn.execute(sa.text(f"CREATE SCHEMA {schema}"))
    sep = "&" if "?" in PG_URL else "?"
    try:
        yield f"{PG_URL}{sep}options=-csearch_path%3D{schema}"
    finally:
        with admin.begin() as conn:
            conn.execute(sa.text(f"DROP SCHEMA {schema} CASCADE"))
        admin.dispose()


def db_revision(engine: sa.Engine) -> str:
    with engine.connect() as conn:
        return conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one()
