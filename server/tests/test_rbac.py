"""G0 security tests: users, sessions, login throttling, RBAC on every route, members, keys, audit."""

from __future__ import annotations

import hashlib
import os
import re
from datetime import timedelta

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from otlp_payloads import full_request
from rbac_helpers import (
    PASSWORD,
    add_membership,
    make_user,
    member_headers,
    session_headers,
    session_token,
)
from sqlalchemy import select, text

from matrix_server import auth, users
from matrix_server.app import create_app
from matrix_server.config import Settings
from matrix_server.projects import PURGE_SPANS_JOB
from matrix_server.storage.db import Base, make_engine, utcnow
from matrix_server.storage.models import (
    ApiKey,
    AuditLog,
    Dataset,
    Job,
    LoginAttempt,
    LoginKnownIp,
    Membership,
    Project,
    WebSession,
)
from matrix_server.workers import handlers, online_handlers

PG_URL = os.environ.get("MATRIX_TEST_DATABASE_URL")
ADMIN = {"Authorization": "Bearer adm"}
PB = {"Content-Type": "application/x-protobuf"}
MUTATING = {"POST", "PUT", "PATCH", "DELETE"}
# The login with Touch ID (ADR-025): the challenge and the signature over it, before there is a session.
TOUCH_ID_LOGIN = {("POST", "/api/v1/auth/device-keys/{key_id}/challenge"), ("POST", "/api/v1/auth/device-login")}


def _drop(url):
    eng = make_engine(url)
    Base.metadata.drop_all(eng)
    eng.dispose()


@pytest.fixture(params=["sqlite", "postgres"])
def db_url(request, tmp_path):
    if request.param == "sqlite":
        yield f"sqlite:///{tmp_path}/m.db"
        return
    if not PG_URL:
        pytest.skip("MATRIX_TEST_DATABASE_URL not set")
    _drop(PG_URL)
    yield PG_URL
    _drop(PG_URL)


PROXY_PEER = ("172.18.0.5", 50000)  # e.g. the web container on the compose network
PROXY_NET = "172.16.0.0/12"


def _make(url, peer=None, **settings):
    app = create_app(Settings(database_url=url, admin_token="adm", **settings))
    return app, (TestClient(app, client=peer) if peer else TestClient(app))


def _make_proxied(url, header, **settings):
    """App behind a trusted reverse proxy: the peer is inside MATRIX_TRUSTED_PROXIES."""
    return _make(url, peer=PROXY_PEER, trusted_proxy_header=header, trusted_proxies=PROXY_NET, **settings)


@pytest.fixture
def env(db_url):
    app, client = _make(db_url)
    try:
        yield app, client
    finally:
        app.state.db_engine.dispose()


def _factory(app):
    return app.state.session_factory


def _project(client, name="one", owner_email=None):
    body = {"name": name, **({"owner_email": owner_email} if owner_email else {})}
    resp = client.post("/api/v1/admin/projects", json=body, headers=ADMIN)
    assert resp.status_code == 201, resp.text
    return resp.json()["project"]["id"], resp.json()["api_key"]


def _key(app, project_id, scopes):
    with _factory(app)() as s:
        plaintext = auth.create_api_key(s, project_id, name="t", scopes=scopes)
        s.commit()
    return {"Authorization": f"Bearer {plaintext}"}


def _create_user(client, email="ana@example.com", password=PASSWORD, name="Ana"):
    resp = client.post("/api/v1/admin/users", json={"email": email, "name": name, "password": password}, headers=ADMIN)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _login(client, email="ana@example.com", password=PASSWORD, **headers):
    return client.post("/api/v1/auth/login", json={"email": email, "password": password}, headers=headers)


def _bearer(token, project_id=None):
    h = {"Authorization": f"Bearer {token}"}
    if project_id:
        h["X-Matrix-Project"] = project_id
    return h


# --- route inventory ---------------------------------------------------------------------------------


def _routes(app):
    for r in app.routes:
        if hasattr(r, "effective_route_contexts"):
            yield from r.effective_route_contexts()
        elif isinstance(r, APIRoute):
            yield r


def _guards(dependant, out=None):
    out = [] if out is None else out
    for d in dependant.dependencies:
        if hasattr(d.call, "rbac"):
            out.append(d.call.rbac)
        if d.call is auth.require_admin:
            out.append("platform")
        _guards(d, out)
    return out


def _project_routes(app):
    """(method, path, spec) of every mutating route guarded by a project-scoped `require`."""
    found = []
    for route in _routes(app):
        specs = [g for g in _guards(route.dependant) if g != "platform" and g.project_from == "project"]
        for method in route.methods & MUTATING:
            for spec in specs:
                found.append((method, route.path, spec))
    return found


def _project_admin_routes(app):
    """(method, path, spec) of every project-scoped route (including GET) requiring ADMIN+."""
    found = []
    for route in _routes(app):
        specs = [
            g for g in _guards(route.dependant)
            if g != "platform" and g.project_from == "project" and g.min_role is not None and g.min_role >= auth.Role.ADMIN
        ]
        for method in sorted(route.methods):
            for spec in specs:
                found.append((method, route.path, spec))
    return found


def _fill(path, project_id):
    return re.sub(r"\{(\w+)(:\w+)?\}", lambda m: project_id if m.group(1) == "project_id" else "nope", path)


def test_every_mutating_route_declares_rbac(tmp_path):
    app, _ = _make(f"sqlite:///{tmp_path}/m.db")
    public = {("POST", "/api/v1/auth/login"), *TOUCH_ID_LOGIN}
    seen = 0
    for route in _routes(app):
        if not (route.path.startswith("/api/v1/") or route.path == "/v1/traces"):
            continue
        guards = _guards(route.dependant)
        for method in route.methods:
            if (method, route.path) in public:
                continue
            seen += 1
            if route.path.startswith("/api/v1/admin/"):
                assert "platform" in guards, (method, route.path)
            else:
                assert any(g != "platform" for g in guards), f"{method} {route.path} has no require(...)"
            if method in MUTATING and not route.path.startswith(("/api/v1/admin/", "/api/v1/auth/")):
                specs = [g for g in guards if g != "platform"]
                # Writes need member (or a write/ingest scope); only session routes have no project.
                assert all(
                    s.project_from == "none" or s.min_role >= auth.Role.MEMBER or s.scope in ("write", "ingest")
                    for s in specs
                ), (method, route.path)
    assert seen > 40


def test_every_route_is_authenticated_except_the_public_ones(tmp_path):
    """T3: ALL mounted routes, every method and prefix (`main`'s routers included), carry a guard:
    `require(...)`, `require_user` or the platform `require_admin`. Public: health and the logins only
    (FastAPI's /docs and /openapi.json are plain Starlette routes, not APIRoutes)."""
    app, _ = _make(f"sqlite:///{tmp_path}/m.db")
    public = {("GET", "/health"), ("GET", "/ready"), ("POST", "/api/v1/auth/login"), *TOUCH_ID_LOGIN}
    unguarded = []
    for route in _routes(app):
        guards = _guards(route.dependant)
        for method in route.methods:
            if (method, route.path) in public:
                assert not guards, (method, route.path)
                continue
            if not guards:
                unguarded.append((method, route.path))
            elif method in MUTATING and route.path.startswith("/api/v1/") and not route.path.startswith(
                ("/api/v1/admin/", "/api/v1/auth/")
            ):
                specs = [g for g in guards if g != "platform"]
                assert specs and all(s.project_from == "none" or s.min_role > auth.Role.VIEWER or s.scope in ("write", "ingest") for s in specs), (method, route.path)
    assert unguarded == []
    main_prefixes = (
        "benchmarks",
        "data-sets",
        "datasets",
        "gateway",
        "lineage",
        "mlops",
        "models",
        "safety",
        "sandboxes",
        "sweeps",
        "vectors",
    )
    assert {p for p in main_prefixes if any(r.path.startswith(f"/api/v1/{p}") for r in _routes(app))} == set(main_prefixes)


# --- RBAC on every route family ------------------------------------------------------------------------


