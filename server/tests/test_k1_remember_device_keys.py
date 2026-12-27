"""ADR-025: sessions kept for longer ("Keep me signed in") and Touch ID keys (`matrix_server.device_keys`).

A software P-256 key stands for the one in the Secure Enclave: the server only ever sees the public half and signatures."""

from __future__ import annotations

import base64
import hashlib
from datetime import timedelta

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from migration_helpers import HEAD, PG_URL, alembic_cfg, db_revision, private_pg_schema
from rbac_helpers import PASSWORD
from sqlalchemy import select
from test_rbac import _bearer, _create_user, _factory, _login, db_url, env  # noqa: F401 - fixtures

from matrix_server import device_keys
from matrix_server.storage import models  # noqa: F401 - register every table on Base.metadata
from matrix_server.storage.db import Base, as_utc, make_engine, utcnow
from matrix_server.storage.models import AuditLog, DeviceKey, WebSession

KEYS = "/api/v1/auth/device-keys"
LOGIN = "/api/v1/auth/device-login"
REMEMBER = "/api/v1/auth/remember"


class MacKey:
    def __init__(self):
        self.private = ec.generate_private_key(ec.SECP256R1())
        point = self.private.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
        self.public = base64.b64encode(point).decode()
        self.id = ""

    def sign(self, message: bytes) -> str:
        return base64.b64encode(self.private.sign(message, ec.ECDSA(SHA256()))).decode()

    def register(self, client, token, password=PASSWORD, name="MacBook Pro", **over):
        body = {
            "current_password": password, "name": name, "public_key": self.public,
            "signature": self.sign(device_keys.register_message(self.public)), **over,
        }
        resp = client.post(KEYS, json=body, headers=_bearer(token))
        if resp.status_code == 201:
            self.id = resp.json()["id"]
        return resp

    def login(self, client, challenge=None, signature=None):
        if challenge is None:
            challenge = client.post(f"{KEYS}/{self.id}/challenge").json()["challenge"]
        signature = signature or self.sign(device_keys.login_message(self.id, challenge))
        return client.post(LOGIN, json={"key_id": self.id, "challenge": challenge, "signature": signature})


def _me(client, token):
    return client.get("/api/v1/auth/me", headers=_bearer(token)).status_code


def _row(app, token) -> WebSession:
    with _factory(app)() as s:
        return s.get(WebSession, hashlib.sha256(token.encode()).hexdigest())


def _age(app, token, **delta):
    """As if the session had last been used `delta` ago."""
    with _factory(app)() as s:
        s.get(WebSession, hashlib.sha256(token.encode()).hexdigest()).last_seen_at = utcnow() - timedelta(**delta)
        s.commit()


def _current(client, token):
    items = client.get("/api/v1/auth/sessions", headers=_bearer(token)).json()["items"]
    return next(i for i in items if i["current"])


def _actions(app):
    with _factory(app)() as s:
        return [(a.action, a.detail) for a in s.scalars(select(AuditLog).order_by(AuditLog.ts))]


# --- keep me signed in ------------------------------------------------------------------------------


def test_a_login_without_the_option_is_as_before(env):  # noqa: F811
    app, client = env
    _create_user(client)
    token = _login(client).json()["token"]
    row = _row(app, token)
    assert row.idle_ttl_seconds is None and row.device_key_id is None
    assert timedelta(days=29) < as_utc(row.expires_at) - utcnow() <= timedelta(days=30)
    assert _current(client, token) | {"remember": False, "touch_id": False} == _current(client, token)
    _age(app, token, days=7, seconds=1)
    assert _me(client, token) == 401


