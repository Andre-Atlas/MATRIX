"""G1 (ciclo 9, AND-114): the gateway calls `matrix/<model>@<alias>` on the tag the version is served under.

Two fake served models on a throwaway local model server: moving `@champion` changes the upstream model on the
next request (buffered, stream and embeddings), even with a long resolution cache, because the change empties it.
An alias without a served version is a clear error with no fallback; a reference never reaches a paid provider;
projects are isolated; a virtual key limited to the reference may call it.
"""

from __future__ import annotations

import json

import pytest
from fake_ollama import clear_local_env
from fastapi.testclient import TestClient
from gateway_fakes import FakeLocalModelServer
from rbac_helpers import project_with_roles
from sqlalchemy import select

from matrix_server.app import create_app
from matrix_server.config import Settings
from matrix_server.gateway.models import GatewayRequest
from matrix_server.gateway.served import ServedRefCache, invalidate_served_refs, served_ref_cache
from matrix_server.mlops.serving import ServedTarget

CHAT = "/api/v1/gateway/chat/completions"
EMBED = "/api/v1/gateway/embeddings"
MSG = [{"role": "user", "content": "who are you?"}]
TAG_A = "served-a:v1"
TAG_B = "served-b:v2"


@pytest.fixture
def env(tmp_path, monkeypatch):
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    clear_local_env(monkeypatch)
    served_ref_cache.clear()
    with FakeLocalModelServer() as srv:
        srv.tags += [{"name": TAG_A, "digest": "a" * 64}, {"name": TAG_B, "digest": "b" * 64}]
        monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", srv.url)
        monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", srv.url)
        # Long on purpose: the switch must come from the invalidation, not from the cache expiring.
        monkeypatch.setenv("MATRIX_GATEWAY_SERVED_REF_CACHE_SECONDS", "60")
        app = create_app(Settings(database_url=f"sqlite:///{tmp_path}/g1c9.db", span_store="memory"))
        factory = app.state.session_factory
        pid_a, roles_a = project_with_roles(factory, "G1 A")
        pid_b, roles_b = project_with_roles(factory, "G1 B")
        try:
            yield {
                "client": TestClient(app),
                "app": app,
                "srv": srv,
                "pid_a": pid_a,
                "pid_b": pid_b,
                "a": roles_a,
                "b": roles_b,
            }
        finally:
            app.state.db_engine.dispose()
            served_ref_cache.clear()


def _model(env, roles, name: str = "demo", *, versions: int = 2) -> str:
    client = env["client"]
    resp = client.post("/api/v1/mlops/models", headers=roles["member"], json={"name": name, "model_type": "lora"})
    assert resp.status_code == 201, resp.text
    mid = resp.json()["id"]
    for _ in range(versions):
        assert client.post(f"/api/v1/mlops/models/{mid}/versions", headers=roles["member"], json={}).status_code == 201
    return mid


def _serve(env, roles, mid: str, version: int, tag: str) -> None:
    resp = env["client"].put(
        f"/api/v1/models/{mid}/versions/{version}/serving", headers=roles["admin"], json={"model": tag}
    )
    assert resp.status_code == 200, resp.text


def _alias(env, roles, mid: str, alias: str, version: int) -> None:
    resp = env["client"].put(f"/api/v1/models/{mid}/aliases/{alias}", headers=roles["admin"], json={"version": version})
    assert resp.status_code == 200, resp.text


def _chat(env, headers, model: str, **extra):
    return env["client"].post(CHAT, headers=headers, json={"model": model, "messages": MSG, **extra})


def _upstream_models(srv: FakeLocalModelServer, path: str = "/v1/chat/completions") -> list[str]:
    return [body.get("model") for _m, p, body in srv.requests if p == path]


def _stream_events(resp) -> list[dict]:
    out = []
    for line in resp.text.splitlines():
        if line.startswith("data: ") and line != "data: [DONE]":
            out.append(json.loads(line[len("data: ") :]))
    return out


def _champion(env, roles=None) -> str:
    roles = roles or env["a"]
    mid = _model(env, roles)
    _serve(env, roles, mid, 1, TAG_A)
    _serve(env, roles, mid, 2, TAG_B)
    _alias(env, roles, mid, "champion", 1)
    return mid