def test_viewer_cannot_write_anywhere(env):
    app, client = env
    pid, _ = _project(client)
    viewer = member_headers(_factory(app), pid, auth.Role.VIEWER)
    routes = _project_routes(app)
    assert len(routes) > 30
    for method, path, _spec in routes:
        resp = client.request(method, _fill(path, pid), json={}, headers=viewer)
        assert resp.status_code == 403, (method, path, resp.status_code, resp.text)
        assert resp.json()["detail"].startswith("requires ")
    # ...but reads work
    for path in ("/api/v1/traces", "/api/v1/datasets", "/api/v1/prompts", "/api/v1/rules", "/api/v1/alerts"):
        assert client.get(path, headers=viewer).status_code == 200, path


def test_member_cannot_reach_admin_routes(env):
    app, client = env
    pid, _ = _project(client)
    member = member_headers(_factory(app), pid, auth.Role.MEMBER)
    admin_routes = [(m, p) for m, p, _spec in _project_admin_routes(app)]
    assert {
        ("GET", "/api/v1/models/{model_id}/webhooks"),
        ("GET", "/api/v1/mlops/models/{model_id}/webhooks"),
        ("DELETE", "/api/v1/data-sets/{name}"),
    } <= set(admin_routes)
    for method, path in admin_routes:
        kwargs = {"json": {}} if method in MUTATING else {}
        resp = client.request(method, _fill(path, pid), headers=member, **kwargs)
        assert resp.status_code == 403, (method, path, resp.status_code, resp.text)
    for path in ("members", "keys", "audit-log"):
        assert client.get(f"/api/v1/projects/{pid}/{path}", headers=member).status_code == 403


def test_read_key_cannot_write(env):
    app, client = env
    pid, _ = _project(client)
    read_key = _key(app, pid, ["read"])
    for method, path, _spec in _project_routes(app):
        resp = client.request(method, _fill(path, pid), json={}, headers=read_key)
        assert resp.status_code == 403, (method, path, resp.status_code)
    assert client.get("/api/v1/traces", headers=read_key).status_code == 200


def test_key_never_reaches_admin_routes(env):
    app, client = env
    pid, full_key = _project(client)
    headers = {"Authorization": f"Bearer {full_key}"}
    admin_routes = [(m, p) for m, p, _s in _project_admin_routes(app)]
    assert {
        ("POST", "/api/v1/rules"),
        ("POST", "/api/v1/projects/{project_id}/keys"),
        ("GET", "/api/v1/models/{model_id}/webhooks"),
        ("GET", "/api/v1/mlops/models/{model_id}/webhooks"),
        ("DELETE", "/api/v1/data-sets/{name}"),
    } <= set(admin_routes)
    for method, path in admin_routes:
        kwargs = {"json": {}} if method in MUTATING else {}
        resp = client.request(method, _fill(path, pid), headers=headers, **kwargs)
        assert resp.status_code == 403, (method, path, resp.status_code, resp.text)
    for path in ("members", "keys", "audit-log"):
        assert client.get(f"/api/v1/projects/{pid}/{path}", headers=headers).status_code == 403
    # Session-only routes refuse keys too.
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 403
    assert client.get("/api/v1/projects", headers=headers).status_code == 403


def test_write_key_writes_and_production_label_is_admin_only(env):
    app, client = env
    pid, _ = _project(client)
    write_key = _key(app, pid, ["write"])  # write implies read
    prompt = {"name": "greet", "type": "text", "template": "hi"}
    assert client.post("/api/v1/prompts", json=prompt, headers=write_key).status_code == 201
    assert client.get("/api/v1/prompts", headers=write_key).status_code == 200
    move = {"label": "production", "version": 1}
    assert client.post("/api/v1/prompts/greet/labels", json=move, headers=write_key).status_code == 403
    assert client.post("/api/v1/prompts", json={**prompt, "labels": ["production"]}, headers=write_key).status_code == 403
    assert client.post("/api/v1/prompts/greet/labels", json={"label": "staging", "version": 1}, headers=write_key).status_code == 200
    member = member_headers(_factory(app), pid, auth.Role.MEMBER)
    assert client.post("/api/v1/prompts/greet/labels", json=move, headers=member).status_code == 403
    admin = member_headers(_factory(app), pid, auth.Role.ADMIN)
    assert client.post("/api/v1/prompts/greet/labels", json=move, headers=admin).status_code == 200


def test_ingest_scope(env):
    app, client = env
    pid, _ = _project(client)
    body = full_request().SerializeToString()
    ingest_key = _key(app, pid, ["ingest"])
    assert client.post("/v1/traces", content=body, headers={**PB, **ingest_key}).status_code == 200
    assert client.get("/api/v1/traces", headers=ingest_key).status_code == 403
    assert client.post("/api/v1/datasets", json={"name": "d"}, headers=ingest_key).status_code == 403
    read_key = _key(app, pid, ["read"])
    resp = client.post("/v1/traces", content=body, headers={**PB, **read_key})
    assert resp.status_code == 403 and resp.json()["detail"] == "requires scope ingest"
    factory = _factory(app)
    assert client.post("/v1/traces", content=body, headers={**PB, **member_headers(factory, pid, "member")}).status_code == 200
    assert client.post("/v1/traces", content=body, headers={**PB, **member_headers(factory, pid, "viewer")}).status_code == 403


def test_legacy_keys_keep_all_scopes(env):
    app, client = env
    _pid, key = _project(client)
    with _factory(app)() as s:  # a key row from before G0: scopes left to the column default
        s.execute(text("UPDATE api_keys SET scopes = DEFAULT" if s.get_bind().dialect.name != "sqlite"
                       else "UPDATE api_keys SET scopes = '[\"ingest\", \"read\", \"write\"]'"))
        s.commit()
        assert sorted(s.scalar(select(ApiKey.scopes))) == ["ingest", "read", "write"]
    for i, headers in enumerate(({"Authorization": f"Bearer {key}"}, {"x-matrix-api-key": key})):
        assert client.post("/api/v1/datasets", json={"name": f"d{i}"}, headers=headers).status_code == 201
    assert auth.key_scopes(None) == auth.ALL_SCOPES


# --- credentials and project selection ------------------------------------------------------------------


def test_credential_errors(env):
    app, client = env
    pid, key = _project(client)
    resp = client.get("/api/v1/traces")
    assert resp.status_code == 401 and resp.headers["www-authenticate"] == "Bearer"
    assert resp.json() == {"detail": "invalid or missing credentials"}
    assert client.get("/api/v1/traces", headers=_bearer("mxs_" + "x" * 43, pid)).status_code == 401
    user = make_user(_factory(app))
    add_membership(_factory(app), user, pid, "viewer")
    token = session_token(_factory(app), user)
    resp = client.get("/api/v1/traces", headers=_bearer(token))
    assert resp.status_code == 400 and resp.json()["detail"] == "X-Matrix-Project required"
    # A key may not name another project.
    other, _ = _project(client, "two")
    assert client.get("/api/v1/traces", headers={"Authorization": f"Bearer {key}", "X-Matrix-Project": other}).status_code == 404
    assert client.get("/api/v1/traces", headers={"Authorization": f"Bearer {key}", "X-Matrix-Project": pid}).status_code == 200


def test_session_of_user_a_on_project_b_is_404(env):
    app, client = env
    factory = _factory(app)
    pa, _ = _project(client, "a")
    pb, _ = _project(client, "b")
    user = make_user(factory)
    add_membership(factory, user, pa, "owner")
    token = session_token(factory, user)
    assert client.get("/api/v1/traces", headers=_bearer(token, pa)).status_code == 200
    for method, path in [("GET", "/api/v1/traces"), ("POST", "/api/v1/datasets"), ("GET", "/api/v1/rules")]:
        resp = client.request(method, path, json={"name": "x"}, headers=_bearer(token, pb))
        assert resp.status_code == 404 and resp.json() == {"detail": "project not found"}
    for path in ("members", "keys", "audit-log"):
        assert client.get(f"/api/v1/projects/{pb}/{path}", headers=_bearer(token)).status_code == 404
        # header and path disagree
        assert client.get(f"/api/v1/projects/{pb}/{path}", headers=_bearer(token, pa)).status_code == 404
    assert client.delete(f"/api/v1/projects/{pb}", headers=_bearer(token)).status_code == 404
    assert client.get("/api/v1/traces", headers=_bearer(token, "does-not-exist")).status_code == 404