def test_remembered_login_lasts_longer_and_still_ends(env):  # noqa: F811
    app, client = env
    _create_user(client)
    body = {"email": "ana@example.com", "password": PASSWORD, "remember": True}
    token = client.post("/api/v1/auth/login", json=body).json()["token"]
    assert timedelta(days=364) < as_utc(_row(app, token).expires_at) - utcnow() <= timedelta(days=365)
    assert _current(client, token)["remember"] is True
    _age(app, token, days=89)
    assert _me(client, token) == 200
    _age(app, token, days=90, seconds=1)
    assert _me(client, token) == 401
    assert client.get("/api/v1/traces", headers=_bearer(token, "p")).status_code == 401  # the project routes agree


def test_turning_it_on_needs_the_password_and_off_does_not(env):  # noqa: F811
    app, client = env
    _create_user(client)
    token = _login(client).json()["token"]
    assert client.post(REMEMBER, json={"remember": True}, headers=_bearer(token)).status_code == 422
    wrong = client.post(REMEMBER, json={"remember": True, "current_password": "not the password"}, headers=_bearer(token))
    assert wrong.status_code == 403 and _row(app, token).idle_ttl_seconds is None
    on = client.post(REMEMBER, json={"remember": True, "current_password": PASSWORD}, headers=_bearer(token))
    assert on.status_code == 200 and on.json()["remember"] is True
    assert _row(app, token).idle_ttl_seconds == 90 * 86400
    off = client.post(REMEMBER, json={"remember": False}, headers=_bearer(token))
    assert off.status_code == 200
    row = _row(app, token)
    assert row.idle_ttl_seconds is None and as_utc(row.expires_at) - utcnow() <= timedelta(days=30)
    assert client.post(REMEMBER, json={"remember": False}).status_code == 401
    assert [a for a, _ in _actions(app)].count("auth.remember") == 2


def test_turning_it_on_counts_wrong_passwords_like_the_login(env):  # noqa: F811
    _app, client = env
    _create_user(client)
    token = _login(client).json()["token"]
    codes = [
        client.post(REMEMBER, json={"remember": True, "current_password": f"wrong {i}"}, headers=_bearer(token)).status_code
        for i in range(8)
    ]
    assert codes[0] == 403 and codes[-1] == 429


def test_logout_and_password_change_end_a_remembered_session(env):  # noqa: F811
    _app, client = env
    _create_user(client)
    body = {"email": "ana@example.com", "password": PASSWORD, "remember": True}
    a, b, c = (client.post("/api/v1/auth/login", json=body).json()["token"] for _ in range(3))
    assert client.post("/api/v1/auth/logout", headers=_bearer(a)).status_code == 204
    assert _me(client, a) == 401
    change = {"current_password": PASSWORD, "new_password": "a brand new passphrase"}
    assert client.post("/api/v1/auth/password", json=change, headers=_bearer(b)).status_code == 204
    assert _me(client, b) == 200 and _me(client, c) == 401


# --- Touch ID ---------------------------------------------------------------------------------------


def test_register_then_log_in_with_the_key(env):  # noqa: F811
    app, client = env
    _create_user(client)
    token = _login(client).json()["token"]
    key = MacKey()
    created = key.register(client, token)
    assert created.status_code == 201 and set(created.json()) == {"id", "name", "created_at", "last_used_at"}
    assert _current(client, token)["touch_id"] is True
    resp = key.login(client)
    assert resp.status_code == 200, resp.text
    fresh = resp.json()["token"]
    assert set(resp.json()) == set(_login(client).json())
    assert _me(client, fresh) == 200 and _current(client, fresh)["touch_id"] is True
    assert _me(client, token) == 401  # one session per key
    items = client.get(KEYS, headers=_bearer(fresh)).json()["items"]
    assert [i["name"] for i in items] == ["MacBook Pro"] and items[0]["last_used_at"]
    logins = [d for a, d in _actions(app) if a == "auth.login" and d.get("method") == "touch_id"]
    assert len(logins) == 1 and logins[0]["device_key"] == key.id


