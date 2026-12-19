"""Ciclo 6, B1 (audit S-6): PostgreSQL without a superuser at runtime.

With MATRIX_MIGRATION_DATABASE_URL (the schema owner) Alembic migrates as the owner, `matrix-db-roles` creates the
application role of MATRIX_DATABASE_URL, and the API and the worker run as that role: rows yes, DDL no. Without
the second URL nothing changes (Alembic uses MATRIX_DATABASE_URL). The PostgreSQL tests make their own database
and roles (they need the superuser of MATRIX_TEST_DATABASE_URL, as in CI) and drop them at the end."""

from __future__ import annotations

import uuid
from contextlib import contextmanager

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from migration_helpers import PG_URL, SERVER_DIR
from sqlalchemy.engine import make_url

from matrix_server.app import create_app
from matrix_server.config import Settings
from matrix_server.storage import jobs, online_eval_stats
from matrix_server.storage.db import init_db, make_engine, make_session_factory
from matrix_server.storage.db_roles import RoleSetupError, provision_app_role, superuser_warning

pg = pytest.mark.skipif(not PG_URL, reason="MATRIX_TEST_DATABASE_URL not set")
ADMIN = {"Authorization": "Bearer adm"}
PASSWORD = "correct horse battery staple 42"


# --- no PostgreSQL needed ----------------------------------------------------------------------------------


def test_migration_url_defaults_to_none(monkeypatch):
    monkeypatch.delenv("MATRIX_MIGRATION_DATABASE_URL", raising=False)
    assert Settings().migration_database_url is None


def test_without_the_owner_url_nothing_is_provisioned():
    for owner in (None, ""):
        result = provision_app_role(owner, "postgresql+psycopg://app:pw@db:5432/matrix")
        assert result.status == "skipped"
        assert "MATRIX_MIGRATION_DATABASE_URL is not set" in result.notes[0]


def test_same_role_in_both_urls_is_skipped_with_a_note():
    url = "postgresql+psycopg://matrix:pw@db:5432/matrix"
    result = provision_app_role(url, url)
    assert result.status == "skipped" and "same role" in result.notes[0]


def test_sqlite_is_skipped():
    assert provision_app_role("sqlite:///a.db", "sqlite:///a.db").status == "skipped"


def test_urls_on_different_databases_are_refused():
    with pytest.raises(RoleSetupError, match="different databases"):
        provision_app_role("postgresql+psycopg://o:pw@db/one", "postgresql+psycopg://a:pw@db/two")


def test_notes_never_carry_the_password():
    with pytest.raises(RoleSetupError) as exc:
        provision_app_role("postgresql+psycopg://o:s3cr3t-owner@db/one", "postgresql+psycopg://a:s3cr3t-app@db/two")
    assert "s3cr3t" not in str(exc.value)


def test_superuser_warning_is_silent_off_postgres(tmp_path):
    assert superuser_warning(make_engine(f"sqlite:///{tmp_path / 'x.db'}")) is None


def test_alembic_env_prefers_the_migration_url(monkeypatch, tmp_path):
    """`migrations/env.py` migrates with MATRIX_MIGRATION_DATABASE_URL when it is set, else MATRIX_DATABASE_URL."""
    owner_db, app_db = tmp_path / "owner.db", tmp_path / "app.db"
    monkeypatch.setenv("MATRIX_DATABASE_URL", f"sqlite:///{app_db}")
    monkeypatch.setenv("MATRIX_MIGRATION_DATABASE_URL", f"sqlite:///{owner_db}")
    command.upgrade(_cfg(), "head")
    assert "alembic_version" in sa.inspect(make_engine(f"sqlite:///{owner_db}")).get_table_names()
    assert not app_db.exists() or not sa.inspect(make_engine(f"sqlite:///{app_db}")).get_table_names()

    monkeypatch.setenv("MATRIX_MIGRATION_DATABASE_URL", "")  # compose `${...:-}`: empty means unset
    command.upgrade(_cfg(), "head")
    assert "alembic_version" in sa.inspect(make_engine(f"sqlite:///{app_db}")).get_table_names()


def _cfg() -> Config:
    """No `alembic.ini` (its fileConfig resets pytest's log handlers) and no `sqlalchemy.url`, so env.py
    reads the URLs from the environment as in production."""
    cfg = Config()
    cfg.set_main_option("script_location", str(SERVER_DIR / "migrations"))
    return cfg


# --- PostgreSQL --------------------------------------------------------------------------------------------


def _with(url: str, *, user: str | None = None, password: str | None = None, database: str | None = None) -> str:
    parsed = make_url(url)
    if user is not None:
        parsed = parsed.set(username=user, password=password)
    if database is not None:
        parsed = parsed.set(database=database)
    return parsed.render_as_string(hide_password=False)