# --- login, sessions, passwords ------------------------------------------------------------------------


def test_login_me_logout_and_token_reuse(env):
    _app, client = env
    user = _create_user(client)
    pid, _ = _project(client, "one", owner_email="ANA@example.com")
    resp = _login(client, " Ana@Example.com ")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    token = body["token"]
    assert re.fullmatch(r"mxs_[A-Za-z0-9_-]{43}", token)
    assert body["user"]["id"] == user["id"] and body["user"]["last_login_at"]
    assert body["memberships"] == [{"project": {"id": pid, "name": "one"}, "role": "owner"}]
    assert body["expires_at"].endswith("Z")
    me = client.get("/api/v1/auth/me", headers=_bearer(token)).json()
    assert me["user"]["email"] == "ana@example.com" and me["memberships"][0]["role"] == "owner"
    assert client.get("/api/v1/projects", headers=_bearer(token)).json()["items"] == body["memberships"]
    assert client.get("/api/v1/traces", headers=_bearer(token, pid)).status_code == 200
    assert client.post("/api/v1/auth/logout", headers=_bearer(token)).status_code == 204
    for path, headers in (("/api/v1/auth/me", _bearer(token)), ("/api/v1/traces", _bearer(token, pid))):
        assert client.get(path, headers=headers).status_code == 401
    assert client.post("/api/v1/auth/logout", headers=_bearer(token)).status_code == 401


def test_login_failures_are_generic(env):
    _app, client = env
    _create_user(client)
    wrong = _login(client, password="x" * 20)
    unknown = _login(client, email="nobody@example.com", password="x" * 20)
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() == {"detail": "invalid email or password"}
    assert _login(client, password=PASSWORD + "x" * 300).status_code == 401  # too long: verified, refused
    resp = client.post("/api/v1/auth/login", json={"email": "ana@example.com"})
    assert resp.status_code == 422 and "input" not in resp.text


class _SpyHasher:
    def __init__(self, real):
        self.real = real
        self.verified = []

    def verify(self, hashed, password):
        self.verified.append(hashed)
        return self.real.verify(hashed, password)

    def __getattr__(self, name):
        return getattr(self.real, name)


def test_unknown_user_costs_one_verification(env, monkeypatch):
    _app, client = env
    _create_user(client)
    spy = _SpyHasher(users.password_hasher)
    monkeypatch.setattr(users, "password_hasher", spy)
    _login(client, password="wrong password!!")
    _login(client, email="ghost@example.com", password="wrong password!!")
    assert len(spy.verified) == 2
    known, unknown = spy.verified
    assert unknown == users.dummy_hash() and known != unknown
    assert known.startswith("$argon2id$") and unknown.startswith("$argon2id$")


def test_rehash_on_login_when_parameters_change(env):
    app, client = env
    from argon2 import PasswordHasher

    _create_user(client)
    weak = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1).hash(PASSWORD)
    with _factory(app)() as s:
        s.execute(text("UPDATE users SET password_hash = :h"), {"h": weak})
        s.commit()
    assert _login(client).status_code == 200
    with _factory(app)() as s:
        stored = s.scalar(text("SELECT password_hash FROM users"))
    assert stored != weak and not users.password_hasher.check_needs_rehash(stored)


def test_lockout_retry_after_and_reset(env):
    app, client = env
    _create_user(client)
    for _ in range(users.PAIR_MAX_FAILURES):
        assert _login(client, password="bad password 1").status_code == 401
    locked = _login(client)  # even the right password is refused while locked
    assert locked.status_code == 429 and locked.headers["retry-after"] == "60"
    # An unknown e-mail is locked exactly the same way.
    for _ in range(users.PAIR_MAX_FAILURES):
        assert _login(client, email="ghost@example.com", password="bad password 1").status_code == 401
    assert _login(client, email="ghost@example.com", password="bad password 1").status_code == 429

    def expire_locks():
        with _factory(app)() as s:
            for row in s.scalars(select(LoginAttempt)):
                if row.locked_until is not None:
                    row.locked_until = utcnow() - timedelta(seconds=1)
            s.commit()

    expire_locks()
    for _ in range(users.PAIR_MAX_FAILURES):
        _login(client, password="bad password 2")
    again = _login(client)
    assert again.status_code == 429 and again.headers["retry-after"] == "120"  # escalated
    expire_locks()
    assert _login(client).status_code == 200  # success resets the pair
    pair = users.attempt_key("ana@example.com", "testclient")
    with _factory(app)() as s:
        assert s.get(LoginAttempt, pair) is None
        dump = " ".join(str(v) for row in s.execute(text("SELECT * FROM login_attempts")) for v in row)
    assert "ana@example.com" not in dump and "ghost" not in dump


@pytest.mark.parametrize("peer", [None, ("172.18.0.5", 50000), ("127.0.0.1", 50000), ("10.1.2.3", 50000)])
def test_failures_without_a_real_client_ip_never_lock_everyone(db_url, peer):
    """HIGH (review 7): behind the web container with MATRIX_WEB_TRUST_FORWARDED_FOR=0 every client
    shares the container's address; 30 anonymous failures used to lock every user's login."""
    app, client = _make(db_url, peer=peer)
    try:
        _create_user(client)
        for i in range(users.IP_MAX_FAILURES + 5):
            assert _login(client, email=f"spray{i}@example.com", password="bad password!").status_code == 401
        assert _login(client, email="fresh@example.com", password="bad password!").status_code == 401
        assert _login(client).status_code == 200  # another user is not locked out
        with _factory(app)() as s:
            ip = users.client_network(peer[0] if peer else "testclient")
            assert s.get(LoginAttempt, users.ip_key(ip)) is None  # no shared IP key at all
        # The pair and e-mail keys still apply.
        for _ in range(users.PAIR_MAX_FAILURES):
            assert _login(client, password="bad password!").status_code == 401
        assert _login(client).status_code == 429
    finally:
        app.state.db_engine.dispose()


def test_ip_limit_applies_to_a_real_client_ip(db_url):
    # A direct connection from a public address: that address is the client's own.
    app, client = _make(db_url, peer=("8.8.8.8", 50000))
    try:
        for i in range(users.IP_MAX_FAILURES):
            assert _login(client, email=f"spray{i}@example.com", password="bad password!").status_code == 401
        resp = _login(client, email="fresh@example.com", password="bad password!")
        assert resp.status_code == 429 and int(resp.headers["retry-after"]) > 0
        # Without the setting, a forged header changes nothing.
        resp = _login(client, email="fresh@example.com", password="bad password!", **{"X-Forwarded-For": "203.0.113.9"})
        assert resp.status_code == 429
    finally:
        app.state.db_engine.dispose()
    # The address forwarded by a trusted proxy is real too: the IP lock holds per forwarded client.
    app, client = _make_proxied(db_url, "X-Forwarded-For")
    try:
        _create_user(client, email="bia@example.com")
        proxied = {"X-Forwarded-For": "198.51.100.1, 203.0.113.7"}
        for i in range(users.IP_MAX_FAILURES):
            assert _login(client, email=f"spray{i}@example.com", password="bad password!", **proxied).status_code == 401
        assert _login(client, email="bia@example.com", **proxied).status_code == 429
        # Another real client behind the same proxy is not locked by the first one.
        assert _login(client, email="bia@example.com", **{"X-Forwarded-For": "203.0.113.8"}).status_code == 200
        for _ in range(users.PAIR_MAX_FAILURES):
            assert _login(client, email="bia@example.com", password="bad password!", **{"X-Forwarded-For": "203.0.113.9"}).status_code == 401
        assert _login(client, email="bia@example.com", **{"X-Forwarded-For": "203.0.113.9"}).status_code == 429
        with _factory(app)() as s:
            ips = set(s.scalars(select(WebSession.ip)))
        assert ips == {"203.0.113.8"}
    finally:
        app.state.db_engine.dispose()