def test_a_challenge_works_once_and_expires(env):  # noqa: F811
    app, client = env
    _create_user(client)
    key = MacKey()
    key.register(client, _login(client).json()["token"])
    first = client.post(f"{KEYS}/{key.id}/challenge").json()
    assert first["expires_in"] == 120
    second = client.post(f"{KEYS}/{key.id}/challenge").json()["challenge"]
    assert key.login(client, first["challenge"]).status_code == 401  # replaced by the second
    assert key.login(client, second).status_code == 200
    assert key.login(client, second).status_code == 401  # replay
    late = client.post(f"{KEYS}/{key.id}/challenge").json()["challenge"]
    with _factory(app)() as s:
        row = s.get(DeviceKey, key.id)
        assert row.challenge_hash == hashlib.sha256(late.encode()).hexdigest()  # never the challenge itself
        row.challenge_expires_at = utcnow() - timedelta(seconds=1)
        s.commit()
    assert key.login(client, late).status_code == 401


def test_a_wrong_signature_spends_the_challenge_and_is_audited(env):  # noqa: F811
    app, client = env
    _create_user(client)
    key, other = MacKey(), MacKey()
    key.register(client, _login(client).json()["token"])
    challenge = client.post(f"{KEYS}/{key.id}/challenge").json()["challenge"]
    forged = other.sign(device_keys.login_message(key.id, challenge))
    assert key.login(client, challenge, forged).status_code == 401
    assert key.login(client, challenge).status_code == 401  # even the right one, now
    # A signature made for another purpose does not log in.
    challenge = client.post(f"{KEYS}/{key.id}/challenge").json()["challenge"]
    assert key.login(client, challenge, key.sign(device_keys.register_message(key.public))).status_code == 401
    failed = [d for a, d in _actions(app) if a == "auth.login_failed"]
    assert len(failed) == 2 and all(d["method"] == "touch_id" for d in failed)
    assert client.post(LOGIN, json={"key_id": key.id, "challenge": "x", "signature": "%%"}).status_code == 401
    bad = client.post(LOGIN, json={"key_id": key.id, "signature": "secret-ish"})
    assert bad.status_code == 422 and "secret-ish" not in bad.text


def test_registering_needs_the_password_and_the_private_half(env):  # noqa: F811
    app, client = env
    _create_user(client)
    token = _login(client).json()["token"]
    key, other = MacKey(), MacKey()
    assert key.register(client, token, password="not the password").status_code == 403
    stolen = other.sign(device_keys.register_message(key.public))
    assert key.register(client, token, signature=stolen).status_code == 422
    for bad in ("AAAA", "not base64!", base64.b64encode(b"\x04" + b"\x01" * 64).decode()):
        assert key.register(client, token, public_key=bad).status_code == 422
    assert key.register(client, token, name=" \n ").status_code == 422
    assert client.post(KEYS, json={}, headers={}).status_code == 401
    with _factory(app)() as s:
        assert s.scalars(select(DeviceKey)).all() == []
    assert key.register(client, token).status_code == 201
    assert key.register(client, token).status_code == 422  # already there
    assert "auth.device_key_add_failed" in [a for a, _ in _actions(app)]


def test_removing_a_key_ends_what_it_opened(env):  # noqa: F811
    _app, client = env
    _create_user(client)
    _create_user(client, email="bob@example.com")
    key = MacKey()
    key.register(client, _login(client).json()["token"])
    opened = key.login(client).json()["token"]
    browser = _login(client).json()["token"]
    bob = _login(client, email="bob@example.com").json()["token"]
    assert client.get(KEYS, headers=_bearer(bob)).json()["items"] == []
    assert client.delete(f"{KEYS}/{key.id}", headers=_bearer(bob)).status_code == 404
    assert client.delete(f"{KEYS}/{key.id}", headers=_bearer(browser)).status_code == 204
    assert _me(client, opened) == 401 and _me(client, browser) == 200
    assert client.post(f"{KEYS}/{key.id}/challenge").status_code == 404
    assert client.delete(f"{KEYS}/{key.id}", headers=_bearer(browser)).status_code == 404
    # Turned off from the app itself: the session that asks goes on, without the key.
    mine = MacKey()
    mine.register(client, browser)
    assert client.delete(f"{KEYS}/{mine.id}", headers=_bearer(browser)).status_code == 204
    assert _me(client, browser) == 200 and _current(client, browser)["touch_id"] is False


