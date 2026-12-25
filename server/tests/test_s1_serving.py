"""S1 (ciclo 9, AND-108): a registry version bound to a model on the local Ollama.

Binding checks the tag on a throwaway Ollama (only `GET /api/tags` and `POST /api/show`; never `create`), stores
provider, tag and digest, and shows them in the API; `name@alias` resolves to the served tag; a missing tag, a cloud
model and a digest mismatch are refused with a clear error; roles and project isolation; `matrix-admin
serve-version` forwards to the SDK's operator command.
"""

from __future__ import annotations

import json
import sys
import threading
import types
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from fake_ollama import clear_local_env
from fastapi.testclient import TestClient
from rbac_helpers import api_key_headers, project_with_roles
from sqlalchemy import select

from matrix_server import cli, egress
from matrix_server.app import create_app
from matrix_server.config import Settings
from matrix_server.egress import local_models
from matrix_server.mlops.serving import ServingError, normalize_tag, parse_ref
from matrix_server.storage.models import AuditLog

DIGEST = "a" * 64
OTHER_DIGEST = "b" * 64


class TagServer:
    """Answers `/api/tags` (unless `tags_status`) and `/api/show`; records every request."""

    def __init__(self) -> None:
        self.models: list[dict[str, Any]] = [
            {"name": "matrix-demo:v1", "digest": DIGEST},
            {"name": "qwen2.5:0.5b", "digest": OTHER_DIGEST},
            {"name": "plain", "digest": "c" * 64},
        ]
        self.tags_status = 200
        self.requests: list[tuple[str, str]] = []
        self.url = ""


def _forget_pooled(url: str) -> None:
    """Drop a pooled client left for this host and port by an earlier test whose server had it (the OS
    reuses ephemeral ports), so `created` counts only this test's client."""
    port = int(url.rsplit(":", 1)[1])
    pool = local_models._LOCAL_POOL
    with pool._lock:
        stale = [key for key in pool._clients if key[3] == port]
        clients = [pool._clients.pop(key) for key in stale]
    for client in clients:
        client.close()


@contextmanager
def serve_tags(monkeypatch) -> Iterator[TagServer]:
    clear_local_env(monkeypatch)
    state = TagServer()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _reply(self, code: int, payload: Any) -> None:
            body = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            state.requests.append(("GET", self.path))
            if self.path == "/api/tags" and state.tags_status == 200:
                self._reply(200, {"models": state.models})
            else:
                self._reply(state.tags_status if self.path == "/api/tags" else 404, {"error": "nope"})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
            state.requests.append(("POST", self.path))
            if self.path == "/api/show":
                names = {normalize_tag(m["name"]) for m in state.models}
                if normalize_tag(str(body.get("model", ""))) in names:
                    self._reply(200, {"details": {"family": "qwen2"}})
                else:
                    self._reply(404, {"error": "model not found"})
            else:
                self._reply(404, {"error": "nope"})

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    state.url = f"http://127.0.0.1:{srv.server_address[1]}"
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", state.url)
    monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", state.url)
    try:
        yield state
    finally:
        srv.shutdown()
        srv.server_close()
        _forget_pooled(state.url)
        egress.set_resolver_for_tests(None)
        egress.set_dialer_for_tests(None)


@pytest.fixture
def env(tmp_path, monkeypatch):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path}/s1.db",
        span_store="memory",
        artifact_backend="local",
        artifact_local_dir=str(tmp_path / "artifacts"),
    )
    app = create_app(settings)
    client = TestClient(app)
    factory = app.state.session_factory
    pid_a, roles_a = project_with_roles(factory, "S1 A")
    _pid_b, roles_b = project_with_roles(factory, "S1 B")
    with serve_tags(monkeypatch) as ollama:
        try:
            yield {
                "client": client,
                "factory": factory,
                "ollama": ollama,
                "pid_a": pid_a,
                "a": roles_a,
                "b": roles_b,
            }
        finally:
            app.state.db_engine.dispose()


