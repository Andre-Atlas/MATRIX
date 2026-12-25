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
HEAD = "0028"


def _load_fragment(name: str):
    import importlib.util

    path = SERVER_DIR / "migrations" / "fragments" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"matrix_test_fragment_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Fragments of revisions after 0011 that add columns to tables revisions 0009-0011 drop and recreate: the tests
# that start from the models (head), downgrade those revisions and upgrade them again run these too, so the
# schema at "head" matches the models. Downgrade them (reversed) before, upgrade them after.
LATER_COLUMN_FRAGMENTS = (
    "x1_gateway_trace",  # 0019: gateway_virtual_keys.trace_mode
    "g1_ab_routes",  # 0022: gateway_requests.route_name and others, gateway_routes
    "g2c11_cache_mode",  # 0027: gateway_virtual_keys.cache_mode
    "w2c11_cache_similarity",  # 0028: gateway_requests.cache_similarity
)


def later_column_fragments() -> list:
    return [_load_fragment(name) for name in LATER_COLUMN_FRAGMENTS]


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
