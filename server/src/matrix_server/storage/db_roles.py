"""PostgreSQL without a superuser at runtime (Ciclo 6, B1; audit S-6).

Two roles share one database:

- the **owner** (`MATRIX_MIGRATION_DATABASE_URL`) owns the schema. Alembic migrates with it, and
  `matrix-db-roles` uses it to create or update the application role and its grants;
- the **application role** (`MATRIX_DATABASE_URL`), used by the API and the worker: LOGIN, no SUPERUSER,
  CREATEROLE, CREATEDB, REPLICATION or BYPASSRLS, member of no role, owner of nothing. It may read and write
  the rows of the schema's tables (SELECT, INSERT, UPDATE, DELETE; USAGE, SELECT, UPDATE on sequences) and
  read `alembic_version`, nothing else: no DDL, no TRUNCATE, no change to the migration history.

`provision_app_role` is idempotent and runs after every `alembic upgrade head` (the compose `migrate`
service). New tables also reach the application role through default privileges of the owner, so a
migration applied by hand does not lock the application out until the next run.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from sqlalchemy import Engine, text
from sqlalchemy.engine import make_url

from matrix_server.storage.db import make_engine

logger = logging.getLogger(__name__)

# Attributes the application role always ends up with (CREATE ROLE ... WITH / ALTER ROLE ... WITH).
APP_ROLE_ATTRIBUTES = "LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT"
# Without SUPERUSER, PostgreSQL 16 refuses even to *name* an attribute the owner lacks (SUPERUSER, CREATEDB,
# REPLICATION, BYPASSRLS, ...); a role created by a CREATEROLE owner starts without them anyway, and
# `_check_role` refuses one that has any of them.
APP_ROLE_ATTRIBUTES_NO_SUPERUSER = "LOGIN NOINHERIT"
TABLE_PRIVILEGES = "SELECT, INSERT, UPDATE, DELETE"
SEQUENCE_PRIVILEGES = "USAGE, SELECT, UPDATE"


class RoleSetupError(RuntimeError):
    """The roles cannot be set up as asked; the message says why (never a password)."""


@dataclass
class ProvisionResult:
    status: str  # "provisioned" | "skipped"
    notes: list[str] = field(default_factory=list)


def _is_postgres(url: str) -> bool:
    return make_url(url).get_backend_name() == "postgresql"


def provision_app_role(owner_url: str | None, app_url: str) -> ProvisionResult:
    """Create (or bring back in line) the application role named by `app_url` and grant it row access to
    the schema, connected as the owner in `owner_url`. Skips, with a note, when there is nothing to split:
    no owner URL, not PostgreSQL, or both URLs naming the same role."""
    if not owner_url:
        return ProvisionResult("skipped", [(
            "MATRIX_MIGRATION_DATABASE_URL is not set: Alembic and the application use the same role "
            "(MATRIX_DATABASE_URL). Set it to the schema owner to run the application without superuser."
        )])
    if not (_is_postgres(owner_url) and _is_postgres(app_url)):
        return ProvisionResult("skipped", ["not PostgreSQL: there are no roles to set up"])
    owner, app = make_url(owner_url), make_url(app_url)
    if not app.username:
        raise RoleSetupError("MATRIX_DATABASE_URL names no user")
    if owner.database != app.database:
        raise RoleSetupError(
            f"the two URLs point to different databases ({owner.database!r} and {app.database!r})"
        )
    if owner.username == app.username:
        return ProvisionResult("skipped", [(
            f"MATRIX_DATABASE_URL and MATRIX_MIGRATION_DATABASE_URL use the same role ({app.username!r}): "
            "the application runs as the schema owner"
        )])

    engine = make_engine(owner_url)
    try:
        with engine.begin() as conn:
            return ProvisionResult("provisioned", _provision(conn, app.username, app.password))
    finally:
        engine.dispose()


def _provision(conn, role: str, password: str | None) -> list[str]:
    from psycopg import sql

    notes: list[str] = []
    dbapi = conn.connection.driver_connection

    def run(statement) -> None:
        with dbapi.cursor() as cur:
            cur.execute(statement)

    me = conn.execute(text(
        "SELECT current_user, rolsuper, rolcreaterole, current_database(), current_schema() "
        "FROM pg_roles WHERE rolname = current_user"
    )).one()
    owner_name, owner_super, owner_createrole, database, schema = me
    if not schema:
        raise RoleSetupError("the owner connection has no current schema (check its search_path)")
    existing = conn.execute(
        text("SELECT oid, rolsuper FROM pg_roles WHERE rolname = :r"), {"r": role}
    ).one_or_none()

    ident = sql.Identifier(role)
    # The password goes as a SCRAM-SHA-256 verifier computed here (libpq's PQencryptPasswordConn), never in clear
    # text: a server with `log_statement = ddl` (or `all`) logs the statement.
    with_password = sql.SQL("")
    if password is not None:
        verifier = dbapi.pgconn.encrypt_password(password.encode(), role.encode(), b"scram-sha-256").decode()
        with_password = sql.SQL(" PASSWORD {}").format(sql.Literal(verifier))
    can_manage = owner_super or (owner_createrole and not (existing and existing.rolsuper))
    attributes = APP_ROLE_ATTRIBUTES if owner_super else APP_ROLE_ATTRIBUTES_NO_SUPERUSER
    if existing is None:
        if not can_manage:
            raise RoleSetupError(
                f"role {role!r} does not exist and {owner_name!r} may not create roles: create it once "
                "with a superuser, or give the owner CREATEROLE"
            )
        run(sql.SQL("CREATE ROLE {} WITH " + attributes).format(ident) + with_password)
        notes.append(f"created role {role!r}")
    elif can_manage:
        run(sql.SQL("ALTER ROLE {} WITH " + attributes).format(ident) + with_password)
        notes.append(f"role {role!r} set to {attributes}" + (", password updated" if password else ""))
    else:
        notes.append(f"{owner_name!r} may not alter role {role!r}: attributes and password left as they are")

    _check_role(conn, role, database)

    db = sql.Identifier(database)
    sch = sql.Identifier(schema)
    owner_ident = sql.Identifier(owner_name)
    # CREATE on the schema for no one but its owner (the PostgreSQL 15+ default, made explicit for older
    # clusters and for databases restored from them). A warning, not an error, when the owner of the
    # migrations does not own the schema.
    run(sql.SQL("REVOKE CREATE ON SCHEMA {} FROM PUBLIC").format(sch))
    run(sql.SQL("REVOKE CREATE ON SCHEMA {} FROM {}").format(sch, ident))
    run(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(db, ident))
    # No temporary tables (R1 of ciclo 7, B1-L1): TEMPORARY comes to every role through PUBLIC, and the
    # application never needs it. Revoked from PUBLIC (only the owner and superusers keep it) and from the role.
    run(sql.SQL("REVOKE TEMPORARY ON DATABASE {} FROM PUBLIC").format(db))
    run(sql.SQL("REVOKE TEMPORARY ON DATABASE {} FROM {}").format(db, ident))
    run(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sch, ident))
    run(sql.SQL("GRANT " + TABLE_PRIVILEGES + " ON ALL TABLES IN SCHEMA {} TO {}").format(sch, ident))
    run(sql.SQL("GRANT " + SEQUENCE_PRIVILEGES + " ON ALL SEQUENCES IN SCHEMA {} TO {}").format(sch, ident))
    run(sql.SQL(
        "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA {} GRANT " + TABLE_PRIVILEGES + " ON TABLES TO {}"
    ).format(owner_ident, sch, ident))
    run(sql.SQL(
        "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA {} GRANT " + SEQUENCE_PRIVILEGES + " ON SEQUENCES TO {}"
    ).format(owner_ident, sch, ident))
    has_version_table = conn.execute(
        text("SELECT to_regclass(format('%I.alembic_version', CAST(:s AS text))) IS NOT NULL"), {"s": schema}
    ).scalar()
    if has_version_table:
        # The application reads the migration history (to report it) but never writes it.
        run(sql.SQL("REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON {}.alembic_version FROM {}").format(sch, ident))
    notes.append(
        f"granted {role!r} {TABLE_PRIVILEGES} on the tables and {SEQUENCE_PRIVILEGES} on the sequences of "
        f"schema {schema!r} (also by default for new ones created by {owner_name!r})"
    )
    return notes


def _check_role(conn, role: str, database: str) -> None:
    """Refuse an application role that could do more than read and write rows: a privileged attribute,
    membership of another role, or ownership of anything in this database."""
    row = conn.execute(text(
        "SELECT oid, rolsuper, rolcreaterole, rolcreatedb, rolreplication, rolbypassrls, rolcanlogin "
        "FROM pg_roles WHERE rolname = :r"
    ), {"r": role}).one()
    bad = [name for name, value in (
        ("SUPERUSER", row.rolsuper), ("CREATEROLE", row.rolcreaterole), ("CREATEDB", row.rolcreatedb),
        ("REPLICATION", row.rolreplication), ("BYPASSRLS", row.rolbypassrls),
    ) if value]
    if bad:
        raise RoleSetupError(f"role {role!r} still has {', '.join(bad)}; remove it with a superuser")
    if not row.rolcanlogin:
        raise RoleSetupError(f"role {role!r} cannot log in (NOLOGIN)")
    member_of = conn.execute(text(
        "SELECT r.rolname FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.roleid WHERE m.member = :oid "
        "ORDER BY 1"
    ), {"oid": row.oid}).scalars().all()
    if member_of:
        raise RoleSetupError(
            f"role {role!r} is a member of {', '.join(member_of)}; revoke it (it could use their rights)"
        )
    owned = conn.execute(text(
        "SELECT (SELECT count(*) FROM pg_class WHERE relowner = :oid)"
        " + (SELECT count(*) FROM pg_namespace WHERE nspowner = :oid)"
        " + (SELECT count(*) FROM pg_proc WHERE proowner = :oid)"
        " + (SELECT count(*) FROM pg_type WHERE typowner = :oid)"
        " + (SELECT count(*) FROM pg_database WHERE datdba = :oid AND datname = :db)"
    ), {"oid": row.oid, "db": database}).scalar()
    if owned:
        raise RoleSetupError(
            f"role {role!r} owns {owned} object(s) in this database; give them to the owner "
            "(REASSIGN OWNED BY ... TO ...) before using it as the application role"
        )


def superuser_warning(engine: Engine) -> str | None:
    """A message when the application's own connection is a PostgreSQL superuser (or may create roles or
    databases), None otherwise. Best effort: any error (other engine, database down) gives None."""
    if engine.dialect.name != "postgresql":
        return None
    try:
        with engine.connect() as conn:
            row = conn.execute(text(
                "SELECT current_user, rolsuper, rolcreaterole, rolcreatedb FROM pg_roles WHERE rolname = current_user"
            )).one()
    except Exception:  # noqa: BLE001 - only a warning; the real connection errors surface elsewhere
        return None
    extra = [name for name, value in (
        ("SUPERUSER", row.rolsuper), ("CREATEROLE", row.rolcreaterole), ("CREATEDB", row.rolcreatedb),
    ) if value]
    if not extra:
        return None
    return (
        f"MATRIX_DATABASE_URL connects as {row.current_user!r}, which has {', '.join(extra)}: set "
        "MATRIX_MIGRATION_DATABASE_URL to the schema owner and point MATRIX_DATABASE_URL at an application role "
        "(see docs/local.md, 'PostgreSQL sem superusuário')"
    )