@pytest.mark.parametrize(
    ("peer", "trusted", "expected"),
    [
        (("172.18.0.5", 50000), "", "172.18.0.5"),  # empty list: the header is never trusted
        (("8.8.8.8", 50000), "10.0.0.0/8,192.168.0.0/16", "8.8.8.8"),  # peer outside the list
        (("172.18.0.5", 50000), "10.0.0.0/8, 172.16.0.0/12", "203.0.113.7"),  # in the list: rightmost entry
        (("10.0.0.9", 50000), "10.0.0.9", "203.0.113.7"),  # a single address
        (None, "0.0.0.0/0", "testclient"),  # a peer that is not an address is never trusted
    ],
)
def test_proxy_header_only_from_trusted_peers(db_url, peer, trusted, expected):
    """MEDIUM (review 7): MATRIX_TRUSTED_PROXY_HEADER used to be accepted from any peer."""
    app, client = _make(db_url, peer=peer, trusted_proxy_header="X-Forwarded-For", trusted_proxies=trusted)
    try:
        _create_user(client)
        assert _login(client, **{"X-Forwarded-For": "198.51.100.1, 203.0.113.7"}).status_code == 200
        with _factory(app)() as s:
            assert set(s.scalars(select(WebSession.ip))) == {expected}
    finally:
        app.state.db_engine.dispose()


def test_forged_header_from_an_untrusted_public_peer_does_not_dodge_the_ip_lock(db_url):
    app, client = _make(db_url, peer=("8.8.8.8", 50000), trusted_proxy_header="X-Real-IP",
                        trusted_proxies="172.16.0.0/12")
    try:
        for i in range(users.IP_MAX_FAILURES):
            h = {"X-Real-IP": f"198.51.100.{i + 1}"}
            assert _login(client, email=f"spray{i}@example.com", password="bad password!", **h).status_code == 401
        assert _login(client, email="x@example.com", password="bad password!", **{"X-Real-IP": "1.1.1.1"}).status_code == 429
    finally:
        app.state.db_engine.dispose()


def test_correct_login_that_reaches_the_ip_limit_does_not_lock_the_ip(db_url):
    """LOW (review 7): a correct login counted as the 30th attempt used to leave the IP locked."""
    app, client = _make(db_url, peer=("8.8.8.8", 50000))
    try:
        _create_user(client)
        for i in range(users.IP_MAX_FAILURES - 1):
            assert _login(client, email=f"spray{i}@example.com", password="bad password!").status_code == 401
        assert _login(client).status_code == 200  # the 30th counted attempt, and it is right
        with _factory(app)() as s:
            row = s.get(LoginAttempt, users.ip_key("8.8.8.8"))
            assert row.locked_until is None and row.lock_count == 0 and row.count == users.IP_MAX_FAILURES - 1
        # Not locked; the next failure is the 30th and locks it as before.
        assert _login(client, email="other@example.com", password="bad password!").status_code == 401
        assert _login(client, email="other2@example.com", password="bad password!").status_code == 429
    finally:
        app.state.db_engine.dispose()


def test_reserve_survives_a_purge_between_insert_and_select(env, monkeypatch):
    """LOW (review 7): a concurrent purge deleting the throttle row made the login answer 500."""
    from sqlalchemy import delete
    from sqlalchemy.orm import Session

    app, _ = env
    real_get = Session.get
    purged = []

    def racing_get(self, entity, ident, **kw):
        if entity is LoginAttempt and kw.get("with_for_update") and not purged:
            purged.append(ident)  # the purge wins the race once
            self.execute(delete(LoginAttempt).where(LoginAttempt.key == ident))
        return real_get(self, entity, ident, **kw)

    monkeypatch.setattr(Session, "get", racing_get)
    with _factory(app)() as s:
        assert users.reserve_login_attempt(s, "a@b.com", "8.8.8.8") is None
        s.commit()
        assert purged and s.get(LoginAttempt, purged[0]).count == 1


@pytest.fixture
def pg_url():
    if not PG_URL:
        pytest.skip("MATRIX_TEST_DATABASE_URL not set")
    _drop(PG_URL)
    yield PG_URL
    _drop(PG_URL)


def test_purge_vs_reserve(pg_url):
    """The same race for real on PostgreSQL (row locks): the purge deletes the row the reservation
    inserted (a no-op on conflict) before its SELECT ... FOR UPDATE."""
    db_url = pg_url
    import threading
    import time

    from matrix_server.storage.db import init_db, make_session_factory

    eng = make_engine(db_url)
    init_db(eng)
    factory = make_session_factory(eng)
    email, ip = "a@b.com", "10.0.0.1"
    key = users.attempt_key(email, ip)
    with factory() as s, s.begin():
        s.add(LoginAttempt(key=key, window_start=utcnow() - timedelta(hours=1), count=1, lock_count=0))
    purger = factory()
    stale = purger.scalars(
        select(LoginAttempt.key)
        .where(LoginAttempt.window_start < utcnow() - users.FAILURE_WINDOW)
        .with_for_update(skip_locked=True)
    ).all()
    assert key in stale
    res = {}

    def reserve():
        with factory() as r:
            try:
                res["v"] = users.reserve_login_attempt(r, email, ip)
                r.commit()
            except BaseException as e:  # noqa: BLE001
                res["e"] = repr(e)

    t = threading.Thread(target=reserve)
    t.start()
    time.sleep(1.0)  # the reservation's insert is a no-op and its select waits on our row lock
    purger.execute(text("DELETE FROM login_attempts WHERE key = ANY(:k)"), {"k": list(stale)})
    purger.commit()
    purger.close()
    t.join(30)
    eng.dispose()
    assert res == {"v": None}


def test_email_limit_across_ips(db_url):
    app, client = _make_proxied(db_url, "X-Real-IP")
    try:
        _create_user(client)
        for i in range(users.EMAIL_MAX_FAILURES):
            assert _login(client, password="bad password!", **{"X-Real-IP": f"192.0.2.{i + 1}"}).status_code == 401
        assert _login(client, **{"X-Real-IP": "192.0.2.200"}).status_code == 429
    finally:
        app.state.db_engine.dispose()


def test_email_lock_never_locks_the_owner_out_of_a_known_network(db_url):
    """MEDIUM (review 5): the e-mail-only lock let anyone lock any account without credentials."""
    app, client = _make_proxied(db_url, "X-Real-IP")
    try:
        _create_user(client)
        home = {"X-Real-IP": "198.51.100.10"}
        assert _login(client, **home).status_code == 200  # the owner's usual network is remembered
        for i in range(users.EMAIL_MAX_FAILURES):
            assert _login(client, password="bad password!", **{"X-Real-IP": f"192.0.2.{i + 1}"}).status_code == 401
        assert _login(client, **{"X-Real-IP": "192.0.2.200"}).status_code == 429  # unknown network: locked
        assert _login(client, **home).status_code == 200  # known network: the e-mail lock does not apply
        with _factory(app)() as s:
            dump = " ".join(str(v) for row in s.execute(text("SELECT * FROM login_known_ips")) for v in row)
        assert "198.51.100.10" not in dump and "ana@example.com" not in dump
    finally:
        app.state.db_engine.dispose()


def test_ipv6_throttled_per_64(db_url):
    app, client = _make_proxied(db_url, "X-Real-IP")
    try:
        _create_user(client)
        for i in range(users.PAIR_MAX_FAILURES):  # rotating addresses inside one /64
            h = {"X-Real-IP": f"2001:db8:1:2::{i + 1:x}"}
            assert _login(client, password="bad password!", **h).status_code == 401
        assert _login(client, **{"X-Real-IP": "2001:db8:1:2:ffff::9"}).status_code == 429
        assert _login(client, **{"X-Real-IP": "2001:db8:1:3::1"}).status_code == 200  # another /64
        assert users.client_network("2001:db8:1:2:aaaa::1") == "2001:db8:1:2::/64"
        assert users.client_network("::ffff:192.0.2.1") == "192.0.2.1"
    finally:
        app.state.db_engine.dispose()