def _model(env, name: str = "demo", *, versions: int = 2) -> str:
    client, member = env["client"], env["a"]["member"]
    resp = client.post("/api/v1/mlops/models", headers=member, json={"name": name, "model_type": "lora"})
    assert resp.status_code == 201, resp.text
    mid = resp.json()["id"]
    for _ in range(versions):
        assert client.post(f"/api/v1/mlops/models/{mid}/versions", headers=member, json={}).status_code == 201
    return mid


def _serve(env, mid: str, version: int, headers: dict[str, str], **body: Any):
    return env["client"].put(f"/api/v1/models/{mid}/versions/{version}/serving", headers=headers, json=body)


def test_bind_shows_in_api_and_never_calls_create(env):
    client, member = env["client"], env["a"]["member"]
    mid = _model(env)

    resp = _serve(env, mid, 1, member, model="matrix-demo:v1")
    assert resp.status_code == 200, resp.text
    serving = resp.json()["serving"]
    assert serving["provider"] == "ollama"
    assert serving["model"] == "matrix-demo:v1"
    assert serving["digest"] == DIGEST
    assert serving["bound_at"].endswith("Z") or "+00:00" in serving["bound_at"]

    one = client.get(f"/api/v1/mlops/models/{mid}/versions/1", headers=env["a"]["viewer"]).json()
    assert one["serving"]["model"] == "matrix-demo:v1"
    detail = client.get(f"/api/v1/mlops/models/{mid}", headers=env["a"]["viewer"]).json()
    by_version = {v["version"]: v["serving"] for v in detail["versions"]}
    assert by_version[1]["model"] == "matrix-demo:v1"
    assert by_version[2] is None

    with env["factory"]() as s:
        rows = list(s.scalars(select(AuditLog).where(AuditLog.action == "model.serving_set")))
    assert len(rows) == 1 and rows[0].detail["model"] == "matrix-demo:v1"

    # Only inference routes reach the model server: no create, pull, copy or blobs.
    assert {path for _, path in env["ollama"].requests} <= {"/api/tags", "/api/show"}


def test_untagged_name_matches_latest(env):
    mid = _model(env)
    resp = _serve(env, mid, 1, env["a"]["member"], model="plain")
    assert resp.status_code == 200, resp.text
    assert resp.json()["serving"]["digest"] == "c" * 64


def test_missing_tag_cloud_model_and_bad_names_are_refused(env):
    member = env["a"]["member"]
    mid = _model(env)

    missing = _serve(env, mid, 1, member, model="does-not-exist:v9")
    assert missing.status_code == 422
    assert "does not exist on the local Ollama" in missing.json()["detail"]
    assert "ollama create" in missing.json()["detail"]

    cloud = _serve(env, mid, 1, member, model="gpt-oss:120b-cloud")
    assert cloud.status_code == 422
    assert "cloud" in cloud.json()["detail"]

    assert _serve(env, mid, 1, member, model="bad name").status_code == 422
    assert _serve(env, mid, 1, member, model="x", provider="openai").status_code == 422
    assert _serve(env, mid, 9, member, model="matrix-demo:v1").status_code == 404
    # Nothing was bound by the refusals.
    detail = env["client"].get(f"/api/v1/mlops/models/{mid}/versions/1", headers=member).json()
    assert detail["serving"] is None


def test_digest_must_match_what_ollama_reports(env):
    member = env["a"]["member"]
    mid = _model(env)

    wrong = _serve(env, mid, 1, member, model="matrix-demo:v1", digest=OTHER_DIGEST)
    assert wrong.status_code == 409
    assert "digest mismatch" in wrong.json()["detail"]

    short = _serve(env, mid, 1, member, model="matrix-demo:v1", digest="sha256:" + DIGEST[:12])
    assert short.status_code == 200, short.text
    assert short.json()["serving"]["digest"] == DIGEST


def test_show_fallback_when_the_server_does_not_list_tags(env):
    member = env["a"]["member"]
    env["ollama"].tags_status = 404
    mid = _model(env)

    ok = _serve(env, mid, 1, member, model="matrix-demo:v1", digest=DIGEST)
    assert ok.status_code == 200, ok.text
    assert ok.json()["serving"]["digest"] == DIGEST  # the operator's digest, Ollama gave none to compare

    missing = _serve(env, mid, 2, member, model="nope:v1")
    assert missing.status_code == 422
    assert ("POST", "/api/show") in env["ollama"].requests