@contextmanager
def _cluster_objects(owner_superuser: bool):
    """A fresh database plus an owner role and an application role name, all unique to this test. The
    owner is the superuser of MATRIX_TEST_DATABASE_URL (the compose shape) or, with `owner_superuser=False`,
    a NOSUPERUSER CREATEROLE role that owns the new database."""
    tag = uuid.uuid4().hex[:10]
    database, app_role, owner_role = f"matrix_b1_{tag}", f"matrix_b1_app_{tag}", f"matrix_b1_own_{tag}"
    root = sa.create_engine(PG_URL, isolation_level="AUTOCOMMIT")
    roles = [app_role]
    try:
        with root.connect() as conn:
            if owner_superuser:
                conn.execute(sa.text(f'CREATE DATABASE "{database}"'))
                owner_url = _with(PG_URL, database=database)
            else:
                roles.append(owner_role)
                conn.execute(sa.text(f"CREATE ROLE \"{owner_role}\" LOGIN NOSUPERUSER CREATEROLE PASSWORD 'own-pw'"))
                conn.execute(sa.text(f'CREATE DATABASE "{database}" OWNER "{owner_role}"'))
                owner_url = _with(PG_URL, user=owner_role, password="own-pw", database=database)
        app_url = _with(PG_URL, user=app_role, password="app pw %'\"", database=database)
        yield owner_url, app_url, app_role
    finally:
        with root.connect() as conn:
            conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)'))
            for role in roles:
                conn.execute(sa.text(f'DROP ROLE IF EXISTS "{role}"'))
        root.dispose()


def _migrate(monkeypatch, owner_url: str, app_url: str, target: str = "head", down: bool = False) -> None:
    monkeypatch.setenv("MATRIX_DATABASE_URL", app_url)
    monkeypatch.setenv("MATRIX_MIGRATION_DATABASE_URL", owner_url)
    (command.downgrade if down else command.upgrade)(_cfg(), target)


def _denied(engine: sa.Engine, statement: str) -> None:
    with pytest.raises(sa.exc.ProgrammingError, match="permission denied|must be"), engine.begin() as conn:
        conn.execute(sa.text(statement))