def test_stale_login_rows_are_purged(env):
    app, client = env
    old = utcnow() - timedelta(days=40)
    with _factory(app)() as s:
        s.add_all([LoginAttempt(key=f"{i:064x}", window_start=old, count=1, lock_count=0) for i in range(50)])
        s.add(LoginAttempt(key="f" * 64, window_start=old, count=0, lock_count=2,
                           locked_until=utcnow() - timedelta(hours=1)))  # escalation still remembered
        s.add(LoginKnownIp(key="e" * 64, last_success_at=old))
        s.add(LoginKnownIp(key="d" * 64, last_success_at=utcnow()))
        s.commit()
    assert _login(client, email="nobody@example.com", password="bad password!").status_code == 401
    with _factory(app)() as s:
        keys = set(s.scalars(select(LoginAttempt.key)))
        known = set(s.scalars(select(LoginKnownIp.key)))
    assert not any(k == f"{i:064x}" for i in range(50) for k in keys)
    assert "f" * 64 in keys and len(keys) == 3  # + the pair and e-mail keys of the failed attempt
    assert known == {"d" * 64}


def test_parallel_burst_verifies_at_most_the_pair_limit(db_url, monkeypatch):
    """LOW (review5/race.py): every parallel attempt ran argon2 before any failure was counted."""
    import collections
    import threading

    app, client = _make(db_url)
    try:
        _create_user(client)
        calls = collections.Counter()
        real_verify = users.verify_password

        def counting_verify(stored, password):
            calls["verify"] += 1
            return real_verify(stored, password)

        monkeypatch.setattr(users, "verify_password", counting_verify)
        results = collections.Counter()
        lock = threading.Lock()
        barrier = threading.Barrier(30)

        def attempt(i):
            barrier.wait()
            r = _login(client, password=f"wrong guess {i:04d}")
            with lock:
                results[r.status_code] += 1

        threads = [threading.Thread(target=attempt, args=(i,)) for i in range(30)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert calls["verify"] <= users.PAIR_MAX_FAILURES, (calls, results)
        assert results[401] == calls["verify"] and results[429] == 30 - calls["verify"]
        assert _login(client).status_code == 429
    finally:
        app.state.db_engine.dispose()


def test_hasher_saturation_returns_503(env, monkeypatch):
    _app, client = env
    _create_user(client)
    users.dummy_hash()
    monkeypatch.setattr(users, "HASH_WAIT_SECONDS", 0.01)
    users.configure_hash_concurrency(1)
    try:
        assert users._hash_slots.acquire(timeout=1)
        resp = _login(client)
        assert resp.status_code == 503 and resp.headers["retry-after"] == "1"
        users._hash_slots.release()
        assert _login(client).status_code == 200
    finally:
        users.configure_hash_concurrency(users.DEFAULT_HASH_CONCURRENCY)


def test_sessions_store_only_hashes(env):
    app, client = env
    _create_user(client)
    token = _login(client).json()["token"]
    with _factory(app)() as s:
        tables = [t for t in Base.metadata.sorted_tables]
        dump = " ".join(str(v) for t in tables for row in s.execute(t.select()) for v in row)
        ids = list(s.scalars(select(WebSession.id)))
    assert token not in dump and token[4:] not in dump and PASSWORD not in dump
    assert ids == [hashlib.sha256(token.encode()).hexdigest()]


def test_session_idle_absolute_expiry_and_sliding(env):
    app, client = env
    factory = _factory(app)
    pid, _ = _project(client)
    user = make_user(factory)
    add_membership(factory, user, pid, "viewer")
    token = session_token(factory, user)
    sid = hashlib.sha256(token.encode()).hexdigest()

    def set_row(**values):
        with factory() as s:
            row = s.get(WebSession, sid)
            for k, v in values.items():
                setattr(row, k, v)
            s.commit()

    def last_seen():
        with factory() as s:
            return s.get(WebSession, sid).last_seen_at

    first = last_seen()
    assert client.get("/api/v1/traces", headers=_bearer(token, pid)).status_code == 200
    assert last_seen() == first  # written at most once a minute
    set_row(last_seen_at=utcnow() - timedelta(minutes=2))
    before = last_seen()
    assert client.get("/api/v1/traces", headers=_bearer(token, pid)).status_code == 200
    assert last_seen() > before  # slid
    set_row(last_seen_at=utcnow() - timedelta(days=7, seconds=1))
    assert client.get("/api/v1/traces", headers=_bearer(token, pid)).status_code == 401
    set_row(last_seen_at=utcnow(), expires_at=utcnow() - timedelta(seconds=1))
    assert client.get("/api/v1/auth/me", headers=_bearer(token)).status_code == 401


def test_password_change_revokes_other_sessions(env):
    _app, client = env
    _create_user(client)
    a = _login(client).json()["token"]
    b = _login(client).json()["token"]
    url = "/api/v1/auth/password"
    assert client.post(url, json={"current_password": "wrong password", "new_password": "n" * 12}, headers=_bearer(a)).status_code == 403
    for bad in ("short", "ana@example.com".upper(), "x" * 257):
        resp = client.post(url, json={"current_password": PASSWORD, "new_password": bad}, headers=_bearer(a))
        assert resp.status_code == 422 and bad not in resp.text
    new = "a brand new passphrase"
    assert client.post(url, json={"current_password": PASSWORD, "new_password": new}, headers=_bearer(a)).status_code == 204
    assert client.get("/api/v1/auth/me", headers=_bearer(a)).status_code == 200
    assert client.get("/api/v1/auth/me", headers=_bearer(b)).status_code == 401
    assert _login(client).status_code == 401
    assert _login(client, password=new).status_code == 200


def test_list_and_revoke_own_sessions(env):
    _app, client = env
    _create_user(client)
    _create_user(client, email="bob@example.com")
    a = _login(client).json()["token"]
    b = _login(client, **{"User-Agent": "phone"}).json()["token"]
    bob = _login(client, email="bob@example.com").json()["token"]
    items = client.get("/api/v1/auth/sessions", headers=_bearer(a)).json()["items"]
    assert len(items) == 2 and sum(i["current"] for i in items) == 1
    other = next(i for i in items if not i["current"])
    assert other["user_agent"] == "phone" and b not in str(items)
    bob_sid = hashlib.sha256(bob.encode()).hexdigest()
    assert client.delete(f"/api/v1/auth/sessions/{bob_sid}", headers=_bearer(a)).status_code == 404
    assert client.delete(f"/api/v1/auth/sessions/{other['id']}", headers=_bearer(a)).status_code == 204
    assert client.get("/api/v1/auth/me", headers=_bearer(b)).status_code == 401
    assert client.get("/api/v1/auth/me", headers=_bearer(bob)).status_code == 200
    assert len(client.get("/api/v1/auth/sessions", headers=_bearer(a)).json()["items"]) == 1


def test_password_rules():
    for bad in ("", "short", "x" * 257):
        with pytest.raises(users.UserError):
            users.validate_password(bad)
    with pytest.raises(users.UserError):
        users.validate_password("Someone@Example.com", "someone@example.com")
    users.validate_password("x" * 12, "someone@example.com")
    users.validate_password("x" * 256)
    for bad in ("no-at", "a@b", "a b@example.com", "@example.com", "a@@example.com"):
        with pytest.raises(users.UserError):
            users.validate_email(bad)
    assert users.validate_email(" A@Example.COM ") == "a@example.com"
    assert users.mask_email("Ana.Silva@Example.com") == "a***@example.com"
    assert users.password_hasher.type.name == "ID"


# --- admin API and CLI --------------------------------------------------------------------------------------


def test_admin_users_and_project_owner(env):
    app, client = env
    user = _create_user(client)
    assert set(user) == {"id", "email", "name", "created_at", "last_login_at"}
    dup = client.post("/api/v1/admin/users", json={"email": "ANA@example.com", "password": PASSWORD}, headers=ADMIN)
    assert dup.status_code == 409
    weak = client.post("/api/v1/admin/users", json={"email": "c@example.com", "password": "tiny pw"}, headers=ADMIN)
    assert weak.status_code == 422 and "tiny pw" not in weak.text
    same = client.post("/api/v1/admin/users", json={"email": "longname@example.com", "password": "longname@example.com"}, headers=ADMIN)
    assert same.status_code == 422
    assert client.post("/api/v1/admin/users", json={"email": "d@example.com", "password": PASSWORD}).status_code == 401
    missing = client.post("/api/v1/admin/projects", json={"name": "p", "owner_email": "ghost@example.com"}, headers=ADMIN)
    assert missing.status_code == 404
    pid, _key_unused = _project(client, "p", owner_email="ana@example.com")
    with _factory(app)() as s:
        assert s.scalar(select(Membership.role).where(Membership.project_id == pid)) == "owner"
        assert sorted(s.scalar(select(ApiKey.scopes).where(ApiKey.project_id == pid))) == ["ingest", "read", "write"]


def test_cli_create_user_project_and_member(tmp_path, monkeypatch, capsys):
    import io

    from matrix_server.cli import admin as admin_cli

    db_url = f"sqlite:///{tmp_path}/cli.db"
    monkeypatch.setenv("MATRIX_DATABASE_URL", db_url)
    monkeypatch.setattr("sys.stdin", io.StringIO(PASSWORD + "\n"))
    admin_cli(["create-user", "ana@example.com", "--name", "Ana"])
    out = capsys.readouterr()
    assert "user_id:" in out.out and PASSWORD not in out.out + out.err
    monkeypatch.setattr("sys.stdin", io.StringIO("short\n"))
    with pytest.raises(SystemExit):
        admin_cli(["create-user", "bob@example.com"])
    admin_cli(["create-project", "demo", "--owner-email", "ana@example.com"])
    pid = re.search(r"project_id: (\w+)", capsys.readouterr().out).group(1)
    monkeypatch.setattr("sys.stdin", io.StringIO(PASSWORD + "\n"))
    admin_cli(["create-user", "bob@example.com"])
    capsys.readouterr()
    admin_cli(["add-member", pid, "bob@example.com", "--role", "viewer"])
    assert "viewer" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        admin_cli(["add-member", pid, "bob@example.com"])
    engine = make_engine(db_url)
    with engine.connect() as c:
        roles = dict(c.execute(text("SELECT u.email, m.role FROM memberships m JOIN users u ON u.id = m.user_id")).all())
    engine.dispose()
    assert roles == {"ana@example.com": "owner", "bob@example.com": "viewer"}


# --- projects ---------------------------------------------------------------------------------------------------


def test_user_projects_create_and_delete(env, tmp_path):
    app, client = env
    factory = _factory(app)
    user = make_user(factory)
    token = session_token(factory, user)
    resp = client.post("/api/v1/projects", json={"name": "mine"}, headers=_bearer(token))
    assert resp.status_code == 201 and resp.json()["role"] == "owner"
    pid = resp.json()["project"]["id"]
    assert client.post("/api/v1/projects", json={"name": "mine"}, headers=_bearer(token)).status_code == 409
    assert [m["project"]["id"] for m in client.get("/api/v1/projects", headers=_bearer(token)).json()["items"]] == [pid]
    h = _bearer(token, pid)
    assert client.post("/api/v1/datasets", json={"name": "d"}, headers=h).status_code == 201
    assert client.post("/v1/traces", content=full_request().SerializeToString(), headers={**PB, **h}).status_code == 200
    admin = member_headers(factory, pid, "admin")
    assert client.delete(f"/api/v1/projects/{pid}", headers=admin).status_code == 403
    assert client.delete(f"/api/v1/projects/{pid}", headers=h).status_code == 204
    with factory() as s:
        assert s.scalars(select(Dataset)).all() == []
        assert s.scalars(select(Membership).where(Membership.project_id == pid)).all() == []
        job = s.scalars(select(Job).where(Job.kind == PURGE_SPANS_JOB)).one()
        assert s.scalars(select(AuditLog).where(AuditLog.action == "project.delete")).one().project_id == pid
    assert client.get("/api/v1/traces", headers=h).status_code == 404
    store = app.state.span_store
    assert store.list_traces(pid)[0]
    from matrix_server.artifacts.local import LocalArtifactStore
    from matrix_server.runs.store import MemoryMetricStore
    from matrix_server.workers import artifact_handlers, run_handlers

    online_handlers.set_span_store(store)
    artifact_handlers.set_artifact_store(LocalArtifactStore(tmp_path / "blobs"))
    run_handlers.set_metric_store(MemoryMetricStore())
    try:
        with factory() as s:
            handlers.purge_project_spans(s, job)
    finally:
        online_handlers.set_span_store(None)
        artifact_handlers.set_artifact_store(None)
        run_handlers.set_metric_store(None)
    assert store.list_traces(pid)[0] == []


def test_project_creation_can_be_disabled(db_url):
    app, client = _make(db_url, allow_project_creation=False)
    try:
        token = session_token(_factory(app), make_user(_factory(app)))
        assert client.post("/api/v1/projects", json={"name": "x"}, headers=_bearer(token)).status_code == 403
    finally:
        app.state.db_engine.dispose()


def _create(client, token, name):
    return client.post("/api/v1/projects", json={"name": name}, headers=_bearer(token))


def test_project_limit_per_user_counts_only_projects_users_created(db_url):
    """K2 (Z1-M4 of cycle 4): a user owns at most `max_projects_per_user` self-created projects."""
    app, client = _make(db_url, max_projects_per_user=2)
    try:
        factory = _factory(app)
        ana = make_user(factory, "ana@example.com")
        token = session_token(factory, ana)
        # Projects the admin creates for her (admin API here; the CLI writes the same audit row) never count.
        _project(client, "from-admin", owner_email="ana@example.com")
        assert _create(client, token, "a1").status_code == 201
        second = _create(client, token, "a2")
        assert second.status_code == 201
        refused = _create(client, token, "a3")
        assert refused.status_code == 403
        detail = refused.json()["detail"]
        assert detail["code"] == "project_limit_reached" and detail["limit"] == 2
        assert "2 projects" in detail["message"]
        with factory() as s:
            assert s.scalar(select(Project.id).where(Project.name == "a3")) is None
        # The admin can still create projects for her past the limit.
        _project(client, "from-admin-2", owner_email="ana@example.com")
        # Deleting one of hers frees a slot.
        pid = second.json()["project"]["id"]
        assert client.delete(f"/api/v1/projects/{pid}", headers=_bearer(token, pid)).status_code == 204
        assert _create(client, token, "a3").status_code == 201
    finally:
        app.state.db_engine.dispose()


def test_project_limit_follows_ownership_not_authorship(db_url):
    """A handed-over project takes a slot of its new owner and frees the one of the user who left it."""
    app, client = _make(db_url, max_projects_per_user=1)
    try:
        factory = _factory(app)
        ana, bia = make_user(factory, "ana@example.com"), make_user(factory, "bia@example.com")
        ta, tb = session_token(factory, ana), session_token(factory, bia)
        pid = _create(client, ta, "shared").json()["project"]["id"]
        assert _create(client, ta, "more").status_code == 403
        base = f"/api/v1/projects/{pid}/members"
        assert client.post(base, json={"email": "bia@example.com", "role": "owner"}, headers=_bearer(ta, pid)).status_code == 202
        assert client.delete(f"{base}/{ana}", headers=_bearer(tb, pid)).status_code == 204
        assert _create(client, ta, "more").status_code == 201
        assert _create(client, tb, "hers").json()["detail"]["code"] == "project_limit_reached"
    finally:
        app.state.db_engine.dispose()


def test_project_limit_is_not_freed_by_demoting_yourself(db_url):
    """Z1 do ciclo 6 (K2-M1): adding any user as owner and stepping down to admin kept the creator
    running the project from a freed slot, so the limit never held."""
    app, client = _make(db_url, max_projects_per_user=1)
    try:
        factory = _factory(app)
        ana, _bia = make_user(factory, "ana@example.com"), make_user(factory, "bia@example.com")
        ta = session_token(factory, ana)
        pid = _create(client, ta, "first").json()["project"]["id"]
        base = f"/api/v1/projects/{pid}/members"
        assert client.post(base, json={"email": "bia@example.com", "role": "owner"}, headers=_bearer(ta, pid)).status_code == 202
        assert client.patch(f"{base}/{ana}", json={"role": "admin"}, headers=_bearer(ta, pid)).status_code == 200
        refused = _create(client, ta, "second")
        assert refused.status_code == 403
        assert refused.json()["detail"]["code"] == "project_limit_reached"
    finally:
        app.state.db_engine.dispose()


def test_project_limit_holds_under_concurrent_requests(db_url):
    """Count and insert happen under a lock per user: parallel requests cannot share the last slot."""
    from concurrent.futures import ThreadPoolExecutor

    app, client = _make(db_url, max_projects_per_user=3)
    try:
        factory = _factory(app)
        ana = make_user(factory, "ana@example.com")
        token = session_token(factory, ana)
        with ThreadPoolExecutor(max_workers=6) as pool:
            codes = list(pool.map(lambda i: _create(client, token, f"p{i}").status_code, range(6)))
        assert sorted(codes) == [201, 201, 201, 403, 403, 403], codes
        with factory() as s:
            owned = s.scalars(select(Membership).where(Membership.user_id == ana)).all()
        assert len(owned) == 3
    finally:
        app.state.db_engine.dispose()


def test_project_limit_default_is_five():
    assert Settings.model_fields["max_projects_per_user"].default == 5
    assert Settings.model_fields["allow_project_creation"].default is True


# --- members ------------------------------------------------------------------------------------------------------


def test_member_rules_and_last_owner(env):
    app, client = env
    factory = _factory(app)
    owner_id = make_user(factory, "owner@example.com")
    pid, _ = _project(client, owner_email="owner@example.com")
    owner = session_headers(factory, owner_id, pid)
    admin_id = make_user(factory, "admin@example.com")
    add_membership(factory, admin_id, pid, "admin")
    admin = session_headers(factory, admin_id, pid)
    make_user(factory, "carol@example.com")
    base = f"/api/v1/projects/{pid}/members"

    # Unknown and known e-mails get the same answer (no account enumeration).
    ghost = client.post(base, json={"email": "ghost@example.com", "role": "viewer"}, headers=admin)
    assert client.post(base, json={"email": "carol@example.com", "role": "admin"}, headers=admin).status_code == 403
    added = client.post(base, json={"email": "Carol@example.com", "role": "viewer"}, headers=admin)
    assert ghost.status_code == added.status_code == 202
    assert ghost.json() == added.json() == {"status": "pending_or_added"}
    members = {m["user"]["email"]: m for m in client.get(base, headers=admin).json()["items"]}
    assert "ghost@example.com" not in members and members["carol@example.com"]["role"] == "viewer"
    carol = members["carol@example.com"]["user"]["id"]
    assert client.post(base, json={"email": "carol@example.com", "role": "member"}, headers=admin).status_code == 409
    assert client.patch(f"{base}/{carol}", json={"role": "member"}, headers=admin).json()["role"] == "member"
    assert client.patch(f"{base}/{carol}", json={"role": "admin"}, headers=admin).status_code == 403
    assert client.patch(f"{base}/{carol}", json={"role": "boss"}, headers=admin).status_code == 422
    # admin never touches an owner
    assert client.patch(f"{base}/{owner_id}", json={"role": "viewer"}, headers=admin).status_code == 403
    assert client.delete(f"{base}/{owner_id}", headers=admin).status_code == 403
    # last owner can be neither demoted nor removed, even by themself
    assert client.patch(f"{base}/{owner_id}", json={"role": "admin"}, headers=owner).status_code == 409
    assert client.delete(f"{base}/{owner_id}", headers=owner).status_code == 409
    assert client.patch(f"{base}/{carol}", json={"role": "owner"}, headers=owner).status_code == 200
    assert client.patch(f"{base}/{owner_id}", json={"role": "admin"}, headers=owner).status_code == 200
    items = {m["user"]["email"]: m["role"] for m in client.get(base, headers=admin).json()["items"]}
    assert items == {"owner@example.com": "admin", "admin@example.com": "admin", "carol@example.com": "owner"}
    assert client.delete(f"{base}/nope", headers=admin).status_code == 404


def test_member_removal_revokes_only_the_removed_admins_keys(env):
    app, client = env
    factory = _factory(app)
    pa, _ = _project(client, "a")
    pb, _ = _project(client, "b")
    dave = make_user(factory, "dave@example.com")
    add_membership(factory, dave, pa, "admin")
    add_membership(factory, dave, pb, "member")
    token = session_token(factory, dave)
    created = client.post(f"/api/v1/projects/{pa}/keys", json={"name": "ci", "scopes": ["read"]}, headers=_bearer(token, pa))
    assert created.status_code == 201
    dave_key = {"Authorization": f"Bearer {created.json()['api_key']}"}
    with factory() as s:
        assert s.get(ApiKey, created.json()["id"]).created_by == dave
    remover_id = make_user(factory)
    add_membership(factory, remover_id, pa, "owner")
    remover = session_headers(factory, remover_id, pa)
    other = client.post(f"/api/v1/projects/{pa}/keys", json={"name": "keep", "scopes": ["read"]}, headers=remover)
    other_key = {"Authorization": f"Bearer {other.json()['api_key']}"}
    assert client.delete(f"/api/v1/projects/{pa}/members/{dave}", headers=remover).status_code == 204
    assert client.get("/api/v1/traces", headers=_bearer(token, pa)).status_code == 404
    assert client.get("/api/v1/traces", headers=_bearer(token, pb)).status_code == 200  # session survives
    # Behaviour change (review 5): the keys a removed admin created are revoked with the membership.
    assert client.get("/api/v1/traces", headers=dave_key).status_code == 401
    assert client.get("/api/v1/traces", headers=other_key).status_code == 200  # other admins' keys stay
    with factory() as s:
        revoke = s.scalars(select(AuditLog).where(AuditLog.action == "key.revoke")).one()
    assert revoke.target == created.json()["id"] and revoke.actor_id == remover_id
    assert revoke.detail["reason"] == "member.remove"


@pytest.mark.parametrize("then_remove", [False, True])
def test_demoting_an_admin_revokes_their_keys(env, then_remove):
    """MEDIUM (review 7): demote-then-remove used to keep the keys the admin created."""
    app, client = env
    factory = _factory(app)
    pa, _ = _project(client, "a")
    dave = make_user(factory, "dave@example.com")
    add_membership(factory, dave, pa, "admin")
    token = session_token(factory, dave)
    created = client.post(
        f"/api/v1/projects/{pa}/keys", json={"name": "ci", "scopes": ["read", "write"]}, headers=_bearer(token, pa)
    )
    assert created.status_code == 201
    dave_key = {"Authorization": f"Bearer {created.json()['api_key']}"}
    owner = make_user(factory)
    add_membership(factory, owner, pa, "owner")
    oh = session_headers(factory, owner, pa)
    assert client.patch(f"/api/v1/projects/{pa}/members/{dave}", json={"role": "admin"}, headers=oh).status_code == 200
    assert client.get("/api/v1/traces", headers=dave_key).status_code == 200  # still admin: key kept
    assert client.patch(f"/api/v1/projects/{pa}/members/{dave}", json={"role": "viewer"}, headers=oh).status_code == 200
    if then_remove:
        assert client.delete(f"/api/v1/projects/{pa}/members/{dave}", headers=oh).status_code == 204
    assert client.get("/api/v1/traces", headers=dave_key).status_code == 401
    with factory() as s:
        revokes = s.scalars(select(AuditLog).where(AuditLog.action == "key.revoke")).all()
    assert [(r.target, r.detail["reason"]) for r in revokes] == [(created.json()["id"], "member.demote")]


# --- keys --------------------------------------------------------------------------------------------------------------


def test_keys_crud_and_isolation(env):
    app, client = env
    factory = _factory(app)
    pa, key_a = _project(client, "a")
    pb, _ = _project(client, "b")
    admin_a = member_headers(factory, pa, "admin")
    admin_b = member_headers(factory, pb, "admin")
    base = f"/api/v1/projects/{pa}/keys"
    assert client.post(base, json={"name": "x", "scopes": []}, headers=admin_a).status_code == 422
    assert client.post(base, json={"name": "x", "scopes": ["admin"]}, headers=admin_a).status_code == 422
    created = client.post(base, json={"name": "ingestor", "scopes": ["ingest"]}, headers=admin_a)
    assert created.status_code == 201 and set(created.json()) == {"id", "prefix", "api_key"}
    plaintext = created.json()["api_key"]
    items = client.get(base, headers=admin_a).json()["items"]
    assert {i["name"] for i in items} == {"initial", "ingestor"}
    assert plaintext not in str(items) and key_a not in str(items)
    ingestor = next(i for i in items if i["name"] == "ingestor")
    assert ingestor["scopes"] == ["ingest"] and ingestor["revoked_at"] is None
    assert client.get(f"/api/v1/projects/{pb}/keys", headers=admin_b).json()["items"][0]["name"] == "initial"
    assert len(client.get(f"/api/v1/projects/{pb}/keys", headers=admin_b).json()["items"]) == 1
    assert client.delete(f"/api/v1/projects/{pb}/keys/{ingestor['id']}", headers=admin_b).status_code == 404
    members_b = client.get(f"/api/v1/projects/{pb}/members", headers=admin_b).json()["items"]
    assert len(members_b) == 1  # project A's members never show up
    body = full_request().SerializeToString()
    h = {**PB, "Authorization": f"Bearer {plaintext}"}
    assert client.post("/v1/traces", content=body, headers=h).status_code == 200
    assert client.delete(f"{base}/{ingestor['id']}", headers=admin_a).status_code == 204
    assert client.delete(f"{base}/{ingestor['id']}", headers=admin_a).status_code == 204  # idempotent
    assert client.post("/v1/traces", content=body, headers=h).status_code == 401


# --- audit ---------------------------------------------------------------------------------------------------------------


def test_audit_rows_written_without_secrets(env):
    app, client = env
    factory = _factory(app)
    _create_user(client)
    _create_user(client, email="eve@example.com")
    pid, initial_key = _project(client, owner_email="ana@example.com")
    _login(client, password="not the password")
    _login(client, email="ghost.user@example.com", password="not the password")
    token = _login(client, **{"User-Agent": "audit-test"}).json()["token"]
    h = _bearer(token, pid)
    base = f"/api/v1/projects/{pid}"
    key = client.post(f"{base}/keys", json={"name": "k", "scopes": ["read"]}, headers=h).json()
    client.delete(f"{base}/keys/{key['id']}", headers=h)
    assert client.post(f"{base}/members", json={"email": "eve@example.com", "role": "viewer"}, headers=h).status_code == 202
    eve = next(m["user"]["id"] for m in client.get(f"{base}/members", headers=h).json()["items"]
               if m["user"]["email"] == "eve@example.com")
    client.patch(f"{base}/members/{eve}", json={"role": "member"}, headers=h)
    client.delete(f"{base}/members/{eve}", headers=h)
    client.post("/api/v1/auth/logout", headers=_bearer(token))

    with factory() as s:
        actions = [r.action for r in s.scalars(select(AuditLog))]
        dump = " ".join(str(v) for row in s.execute(text("SELECT * FROM audit_log")) for v in row)
        login = s.scalars(select(AuditLog).where(AuditLog.action == "auth.login")).one()
    for action in ("auth.login", "auth.login_failed", "auth.logout", "key.create", "key.revoke",
                   "member.add", "member.update", "member.remove", "project.create", "user.create"):
        assert action in actions, action
    assert actions.count("auth.login_failed") == 2
    assert login.detail["user_agent"] == "audit-test" and login.detail["ip"] == "testclient"
    for secret in (PASSWORD, "not the password", token, token[4:], key["api_key"], initial_key, "ghost.user@example.com"):
        assert secret not in dump, secret
    assert "g***@example.com" in dump

    # Admin read API: newest first, filter, cursor; scoped to the project.
    admin = member_headers(factory, pid, "admin")
    page = client.get(f"{base}/audit-log", params={"limit": 3}, headers=admin).json()
    assert len(page["items"]) == 3 and page["next_cursor"]
    assert page["items"][0]["action"] == "member.remove"
    assert set(page["items"][0]["actor"]) == {"kind", "id"}
    seen = [i["id"] for i in page["items"]]
    while page["next_cursor"]:
        page = client.get(f"{base}/audit-log", params={"limit": 3, "cursor": page["next_cursor"]}, headers=admin).json()
        seen += [i["id"] for i in page["items"]]
    assert len(seen) == len(set(seen)) == 6
    only = client.get(f"{base}/audit-log", params={"action": "key.create"}, headers=admin).json()["items"]
    assert [i["action"] for i in only] == ["key.create"]
    assert client.get(f"{base}/audit-log", params={"cursor": "!!"}, headers=admin).status_code == 400
    other, _ = _project(client, "two")
    other_admin = member_headers(factory, other, "admin")
    assert {i["action"] for i in client.get(f"/api/v1/projects/{other}/audit-log", headers=other_admin).json()["items"]} == {"project.create"}


@pytest.mark.parametrize("kind", ["memory", "clickhouse"])
def test_span_store_delete_project(kind):
    import time
    import uuid

    from matrix_server.ingest.openinference import normalize
    from matrix_server.ingest.otlp import decode_request
    from matrix_server.storage.spans import ClickHouseSpanStore, MemorySpanStore

    if kind == "memory":
        store = MemorySpanStore()
    else:
        url = os.environ.get("MATRIX_TEST_CLICKHOUSE_URL")
        if not url:
            pytest.skip("MATRIX_TEST_CLICKHOUSE_URL not set")
        store = ClickHouseSpanStore(url, f"matrix_test_{uuid.uuid4().hex[:12]}", async_insert=False)
        store.ensure_schema()
    try:
        raw = decode_request(full_request().SerializeToString(), "application/x-protobuf")
        for pid in ("gone", "kept"):
            store.insert([normalize(r, pid, 100_000) for r in raw])
        store.delete_project("gone")
        deadline = time.time() + 10
        while store.list_traces("gone")[0] and time.time() < deadline:  # ClickHouse mutation is async
            time.sleep(0.2)
        assert store.list_traces("gone")[0] == []
        assert store.list_traces("kept")[0]
    finally:
        if kind == "clickhouse":
            store.drop_database()


def test_audit_actor_of_api_key_is_its_prefix(env, tmp_path):
    """LOW (review 5): `artifact.delete` (and other audits) by an API key recorded no actor id."""
    app, client = env
    app.state.settings = app.state.settings.model_copy(update={"artifact_local_dir": str(tmp_path / "blobs")})
    app.state.artifact_store = None
    pid, key = _project(client)
    h = {"Authorization": f"Bearer {key}"}
    art = client.post("/api/v1/artifacts", content=b"data", headers={**h, "X-Filename": "a.txt"})
    assert art.status_code == 201, art.text
    assert client.delete(f"/api/v1/artifacts/{art.json()['id']}", headers=h).status_code == 204
    with _factory(app)() as s:
        prefix = s.scalars(select(ApiKey.prefix).where(ApiKey.project_id == pid)).one()
        row = s.scalars(select(AuditLog).where(AuditLog.action == "artifact.delete")).one()
    assert row.actor_kind == "api_key" and row.actor_id == prefix
    assert key.startswith(f"mx_{prefix}") or prefix in key