def test_no_local_model_server_is_a_clear_503(env, monkeypatch):
    monkeypatch.delenv("MATRIX_LOCAL_MODEL_ENDPOINTS")
    mid = _model(env)
    resp = _serve(env, mid, 1, env["a"]["member"], model="matrix-demo:v1")
    assert resp.status_code == 503
    assert "no local model server configured" in resp.json()["detail"]


def test_unbind(env):
    member = env["a"]["member"]
    client = env["client"]
    mid = _model(env)
    assert client.delete(f"/api/v1/models/{mid}/versions/1/serving", headers=member).status_code == 404
    assert _serve(env, mid, 1, member, model="matrix-demo:v1").status_code == 200
    resp = client.delete(f"/api/v1/models/{mid}/versions/1/serving", headers=member)
    assert resp.status_code == 200
    assert resp.json()["serving"] is None
    resolve = client.get("/api/v1/serving/resolve", params={"ref": "demo@1"}, headers=member)
    assert resolve.status_code == 409


def test_resolve_alias_and_version(env):
    client, member, admin = env["client"], env["a"]["member"], env["a"]["admin"]
    mid = _model(env, "my model")
    assert _serve(env, mid, 2, member, model="matrix-demo:v1").status_code == 200
    assert client.put(f"/api/v1/models/{mid}/aliases/champion", headers=admin, json={"version": 2}).status_code == 200
    assert client.put(f"/api/v1/models/{mid}/aliases/canary", headers=member, json={"version": 1}).status_code == 200

    out = client.get("/api/v1/serving/resolve", params={"ref": "my model@champion"}, headers=env["a"]["viewer"])
    assert out.status_code == 200, out.text
    assert out.json() == {
        "model_id": mid,
        "model_name": "my model",
        "version": 2,
        "alias": "champion",
        "provider": "ollama",
        "model": "matrix-demo:v1",
        "digest": DIGEST,
    }
    by_version = client.get("/api/v1/mlops/serving/resolve", params={"ref": "my model@2"}, headers=member)
    assert by_version.json()["model"] == "matrix-demo:v1" and by_version.json()["alias"] is None

    # The alias points at an unserved version: an error, never a fallback to the served one.
    unserved = client.get("/api/v1/serving/resolve", params={"ref": "my model@canary"}, headers=member)
    assert unserved.status_code == 409
    assert "not served" in unserved.json()["detail"]
    assert client.get("/api/v1/serving/resolve", params={"ref": "my model@nope"}, headers=member).status_code == 404
    assert client.get("/api/v1/serving/resolve", params={"ref": "other@champion"}, headers=member).status_code == 404
    assert client.get("/api/v1/serving/resolve", params={"ref": "my model@9"}, headers=member).status_code == 404
    assert client.get("/api/v1/serving/resolve", params={"ref": "no-at-sign"}, headers=member).status_code == 422

    # Moving the alias moves the resolution.
    assert _serve(env, mid, 1, member, model="qwen2.5:0.5b").status_code == 200
    assert client.put(f"/api/v1/models/{mid}/aliases/champion", headers=admin, json={"version": 1}).status_code == 200
    moved = client.get("/api/v1/serving/resolve", params={"ref": "my model@champion"}, headers=member)
    assert moved.json()["version"] == 1 and moved.json()["model"] == "qwen2.5:0.5b"