def test_moving_champion_switches_the_called_model_on_the_next_request(env):
    member, srv = env["a"]["member"], env["srv"]
    mid = _champion(env)

    first = _chat(env, member, "matrix/demo@champion")
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["choices"][0]["message"]["content"] == f"hello from {TAG_A}"
    assert body["x_matrix"]["served"] == {
        "ref": "matrix/demo@champion",
        "model_id": mid,
        "model_name": "demo",
        "version": 1,
        "alias": "champion",
        "provider": "ollama",
        "model": TAG_A,
        "digest": "a" * 64,
    }
    assert first.headers["x-matrix-provider"] == "ollama"
    assert first.headers["x-matrix-served-version"] == "1"
    assert first.headers["x-matrix-served-model"] == TAG_A

    _alias(env, env["a"], mid, "champion", 2)
    second = _chat(env, member, "matrix/demo@champion")
    assert second.status_code == 200, second.text
    assert second.json()["choices"][0]["message"]["content"] == f"hello from {TAG_B}"
    assert second.json()["x_matrix"]["served"]["version"] == 2
    assert second.headers["x-matrix-cache"] == "MISS"  # the cached answer of v1 is not reused
    assert _upstream_models(srv) == [TAG_A, TAG_B]

    # The log records the tag that really answered.
    with env["app"].state.session_factory() as s:
        rows = list(s.scalars(select(GatewayRequest).where(GatewayRequest.project_id == env["pid_a"])))
    assert sorted(r.model for r in rows) == sorted([TAG_A, TAG_B])
    assert {r.provider for r in rows} == {"ollama"}

    # A pinned version and an explicit `provider: ollama` work too.
    pinned = _chat(env, member, "matrix/demo@1", provider="ollama", temperature=0.1)
    assert pinned.status_code == 200, pinned.text
    assert pinned.json()["x_matrix"]["served"]["alias"] is None
    assert _upstream_models(srv)[-1] == TAG_A


def test_stream_and_embeddings_follow_the_alias(env):
    member, srv = env["a"]["member"], env["srv"]
    mid = _champion(env)

    first = _chat(env, member, "matrix/demo@champion", stream=True)
    assert first.status_code == 200, first.text
    assert first.headers["x-matrix-served-model"] == TAG_A
    last = [e for e in _stream_events(first) if "x_matrix" in e][-1]
    assert last["x_matrix"]["served"]["version"] == 1

    emb = env["client"].post(EMBED, headers=member, json={"model": "matrix/demo@champion", "input": "hi"})
    assert emb.status_code == 200, emb.text
    assert emb.json()["x_matrix"]["served"]["model"] == TAG_A
    assert _upstream_models(srv, "/v1/embeddings") == [TAG_A]

    _alias(env, env["a"], mid, "champion", 2)
    second = _chat(env, member, "matrix/demo@champion", stream=True)
    assert second.status_code == 200, second.text
    assert second.headers["x-matrix-served-model"] == TAG_B
    assert _upstream_models(srv)[-2:] == [TAG_A, TAG_B]
    emb2 = env["client"].post(EMBED, headers=member, json={"model": "matrix/demo@champion", "input": "hi"})
    assert emb2.status_code == 200, emb2.text
    assert _upstream_models(srv, "/v1/embeddings") == [TAG_A, TAG_B]


def test_alias_without_a_served_version_is_an_error_with_no_fallback(env):
    member, srv = env["a"]["member"], env["srv"]
    mid = _model(env, env["a"])
    _serve(env, env["a"], mid, 2, TAG_B)
    _alias(env, env["a"], mid, "champion", 1)  # v1 has no serving binding; v2 does

    resp = _chat(env, member, "matrix/demo@champion")
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "model_version_not_served"
    assert "version 1 of 'demo' is not served" in resp.json()["detail"]["message"]

    stream = _chat(env, member, "matrix/demo@champion", stream=True)
    assert stream.status_code == 409

    missing_alias = _chat(env, member, "matrix/demo@staging")
    assert missing_alias.status_code == 404
    assert missing_alias.json()["detail"]["code"] == "model_ref_not_found"
    assert _chat(env, member, "matrix/nope@champion").status_code == 404
    assert _chat(env, member, "matrix/demo@9").status_code == 404
    bad = _chat(env, member, "matrix/demo")
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "invalid_model_ref"

    # Never another version, never another provider.
    assert _upstream_models(srv) == []
    with env["app"].state.session_factory() as s:
        assert list(s.scalars(select(GatewayRequest))) == []