def test_password_change_removes_the_keys_of_other_devices(env):  # noqa: F811
    _app, client = env
    _create_user(client)
    mine, theirs = MacKey(), MacKey()
    mine.register(client, _login(client).json()["token"])
    theirs.register(client, _login(client).json()["token"], name="Other Mac")
    token = mine.login(client).json()["token"]
    change = {"current_password": PASSWORD, "new_password": "a brand new passphrase"}
    assert client.post("/api/v1/auth/password", json=change, headers=_bearer(token)).status_code == 204
    assert client.post(f"{KEYS}/{theirs.id}/challenge").status_code == 404
    assert mine.login(client).status_code == 200


def test_keys_per_user_are_capped(env, monkeypatch):  # noqa: F811
    _app, client = env
    monkeypatch.setattr(device_keys, "MAX_KEYS_PER_USER", 2)
    _create_user(client)
    token = _login(client).json()["token"]
    assert [MacKey().register(client, token).status_code for _ in range(3)] == [201, 201, 422]


def test_the_signed_texts_are_the_ones_of_the_app():
    """Written in three places: here, `apps/mac/Sources/Core.swift` (its tests hold the same strings) and the web's mock."""
    assert device_keys.register_message("BPub=") == b"matrix-touch-id-register-v1\nBPub="
    assert device_keys.login_message("k1", "c1") == b"matrix-touch-id-login-v1\nk1\nc1"


# --- revision 0029 ----------------------------------------------------------------------------------


def _round_trip(url: str) -> None:
    cfg = alembic_cfg(url, ini=False)
    eng = make_engine(url)

    def sessions():
        with eng.connect() as conn:
            return conn.execute(sa.text("SELECT id FROM web_sessions ORDER BY id")).scalars().all()

    def diff():
        with eng.connect() as conn:
            return compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)

    try:
        command.upgrade(cfg, "0028")
        with eng.begin() as conn:
            conn.execute(sa.text(
                "INSERT INTO users (id, email, name, password_hash, created_at) "
                "VALUES ('u1', 'a@b.co', 'A', 'x', CURRENT_TIMESTAMP)"
            ))
            conn.execute(sa.text(
                "INSERT INTO web_sessions (id, user_id, created_at, last_seen_at, expires_at) "
                "VALUES ('s1', 'u1', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ))
        command.upgrade(cfg, "head")
        assert db_revision(eng) == HEAD and diff() == [] and sessions() == ["s1"]
        with eng.begin() as conn:
            conn.execute(sa.text(
                "INSERT INTO device_keys (id, user_id, name, public_key, created_at) "
                "VALUES ('k1', 'u1', 'Mac', 'pub', CURRENT_TIMESTAMP)"
            ))
            conn.execute(sa.text("UPDATE web_sessions SET device_key_id = 'k1', idle_ttl_seconds = 60"))
        command.downgrade(cfg, "0028")
        assert db_revision(eng) == "0028" and sessions() == ["s1"]
        assert "device_keys" not in sa.inspect(eng).get_table_names()
        command.upgrade(cfg, "head")
        assert diff() == [] and sessions() == ["s1"]
    finally:
        eng.dispose()


def test_0029_round_trip_sqlite(tmp_path):
    _round_trip(f"sqlite:///{tmp_path / 'mig_0029.db'}")


@pytest.mark.skipif(not PG_URL, reason="MATRIX_TEST_DATABASE_URL not set")
def test_0029_round_trip_postgres():
    with private_pg_schema("k1_mig") as url:
        _round_trip(url)
