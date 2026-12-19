"""Alembic environment: URL from MATRIX_MIGRATION_DATABASE_URL (the schema owner, Ciclo 6 B1) or, when unset,
MATRIX_DATABASE_URL; metadata from matrix_server.storage.models."""

from logging.config import fileConfig

from alembic import context

from matrix_server.config import Settings
from matrix_server.storage import models  # noqa: F401  (register tables)
from matrix_server.storage.db import Base, make_engine

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _database_url() -> str:
    if url := config.get_main_option("sqlalchemy.url"):
        return url
    settings = Settings()
    return settings.migration_database_url or settings.database_url


def run_migrations_offline() -> None:
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
        transaction_per_migration=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = make_engine(_database_url())
    try:
        with engine.connect() as connection:
            sqlite = connection.dialect.name == "sqlite"
            if sqlite:
                _sqlite_foreign_keys(connection, enabled=False)
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                render_as_batch=connection.dialect.name == "sqlite",
                # One transaction per revision: a data backfill in its own revision (0012) runs after the
                # previous one committed and released the ACCESS EXCLUSIVE locks of its DDL.
                transaction_per_migration=True,
            )
            with context.begin_transaction():
                context.run_migrations()
            if sqlite:
                _sqlite_foreign_keys(connection, enabled=True)
    finally:
        engine.dispose()


def _sqlite_foreign_keys(connection, *, enabled: bool) -> None:
    """Batch mode on SQLite drops and recreates a table; with `foreign_keys=ON` (set by `make_engine`) that DROP runs
    the ON DELETE actions of the tables pointing at it (CASCADE, SET NULL) and loses their rows (T2, ciclo 5). The
    pragma only changes outside a transaction, so it is set before the migrations start; on the way back the
    references are checked first, so a migration that left a dangling one fails here instead of passing quietly."""
    if enabled:
        dangling = connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
        if dangling:
            raise RuntimeError(f"foreign keys broken by the migrations: {dangling[:10]}")
    connection.exec_driver_sql(f"PRAGMA foreign_keys={'ON' if enabled else 'OFF'}")
    connection.commit()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