def test_roles(env):
    client, roles = env["client"], env["a"]
    mid = _model(env)

    assert _serve(env, mid, 1, roles["viewer"], model="matrix-demo:v1").status_code == 403
    assert _serve(env, mid, 1, roles["member"], model="matrix-demo:v1").status_code == 200
    key = api_key_headers(env["factory"], env["pid_a"])
    assert _serve(env, mid, 2, key, model="matrix-demo:v1").status_code == 200
    assert client.get("/api/v1/serving/resolve", params={"ref": "demo@2"}, headers=key).status_code == 200

    # What `@champion` or a production version calls is an ADMIN decision.
    assert client.put(f"/api/v1/models/{mid}/aliases/champion", headers=roles["admin"], json={"version": 1}).status_code == 200
    assert _serve(env, mid, 1, roles["member"], model="qwen2.5:0.5b").status_code == 403
    assert _serve(env, mid, 1, key, model="qwen2.5:0.5b").status_code == 403
    assert client.delete(f"/api/v1/models/{mid}/versions/1/serving", headers=roles["member"]).status_code == 403
    assert _serve(env, mid, 1, roles["admin"], model="qwen2.5:0.5b").status_code == 200

    assert client.post(
        f"/api/v1/models/{mid}/versions/2/stage", headers=roles["admin"], json={"stage": "production"}
    ).status_code == 200
    assert _serve(env, mid, 2, roles["member"], model="qwen2.5:0.5b").status_code == 403
    assert _serve(env, mid, 2, roles["admin"], model="qwen2.5:0.5b").status_code == 200


def test_project_isolation(env):
    client = env["client"]
    mid = _model(env, "secret-model")
    assert _serve(env, mid, 1, env["a"]["member"], model="matrix-demo:v1").status_code == 200

    other = env["b"]["admin"]
    assert _serve(env, mid, 1, other, model="matrix-demo:v1").status_code == 404
    assert client.delete(f"/api/v1/models/{mid}/versions/1/serving", headers=other).status_code == 404
    resolve = client.get("/api/v1/serving/resolve", params={"ref": "secret-model@1"}, headers=other)
    assert resolve.status_code == 404
    assert client.get(f"/api/v1/mlops/models/{mid}/versions/1", headers=other).status_code == 404


def test_parse_ref_and_normalize_tag():
    assert parse_ref("my model@champion") == ("my model", "champion")
    assert parse_ref("a@b@3") == ("a@b", "3")
    for bad in ("x", "@alias", "x@", "x@bad alias", "x@" + "a" * 51):
        with pytest.raises(ServingError):
            parse_ref(bad)
    assert normalize_tag("Qwen2.5") == "qwen2.5:latest"
    assert normalize_tag("ns/model:v1") == "ns/model:v1"
    assert normalize_tag("host:5000/ns/model") == "host:5000/ns/model:latest"


def test_admin_serve_version_forwards_to_the_sdk(monkeypatch):
    calls: list[list[str]] = []
    fake = types.ModuleType("matrix_sdk.serving")
    fake.main = lambda argv: calls.append(list(argv)) or 0  # type: ignore[attr-defined]
    pkg = types.ModuleType("matrix_sdk")
    pkg.serving = fake  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "matrix_sdk", pkg)
    monkeypatch.setitem(sys.modules, "matrix_sdk.serving", fake)
    with pytest.raises(SystemExit) as exc:
        cli.admin(["serve-version", "m1", "2", "--base", "qwen2.5:0.5b"])
    assert exc.value.code == 0
    assert calls == [["m1", "2", "--base", "qwen2.5:0.5b"]]


def test_admin_serve_version_without_the_sdk(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "matrix_sdk", None)
    with pytest.raises(SystemExit) as exc:
        cli.admin(["serve-version", "m1", "2"])
    assert exc.value.code == 1
    assert "needs the matrix-sdk package" in capsys.readouterr().err


def test_a_tag_made_from_an_ollama_cloud_model_is_refused(env):
    """Z1 of ciclo 9: `ollama create mine:v1` FROM a cloud model has an innocent name, but its prompts go to
    `remote_host`."""
    client, member = env["client"], env["a"]["member"]
    mid = client.post("/api/v1/mlops/models", headers=member, json={"name": "cloudy"}).json()["id"]
    assert client.post(f"/api/v1/mlops/models/{mid}/versions", headers=member, json={}).status_code == 201
    env["ollama"].models.append(
        {"name": "mine:v1", "digest": "e" * 64, "remote_model": "gpt-oss:120b", "remote_host": "https://ollama.com:443"}
    )
    resp = client.put(f"/api/v1/models/{mid}/versions/1/serving", headers=member, json={"model": "mine:v1"})
    assert resp.status_code == 422 and "outside this machine" in resp.json()["detail"], resp.text