def test_unbinding_the_champion_version_is_seen_on_the_next_request(env):
    member = env["a"]["member"]
    mid = _champion(env)
    assert _chat(env, member, "matrix/demo@champion").status_code == 200

    resp = env["client"].delete(f"/api/v1/models/{mid}/versions/1/serving", headers=env["a"]["admin"])
    assert resp.status_code == 200, resp.text
    after = _chat(env, member, "matrix/demo@champion")
    assert after.status_code == 409

    # Deleting the alias, too.
    _serve(env, env["a"], mid, 1, TAG_A)
    assert _chat(env, member, "matrix/demo@champion").status_code == 200
    assert env["client"].delete(f"/api/v1/models/{mid}/aliases/champion", headers=env["a"]["admin"]).status_code == 200
    assert _chat(env, member, "matrix/demo@champion").status_code == 404


def test_a_reference_never_goes_to_a_paid_provider(env):
    member = env["a"]["member"]
    _champion(env)
    for provider in ("openai", "anthropic", "mock"):
        resp = _chat(env, member, "matrix/demo@champion", provider=provider)
        assert resp.status_code == 400, (provider, resp.text)
        assert resp.json()["detail"]["code"] == "served_ref_local_only"
    emb = env["client"].post(EMBED, headers=member, json={"model": "matrix/demo@champion", "input": "x", "provider": "openai"})
    assert emb.status_code == 400
    assert _upstream_models(env["srv"]) == []


def test_projects_are_isolated(env):
    srv = env["srv"]
    _champion(env)  # project A: demo@champion -> v1 (TAG_A)
    mid_b = _model(env, env["b"], versions=1)
    _serve(env, env["b"], mid_b, 1, TAG_B)
    _alias(env, env["b"], mid_b, "champion", 1)
    _model(env, env["a"], "only-a", versions=1)

    a = _chat(env, env["a"]["member"], "matrix/demo@champion")
    b = _chat(env, env["b"]["member"], "matrix/demo@champion")
    assert a.status_code == 200 and b.status_code == 200
    assert a.json()["x_matrix"]["served"]["model"] == TAG_A
    assert b.json()["x_matrix"]["served"]["model"] == TAG_B
    assert _upstream_models(srv) == [TAG_A, TAG_B]

    # A project never resolves another project's model, alias or version.
    assert _chat(env, env["b"]["member"], "matrix/only-a@1").status_code == 404

    # Moving B's alias does not touch A's cached resolution, and the other way round.
    _alias(env, env["a"], _model(env, env["a"], "other", versions=1), "champion", 1)
    assert _chat(env, env["b"]["member"], "matrix/demo@champion").json()["x_matrix"]["served"]["model"] == TAG_B


def test_virtual_key_limited_to_the_reference(env):
    client = env["client"]
    _champion(env)
    created = client.post(
        "/api/v1/gateway/keys",
        headers=env["a"]["admin"],
        json={"name": "app", "allowed_models": ["matrix/demo@champion"]},
    )
    assert created.status_code == 201, created.text
    vk = {"Authorization": f"Bearer {created.json()['secret']}"}
    ok = _chat(env, vk, "matrix/demo@champion")
    assert ok.status_code == 200, ok.text
    assert ok.json()["x_matrix"]["served"]["model"] == TAG_A

    other = client.post(
        "/api/v1/gateway/keys", headers=env["a"]["admin"], json={"name": "base", "allowed_models": ["ollama/qwen2.5:0.5b"]}
    )
    assert other.status_code == 201, other.text
    denied = _chat(env, {"Authorization": f"Bearer {other.json()['secret']}"}, "matrix/demo@champion")
    assert denied.status_code == 403


def _target(model: str) -> ServedTarget:
    return ServedTarget(model_id="m", model_name="demo", version=1, alias="champion", provider="ollama", model=model, digest=None)