@pg
@pytest.mark.parametrize("owner_superuser", [True, False], ids=["owner-superuser", "owner-createrole"])
def test_app_runs_as_a_role_without_superuser(monkeypatch, tmp_path, owner_superuser):
    with _cluster_objects(owner_superuser) as (owner_url, app_url, app_role):
        _migrate(monkeypatch, owner_url, app_url)
        result = provision_app_role(owner_url, app_url)
        assert result.status == "provisioned"
        assert any("created role" in n for n in result.notes)
        assert not any("app pw" in n for n in result.notes)  # the password never reaches the output

        root = sa.create_engine(PG_URL)
        try:  # only a SCRAM verifier reaches the server (a statement log never holds the password)
            with root.connect() as conn:
                stored = conn.execute(sa.text("SELECT rolpassword FROM pg_authid WHERE rolname = :r"),
                                      {"r": app_role}).scalar()
            assert stored.startswith("SCRAM-SHA-256$")
        finally:
            root.dispose()

        app_engine = make_engine(app_url)
        owner_engine = make_engine(owner_url)
        try:
            with owner_engine.connect() as conn:
                row = conn.execute(sa.text(
                    "SELECT rolsuper, rolcreaterole, rolcreatedb, rolbypassrls, rolreplication FROM pg_roles "
                    "WHERE rolname = :r"
                ), {"r": app_role}).one()
                assert not any(row)
                owned = conn.execute(sa.text(
                    "SELECT count(*) FROM pg_class c JOIN pg_roles r ON r.oid = c.relowner WHERE r.rolname = :r"
                ), {"r": app_role}).scalar()
                assert owned == 0
            assert superuser_warning(app_engine) is None
            if owner_superuser:
                assert "SUPERUSER" in superuser_warning(owner_engine)

            # What the API and the worker do: create_all is a no-op, rows go in and out, the queue's advisory
            # lock and the counters' LOCK TABLE (online_eval_stats.recount) work.
            init_db(app_engine)
            factory = make_session_factory(app_engine)
            app = create_app(Settings(
                database_url=app_url, admin_token="adm", span_store="memory",
                artifact_local_dir=str(tmp_path / "artifacts"),
            ))
            try:
                client = TestClient(app)
                assert client.get("/ready").status_code == 200
                resp = client.post("/api/v1/admin/users", json={"email": "ana@example.com", "name": "Ana",
                                                                "password": PASSWORD}, headers=ADMIN)
                assert resp.status_code == 201, resp.text
                resp = client.post("/api/v1/admin/projects", json={"name": "b1", "owner_email": "ana@example.com"},
                                   headers=ADMIN)
                assert resp.status_code == 201, resp.text
                project_id = resp.json()["project"]["id"]
                login = client.post("/api/v1/auth/login", json={"email": "ana@example.com", "password": PASSWORD})
                assert login.status_code == 200, login.text
            finally:
                app.state.db_engine.dispose()
            with factory() as session, session.begin():
                jobs.enqueue(session, project_id, "b1.test", {}, quota=10)
            job = jobs.claim(factory, "w1", kinds=["b1.test"])
            assert job is not None
            with factory() as session, session.begin():
                assert jobs.mark_done(session, job.id, "w1")
            with factory() as session, session.begin():
                online_eval_stats.recount(session, project_id)

            # ...and nothing beyond rows: no DDL, no TRUNCATE, no role management, no rewriting the history.
            _denied(app_engine, "CREATE TABLE b1_intruder (id int)")
            _denied(app_engine, "DROP TABLE jobs")
            _denied(app_engine, "ALTER TABLE jobs ADD COLUMN x int")
            _denied(app_engine, "TRUNCATE jobs")
            _denied(app_engine, "UPDATE alembic_version SET version_num = 'x'")
            _denied(app_engine, "CREATE ROLE b1_other")
            _denied(app_engine, "CREATE TEMP TABLE b1_tmp (id int)")  # R1 of ciclo 7 (B1-L1): no TEMPORARY
            with app_engine.connect() as conn:  # reading the migration history is allowed
                assert conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()

            # New tables reach the application role through the owner's default privileges, without another
            # `matrix-db-roles`: going down to 0013 and up again recreates `online_eval_stats` (0014).
            app_engine.dispose()
            _migrate(monkeypatch, owner_url, app_url, "0013", down=True)
            _migrate(monkeypatch, owner_url, app_url)
            with app_engine.connect() as conn:
                assert conn.execute(sa.text("SELECT count(*) FROM online_eval_stats")).scalar() == 0

            # Idempotent, and a new password in MATRIX_DATABASE_URL is applied.
            new_app_url = _with(app_url, user=app_role, password="rotated-pw")
            again = provision_app_role(owner_url, new_app_url)
            assert again.status == "provisioned" and not any("created role" in n for n in again.notes)
            rotated = make_engine(new_app_url)
            try:
                with rotated.connect() as conn:
                    assert conn.execute(sa.text("SELECT current_user")).scalar() == app_role
            finally:
                rotated.dispose()
        finally:
            app_engine.dispose()
            owner_engine.dispose()


@pg
def test_an_application_role_that_owns_objects_or_belongs_to_a_role_is_refused(monkeypatch):
    with _cluster_objects(owner_superuser=True) as (owner_url, app_url, app_role):
        _migrate(monkeypatch, owner_url, app_url)
        provision_app_role(owner_url, app_url)
        owner_engine = make_engine(owner_url)
        try:
            with owner_engine.begin() as conn:
                conn.execute(sa.text(f'ALTER TABLE jobs OWNER TO "{app_role}"'))
            with pytest.raises(RoleSetupError, match="owns"):
                provision_app_role(owner_url, app_url)
            with owner_engine.begin() as conn:
                conn.execute(sa.text("ALTER TABLE jobs OWNER TO CURRENT_USER"))
                conn.execute(sa.text(f'GRANT pg_read_all_data TO "{app_role}"'))
            with pytest.raises(RoleSetupError, match="member of pg_read_all_data"):
                provision_app_role(owner_url, app_url)
            with owner_engine.begin() as conn:
                conn.execute(sa.text(f'REVOKE pg_read_all_data FROM "{app_role}"'))
            assert provision_app_role(owner_url, app_url).status == "provisioned"
        finally:
            owner_engine.dispose()


@pg
def test_a_superuser_application_role_is_refused_when_the_owner_cannot_fix_it(monkeypatch):
    """A non-superuser owner cannot strip SUPERUSER from the application role: refused, not ignored."""
    with _cluster_objects(owner_superuser=False) as (owner_url, app_url, app_role):
        root = sa.create_engine(PG_URL, isolation_level="AUTOCOMMIT")
        try:
            with root.connect() as conn:
                conn.execute(sa.text(f"CREATE ROLE \"{app_role}\" LOGIN SUPERUSER PASSWORD 'x'"))
            _migrate(monkeypatch, owner_url, app_url)
            with pytest.raises(RoleSetupError, match="SUPERUSER"):
                provision_app_role(owner_url, app_url)
        finally:
            root.dispose()