def test_cache_never_keeps_a_resolution_read_before_a_change():
    now = [0.0]
    cache = ServedRefCache(clock=lambda: now[0])
    gen = cache.generation("p")
    cache.invalidate("p")  # an alias moved while this resolution was being read
    cache.put("p", "demo@champion", _target("old:v1"), gen, ttl=60)
    assert cache.get("p", "demo@champion") is None

    gen = cache.generation("p")
    cache.put("p", "demo@champion", _target("new:v2"), gen, ttl=2)
    assert cache.get("p", "demo@champion").model == "new:v2"
    cache.invalidate("q")  # another project: untouched
    assert cache.get("p", "demo@champion") is not None
    now[0] = 2.5
    assert cache.get("p", "demo@champion") is None  # expired

    cache.put("p", "demo@champion", _target("x:v1"), cache.generation("p"), ttl=0)
    assert cache.get("p", "demo@champion") is None  # ttl 0: no cache


def test_invalidation_runs_again_when_the_change_commits(env):
    factory = env["app"].state.session_factory
    served_ref_cache.put(env["pid_a"], "demo@champion", _target(TAG_A), served_ref_cache.generation(env["pid_a"]), 60)
    with factory() as s:
        s.execute(select(GatewayRequest.id).limit(1))  # a transaction is open, as in a real change
        invalidate_served_refs(s, env["pid_a"])
        # a reader between the change and its commit may store the old value...
        served_ref_cache.put(env["pid_a"], "demo@champion", _target(TAG_A), served_ref_cache.generation(env["pid_a"]), 60)
        assert served_ref_cache.get(env["pid_a"], "demo@champion") is not None
        s.commit()  # ...and the commit drops it
    assert served_ref_cache.get(env["pid_a"], "demo@champion") is None


# --- the tag still holds the weights the version was bound to (Z1, ciclo 9) ---------------------------


def _retag(srv: FakeLocalModelServer, tag: str, **row) -> None:
    """What `ollama create <tag>` over an existing tag does: same name, other weights."""
    srv.tags = [{**t, **row} if t["name"] == tag else t for t in srv.tags]
    served_ref_cache.clear()  # the resolution's short cache has expired


def test_a_tag_recreated_with_other_weights_is_not_called_as_the_old_version(env):
    member, srv = env["a"]["member"], env["srv"]
    mid = _champion(env)
    assert _chat(env, member, "matrix/demo@champion").status_code == 200
    _retag(srv, TAG_A, digest="c" * 64)

    for extra in ({"temperature": 0.3}, {"stream": True}):
        resp = _chat(env, member, "matrix/demo@champion", **extra)
        assert resp.status_code == 409, resp.text
        assert resp.json()["detail"]["code"] == "model_version_changed"
    emb = env["client"].post(EMBED, headers=member, json={"model": "matrix/demo@champion", "input": "hi"})
    assert emb.status_code == 409 and emb.json()["detail"]["code"] == "model_version_changed"
    assert _upstream_models(srv) == [TAG_A] and _upstream_models(srv, "/v1/embeddings") == []

    # Binding the version again to what the tag holds now makes it callable, and the old answer is not reused.
    _serve(env, env["a"], mid, 1, TAG_A)
    again = _chat(env, member, "matrix/demo@champion")
    assert again.status_code == 200, again.text
    assert again.headers["x-matrix-cache"] == "MISS"
    assert again.json()["x_matrix"]["served"]["digest"] == "c" * 64


def test_a_tag_that_is_gone_or_became_a_cloud_model_is_not_called(env):
    member, srv = env["a"]["member"], env["srv"]
    _champion(env)
    _retag(srv, TAG_A, remote_host="https://ollama.com:443", remote_model="gpt-oss:120b")
    cloud = _chat(env, member, "matrix/demo@champion")
    assert cloud.status_code == 409 and cloud.json()["detail"]["code"] == "model_version_changed", cloud.text

    srv.tags = [t for t in srv.tags if t["name"] != TAG_A]
    served_ref_cache.clear()
    gone = _chat(env, member, "matrix/demo@champion")
    assert gone.status_code == 409 and "does not exist" in gone.json()["detail"]["message"], gone.text
    assert _upstream_models(srv) == []
