"""G1 (ciclo 11, AND-137): A/B routes of the gateway, `model: "route/<name>"`.

Two fake local models on a throwaway model server. The split follows the weights on a seeded sample of sessions; the
same session (header, or the caller's trace) keeps its arm, buffered or streaming; an arm that fails is never replaced
by the other, and does not block it; a limited virtual key cannot reach a model through a route; a paid provider never
enters one; the results per arm come from the log and the scores of the traces.
"""

from __future__ import annotations

import asyncio
import json
import random
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fake_ollama import clear_local_env
from fastapi.testclient import TestClient
from gateway_fakes import FakeLocalModelServer
from rbac_helpers import project_with_roles
from sqlalchemy import select

from matrix_server.app import create_app
from matrix_server.config import Settings
from matrix_server.gateway.models import GatewayRequest
from matrix_server.gateway.routes import RouteArm, RouteError, pick_arm
from matrix_server.gateway.served import served_ref_cache
from matrix_server.storage.models import AuditLog, Score

CHAT = "/api/v1/gateway/chat/completions"
ROUTES = "/api/v1/gateway/routes"
KEYS = "/api/v1/gateway/keys"
SESSION = "x-matrix-session-id"
MSG = [{"role": "user", "content": "who are you?"}]
A, B = "served-a:v1", "served-b:v2"
BASE = "qwen2.5:0.5b"


@pytest.fixture
def env(tmp_path, monkeypatch):
    # A paid key on purpose: if a route ever leaked to the default cascade, a remote provider would be called.
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    clear_local_env(monkeypatch)
    served_ref_cache.clear()
    with FakeLocalModelServer() as srv:
        srv.tags += [{"name": A, "digest": "a" * 64}, {"name": B, "digest": "b" * 64}]
        monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", srv.url)
        monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", srv.url)
        monkeypatch.setenv("MATRIX_GATEWAY_LOCAL_MODELS", f"{A},{B},boom,truncated")
        app = create_app(Settings(database_url=f"sqlite:///{tmp_path}/g1c11.db", span_store="memory"))
        factory = app.state.session_factory
        pid, roles = project_with_roles(factory, "AB")
        other, other_roles = project_with_roles(factory, "Other")

        async def paid(*_a, **_k):
            raise AssertionError("a route reached a paid provider")

        for name in ("openai", "anthropic"):
            monkeypatch.setattr(app.state.gateway_router.providers[name], "complete", paid)
            monkeypatch.setattr(app.state.gateway_router.providers[name], "open_stream", paid)
        try:
            with TestClient(app) as client:
                yield {
                    "client": client, "app": app, "srv": srv, "pid": pid, "roles": roles,
                    "other": other, "other_roles": other_roles, "factory": factory,
                }  # fmt: skip
        finally:
            app.state.db_engine.dispose()
            served_ref_cache.clear()


def _arm(name: str, model: str, weight: float = 1) -> dict:
    return {"name": name, "model": model, "weight": weight}


def _route(env, *arms: dict, name: str = "chat", status: int = 201, roles=None) -> dict:
    headers = (roles or env["roles"])["admin"]
    resp = env["client"].post(ROUTES, headers=headers, json={"name": name, "arms": list(arms)})
    assert resp.status_code == status, resp.text
    return resp.json()


def _chat(env, session: str | None = None, *, model: str = "route/chat", headers=None, text: str | None = None, **extra):
    h = dict(headers or env["roles"]["member"])
    if session is not None:
        h[SESSION] = session
    messages = MSG if text is None else [{"role": "user", "content": text}]
    return env["client"].post(CHAT, headers=h, json={"model": model, "messages": messages, **extra})


def _results(env, name: str = "chat", **params) -> dict:
    resp = env["client"].get(f"{ROUTES}/{name}/results", headers=env["roles"]["viewer"], params=params)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    return {**body, "arms": {a["arm"]: a for a in body["arms"]}}


def _rows(env) -> list[GatewayRequest]:
    with env["factory"]() as db:
        return list(db.scalars(select(GatewayRequest).order_by(GatewayRequest.ts)).all())


def _session_of(arm: str, *arms: RouteArm, route: str = "chat") -> str:
    return next(s for i in range(1000) if pick_arm(route, arms, f"session:{(s := f's{i}')}").name == arm)


HALF = (RouteArm("a", A, 1), RouteArm("b", B, 1))


# --------------------------------------------------------------------------- the draw


@pytest.mark.parametrize("weights", [(1, 1), (9, 1), (70, 20, 10), (0.5, 1.5)])
def test_the_split_follows_the_weights_on_a_seeded_sample(weights):
    arms = [RouteArm(f"arm{i}", "m", w) for i, w in enumerate(weights)]
    rng = random.Random(1137)
    n = 20_000
    got = Counter(pick_arm("chat", arms, f"session:{rng.getrandbits(64):x}").name for _ in range(n))
    for i, w in enumerate(weights):
        assert got[f"arm{i}"] / n == pytest.approx(w / sum(weights), abs=0.015)


def test_a_new_weight_only_moves_sessions_towards_the_arm_that_grew():
    keys = [f"session:{i}" for i in range(5000)]
    before = {k: pick_arm("chat", HALF, k).name for k in keys}
    grown = [HALF[0], RouteArm("b", B, 3)]
    after = {k: pick_arm("chat", list(reversed(grown)), k).name for k in keys}  # the order of the arms is irrelevant
    moved = {(before[k], after[k]) for k in keys if before[k] != after[k]}
    assert moved == {("a", "b")}


def test_a_paused_arm_is_never_drawn_and_a_route_without_weight_is_refused():
    arms = [RouteArm("a", A, 0), RouteArm("b", B, 0.001)]
    assert {pick_arm("chat", arms, str(i)).name for i in range(200)} == {"b"}
    with pytest.raises(RouteError):
        pick_arm("chat", [RouteArm("a", A, 0)], "k")


# --------------------------------------------------------------------------- calls


def test_sessions_are_split_and_each_one_keeps_its_arm(env):
    _route(env, _arm("a", f"ollama/{A}", 3), _arm("b", B, 1))
    rng = random.Random(7)
    sessions = [f"user-{rng.getrandbits(32)}" for _ in range(36)]  # under the project's 60 calls a minute
    first = {}
    for s in sessions:
        resp = _chat(env, s, text=s)
        assert resp.status_code == 200, resp.text
        arm = resp.headers["x-matrix-route-arm"]
        assert resp.headers["x-matrix-route"] == "chat"
        assert resp.json()["x_matrix"]["route"] == {"name": "chat", "arm": arm}
        assert resp.json()["choices"][0]["message"]["content"] == f"hello from {A if arm == 'a' else B}"
        first[s] = arm
    share = Counter(first.values())["a"] / len(sessions)
    assert 0.6 < share < 0.9
    for s in sessions[:10]:
        assert _chat(env, s, text="again").headers["x-matrix-route-arm"] == first[s]
        with env["client"].stream(
            "POST", CHAT, headers={**env["roles"]["member"], SESSION: s},
            json={"model": "route/chat", "messages": MSG, "stream": True},
        ) as stream:  # fmt: skip
            assert stream.headers["x-matrix-route-arm"] == first[s]
            events = [json.loads(ln[6:]) for ln in stream.iter_lines() if ln.startswith("data: {")]
        assert events[-1]["x_matrix"]["route"] == {"name": "chat", "arm": first[s]}


def test_without_a_session_the_trace_keeps_the_arm(env, monkeypatch):
    # The arm is drawn from the trace's id. Real ids are random, and once in 2 048 runs all twelve fell on one arm.
    rng = random.Random(7)
    seeded = SimpleNamespace(token_hex=lambda n: rng.randbytes(n).hex())
    monkeypatch.setattr("matrix_server.gateway.tracing.secrets", seeded)
    _route(env, _arm("a", A), _arm("b", B))
    seen = set()
    for i in range(12):
        first = _chat(env, text=f"q{i}")
        arm = first.headers["x-matrix-route-arm"]
        seen.add(arm)
        # the app sends back the trace the gateway answered with, from another span
        parent = f"00-{first.headers['x-matrix-trace-id']}-{'1' * 16}-01"
        for _ in range(2):
            again = _chat(env, headers={**env["roles"]["member"], "traceparent": parent}, text="next")
            assert again.headers["x-matrix-route-arm"] == arm
    assert seen == {"a", "b"}


def test_a_failing_arm_fails_the_call_and_does_not_touch_the_other(env):
    _route(env, _arm("a", A), _arm("broken", "boom"))
    arms = (RouteArm("a", A, 1), RouteArm("broken", "boom", 1))
    ok, bad = _session_of("a", *arms), _session_of("broken", *arms)
    for _ in range(5):  # past the threshold of a circuit breaker
        assert _chat(env, bad).status_code == 503
    assert _chat(env, ok).status_code == 200  # the breaker is the broken arm's own
    assert _chat(env, model=A).status_code == 200  # nor does it reach calls without a route
    assert {body["model"] for _m, p, body in env["srv"].requests if p == "/v1/chat/completions"} == {A, "boom"}

    got = _results(env)["arms"]
    assert (got["broken"]["requests"], got["broken"]["errors"], got["broken"]["error_rate"]) == (5, 5, 1.0)
    assert got["broken"]["errors_not_called"] == 2  # breaker open after 3 failures
    assert got["broken"]["latency_p50_ms"] is None
    assert (got["a"]["requests"], got["a"]["errors"], got["a"]["error_rate"]) == (1, 0, 0.0)


def test_a_stream_cut_by_the_model_counts_as_an_error_of_its_arm(env):
    _route(env, _arm("cut", "truncated"))
    resp = _chat(env, "s", stream=True)
    assert resp.status_code == 200 and '"error"' in resp.text
    assert _results(env)["arms"]["cut"]["errors"] == 1


def test_the_span_and_the_log_name_the_route_and_the_arm(env):
    _route(env, _arm("a", A))
    resp = _chat(env, "s")
    assert env["app"].state.gateway_router.tracer.drain(5.0)
    span = env["app"].state.span_store.get_trace(env["pid"], resp.headers["x-matrix-trace-id"])[1][0]
    assert span.attributes["matrix.gateway.route_name"] == "chat"
    assert span.attributes["matrix.gateway.route_arm"] == "a"
    assert span.attributes["matrix.gateway.requested_model"] == "route/chat"
    assert span.model == A
    log = env["client"].get("/api/v1/gateway/logs", headers=env["roles"]["viewer"]).json()["logs"][0]
    assert (log["route_name"], log["route_arm"], log["route"], log["model"]) == ("chat", "a", CHAT, A)
    assert _rows(env)[0].trace_id == resp.headers["x-matrix-trace-id"]

    _chat(env, model=A, text="direct")
    direct = _rows(env)[-1]
    assert (direct.route_name, direct.route_arm, direct.trace_id) == (None, None, None)


# --------------------------------------------------------------------------- registry references


def _served(env, name: str = "demo") -> str:
    client, roles = env["client"], env["roles"]
    mid = client.post(
        "/api/v1/mlops/models", headers=roles["member"], json={"name": name, "model_type": "lora"}
    ).json()["id"]
    for version, tag in ((1, A), (2, B)):
        client.post(f"/api/v1/mlops/models/{mid}/versions", headers=roles["member"], json={})
        resp = client.put(f"/api/v1/models/{mid}/versions/{version}/serving", headers=roles["admin"], json={"model": tag})
        assert resp.status_code == 200, resp.text
    _alias(env, mid, 1)
    return mid


def _alias(env, mid: str, version: int) -> None:
    resp = env["client"].put(
        f"/api/v1/models/{mid}/aliases/champion", headers=env["roles"]["admin"], json={"version": version}
    )
    assert resp.status_code == 200, resp.text


def test_an_arm_can_be_a_registry_alias_and_follows_it(env):
    mid = _served(env)
    _route(env, _arm("champion", "matrix/demo@champion"))
    first = _chat(env, "s")
    assert first.json()["x_matrix"]["served"]["version"] == 1
    assert first.headers["x-matrix-served-model"] == A
    _alias(env, mid, 2)
    assert _chat(env, "s").headers["x-matrix-served-model"] == B
    arm = _results(env)["arms"]["champion"]
    assert arm["models"] == [{"model": A, "requests": 1}, {"model": B, "requests": 1}]


def test_an_arm_that_no_longer_resolves_is_an_error_of_that_arm(env, monkeypatch):
    mid = _served(env)
    _route(env, _arm("champion", "matrix/demo@champion"), _arm("b", B))
    arms = (RouteArm("champion", "", 1), RouteArm("b", B, 1))
    gone = _session_of("champion", *arms)
    env["client"].delete(f"/api/v1/models/{mid}/aliases/champion", headers=env["roles"]["admin"])
    resp = _chat(env, gone)
    assert resp.status_code == 404 and resp.json()["detail"]["code"] == "model_ref_not_found"
    assert resp.json()["detail"]["message"]
    got = _results(env)["arms"]
    assert (got["champion"]["errors"], got["champion"]["errors_not_called"], got["b"]["requests"]) == (1, 1, 0)

    # the operator takes a local model off the list: refused here, never sent to the remote cascade
    monkeypatch.setenv("MATRIX_GATEWAY_LOCAL_MODELS", A)
    resp = _chat(env, _session_of("b", *arms))
    assert resp.status_code == 400 and resp.json()["detail"]["code"] == "model_not_allowed"
    assert _results(env)["arms"]["b"]["errors"] == 1
    # the weights of a route with a dead arm can still be changed
    resp = env["client"].patch(
        f"{ROUTES}/chat", headers=env["roles"]["admin"],
        json={"arms": [_arm("champion", "matrix/demo@champion", 0), _arm("b", B)]},
    )  # fmt: skip
    assert resp.status_code == 200, resp.text


# --------------------------------------------------------------------------- virtual keys and refusals


def _key(env, *allowed: str, **extra) -> dict[str, str]:
    resp = env["client"].post(
        KEYS, headers=env["roles"]["admin"], json={"name": "k", "allowed_models": list(allowed) or None, **extra}
    )
    assert resp.status_code == 201, resp.text
    return {"Authorization": f"Bearer {resp.json()['secret']}"}


def test_a_limited_key_does_not_reach_a_model_through_a_route(env):
    _route(env, _arm("a", A), _arm("b", B))
    for allowed in ((A,), ("route/chat",), ("chat",)):
        headers = _key(env, *allowed)
        for i in range(8):  # whatever arm the session draws
            for stream in (False, True):
                resp = _chat(env, f"s{i}", headers=headers, stream=stream)
                assert resp.status_code == 403, resp.text
                assert resp.json()["detail"]["code"] == "model_not_allowed_for_key"
                assert A not in resp.text and B not in resp.text
    assert not [1 for _m, p, _b in env["srv"].requests if p == "/v1/chat/completions"]
    assert _chat(env, "s", headers=_key(env, A, f"ollama/{B}")).status_code == 200
    assert _chat(env, "s", headers=_key(env)).status_code == 200
    # an arm with weight 0 cannot be drawn, so it does not count
    env["client"].patch(
        f"{ROUTES}/chat", headers=env["roles"]["admin"], json={"arms": [_arm("a", A), _arm("b", B, 0)]}
    )
    assert _chat(env, "s", headers=_key(env, A)).status_code == 200


def test_a_key_is_checked_by_the_reference_even_when_it_does_not_resolve(env):
    mid = _served(env)
    _route(env, _arm("champion", "matrix/demo@champion"), _arm("b", B))
    allowed, limited = _key(env, "matrix/demo@champion", B), _key(env, B)
    assert _chat(env, "s", headers=allowed).status_code == 200
    env["client"].delete(f"/api/v1/models/{mid}/aliases/champion", headers=env["roles"]["admin"])
    b = _session_of("b", RouteArm("champion", "", 1), RouteArm("b", B, 1))
    assert _chat(env, b, headers=allowed).status_code == 200
    assert _chat(env, b, headers=limited).status_code == 403


def test_an_alias_that_moves_during_the_call_does_not_open_a_model_to_a_limited_key(env, monkeypatch):
    mid = _served(env)
    _route(env, _arm("champion", "matrix/demo@champion"))
    gateway = env["app"].state.gateway_router
    check = gateway._check_key_route

    async def promote_after(*args):
        await check(*args)
        await asyncio.to_thread(_alias, env, mid, 2)

    monkeypatch.setattr(gateway, "_check_key_route", promote_after)
    assert _chat(env, "s", headers=_key(env, A)).status_code == 403
    assert not [1 for _m, p, _b in env["srv"].requests if p == "/v1/chat/completions"]


def test_a_rate_limited_key_cannot_fill_the_log_with_a_dead_arm(env):
    mid = _served(env)
    _route(env, _arm("champion", "matrix/demo@champion"))
    env["client"].delete(f"/api/v1/models/{mid}/aliases/champion", headers=env["roles"]["admin"])
    now = time.time()
    env["app"].state.gateway_router.rate_limiter.clock = lambda: now  # one window for the whole test
    headers = _key(env, rpm_limit=2)
    assert [_chat(env, "s", headers=headers).status_code for _ in range(4)] == [404, 404, 429, 429]
    assert len(_rows(env)) == 2


def test_a_route_only_takes_local_chat_calls_of_its_project(env):
    _route(env, _arm("a", A))
    assert _chat(env, provider="openai").json()["detail"]["code"] == "route_local_only"
    assert _chat(env, provider="mock").status_code == 400
    assert _chat(env, provider="ollama").status_code == 200
    for model in ("route/nope", "route/", "route/chat\n", "route/../chat"):
        resp = _chat(env, model=model)
        assert resp.status_code in (404, 422), resp.text
    resp = _chat(env, headers=env["other_roles"]["member"])
    assert resp.status_code == 404 and resp.json()["detail"]["code"] == "route_not_found"
    resp = env["client"].post(
        "/api/v1/gateway/embeddings", headers=env["roles"]["member"], json={"model": "route/chat", "input": "x"}
    )
    assert resp.status_code == 400 and resp.json()["detail"]["code"] == "route_chat_only"


@pytest.mark.parametrize("prefix", ["Route/", "ROUTE/"])
def test_the_prefix_in_another_case_is_still_the_route(env, prefix):
    """It was taken for an unknown model name and followed the paid cascade, with the prompt."""
    _route(env, _arm("a", A))
    assert _chat(env, model=f"{prefix}chat").json()["x_matrix"]["route"] == {"name": "chat", "arm": "a"}
    assert _chat(env, model=f"{prefix}nope").json()["detail"]["code"] == "route_not_found"


def test_a_registry_reference_in_another_case_is_still_local(env):
    _served(env)
    assert _chat(env, model="Matrix/demo@champion").headers["x-matrix-served-model"] == A
    assert _chat(env, model="MATRIX/nope@champion").status_code == 404
    _route(env, _arm("champion", "Matrix/demo@champion"))
    assert _chat(env, "s").headers["x-matrix-served-model"] == A


@pytest.mark.parametrize("name", ["route", "self", "project_id", "sticky_key", "trace_parent", "virtual_key"])
def test_a_body_cannot_set_the_arguments_of_the_router(env, name):
    """`route` used to overwrite the path in the request log; the others ended in a 500."""
    resp = _chat(env, model=A, **{name: "x"})
    assert resp.status_code == 422 and resp.json()["detail"]["code"] == "unsupported_parameter"
    assert _rows(env) == []


# --------------------------------------------------------------------------- the routes API


@pytest.mark.parametrize(
    ("arms", "status", "code"),
    [
        ([_arm("a", "gpt-4o")], 400, "model_not_allowed"),
        ([_arm("a", "openai/gpt-4o")], 400, "model_not_allowed"),
        ([_arm("a", "gpt-oss:120b-cloud")], 400, "model_not_allowed"),
        ([_arm("a", "route/other")], 422, "route_invalid"),
        ([_arm("a", "matrix/demo")], 422, "invalid_model_ref"),
        ([_arm("a", "matrix/none@champion")], 404, "model_ref_not_found"),
        ([_arm("a", A), _arm("a", B)], 422, "route_invalid"),
        ([_arm("a", A, 0)], 422, "route_invalid"),
        ([_arm("a", A, 1e-9)], 422, "route_invalid"),
        ([_arm("a", A, -1)], 422, None),
        ([_arm("A b", A)], 422, None),
        ([], 422, None),
        ([_arm(f"a{i}", A) for i in range(9)], 422, None),
    ],
)
def test_a_bad_route_is_refused(env, arms, status, code):
    body = _route(env, *arms, status=status)
    if code is not None:
        assert body["detail"]["code"] == code
    assert env["client"].get(ROUTES, headers=env["roles"]["viewer"]).json() == {"items": [], "total": 0}


def test_crud_roles_isolation_and_audit(env):
    client, roles = env["client"], env["roles"]
    out = _route(env, _arm("a", f"ollama/{A}", 3), _arm("b", "local", 1))
    assert out["model"] == "route/chat" and [a["share"] for a in out["arms"]] == [0.75, 0.25]
    assert _route(env, _arm("a", A), status=409)["detail"]["code"] == "route_conflict"
    body = {"name": "x", "arms": [_arm("a", A)]}
    for role in ("member", "viewer"):
        assert client.post(ROUTES, headers=roles[role], json=body).status_code == 403
        assert client.patch(f"{ROUTES}/chat", headers=roles[role], json={"arms": [_arm("a", A)]}).status_code == 403
        assert client.delete(f"{ROUTES}/chat", headers=roles[role]).status_code == 403
        assert client.get(f"{ROUTES}/chat", headers=roles[role]).status_code == 200
    other = env["other_roles"]["admin"]
    assert client.get(ROUTES, headers=other).json()["total"] == 0
    for method, path in (("GET", ""), ("DELETE", ""), ("GET", "/results")):
        assert client.request(method, f"{ROUTES}/chat{path}", headers=other).status_code == 404
    _route(env, _arm("a", A), roles=env["other_roles"])  # the same name in another project is another route

    patched = client.patch(f"{ROUTES}/chat", headers=roles["admin"], json={"description": "0.5b x fine-tune"}).json()
    assert patched["description"] == "0.5b x fine-tune" and patched["arms"] == out["arms"]
    assert client.patch(f"{ROUTES}/chat", headers=roles["admin"], json={"name": "z"}).status_code == 422
    assert client.delete(f"{ROUTES}/chat", headers=roles["admin"]).status_code == 204
    assert client.get(f"{ROUTES}/chat", headers=roles["admin"]).status_code == 404
    assert _chat(env).status_code == 404
    with env["factory"]() as db:
        actions = db.scalars(
            select(AuditLog.action).where(AuditLog.project_id == env["pid"], AuditLog.action.like("gateway_route.%"))
        ).all()
    assert sorted(actions) == ["gateway_route.create", "gateway_route.delete", "gateway_route.update"]


# --------------------------------------------------------------------------- results


def _log(env, arm: str, *, ago: float = 1, status: str = "DIRECT", latency: float = 10.0, trace: str | None = None, **kw):
    """A row of the request log written directly: exact latencies and dates."""
    with env["factory"]() as db:
        db.add(
            GatewayRequest(
                project_id=kw.pop("project", env["pid"]), ts=datetime.now(UTC) - timedelta(minutes=ago), route=CHAT,
                model=kw.pop("model", A), provider=kw.pop("provider", "ollama"), status=status, latency_ms=latency,
                input_tokens=10, output_tokens=5, cache_hit=status == "CACHE_HIT",
                route_name=kw.pop("route", "chat"), route_arm=arm, trace_id=trace, **kw,
            )
        )  # fmt: skip
        db.commit()


def _backdate(env, minutes: float) -> None:
    from matrix_server.gateway.models import GatewayRoute

    with env["factory"]() as db:
        row = db.scalars(select(GatewayRoute).where(GatewayRoute.project_id == env["pid"])).one()
        at = (datetime.now(UTC) - timedelta(minutes=minutes)).isoformat()
        row.arms = [{**a, "added_at": at} for a in row.arms]
        db.commit()


def test_results_per_arm(env):
    _route(env, _arm("a", A, 1), _arm("b", B, 3))
    _backdate(env, 60 * 48)
    for i in range(1, 101):
        _log(env, "a", latency=float(i), ttft_ms=i / 10 if i <= 50 else None)
    _log(env, "a", status="CACHE_HIT", latency=0.1, provider="cache")
    _log(env, "a", status="CANCELLED", latency=9999)
    _log(env, "a", status="ERROR", latency=9999)
    _log(env, "a", status="ERROR", latency=0, provider="none")
    _log(env, "a", ago=60 * 24, latency=5000.0)
    _log(env, "a", route="another", latency=777)
    _log(env, "a", project=env["other"], latency=777)

    out = _results(env, window_hours=1)
    a, b = out["arms"]["a"], out["arms"]["b"]
    assert out["window_hours"] == 1 and out["route"] == "chat"
    assert (a["requests"], a["successes"], a["cache_hits"], a["cancelled"]) == (104, 100, 1, 1)
    assert (a["errors"], a["errors_not_called"], a["error_rate"]) == (2, 1, round(2 / 102, 4))
    assert (a["latency_p50_ms"], a["latency_p95_ms"], a["latency_samples"]) == (50.5, 95.05, 100)
    assert (a["ttft_p50_ms"], a["ttft_samples"]) == (2.55, 50)
    assert (a["input_tokens"], a["output_tokens"], a["share"]) == (1000, 500, 0.25)
    # no data is null, never zero
    assert (b["requests"], b["error_rate"], b["latency_p50_ms"], b["ttft_p95_ms"], b["scores"]) == (0, None, None, None, [])
    assert _results(env)["arms"]["a"]["successes"] == 101


def test_scores_of_the_traces_go_to_the_arm_that_answered(env):
    _route(env, _arm("a", A), _arm("b", B))
    _backdate(env, 60)
    _log(env, "a", trace="t1")
    _log(env, "a", trace="t1")  # two calls of one trace: its score counts once
    _log(env, "a", trace="t2")
    _log(env, "b", trace="t3")
    _log(env, "a", trace="t4")
    _log(env, "b", trace="t4")  # this trace went through both arms

    def score(trace, value, project=None, **kw):
        return Score(
            project_id=project or env["pid"], trace_id=trace, name=kw.pop("name", "quality"), value=value,
            source="online", **kw,
        )  # fmt: skip

    with env["factory"]() as db:
        db.add_all(
            [
                score("t1", 1.0, judge_model="qwen2.5:7b"),
                score("t2", 0.5, judge_model="qwen2.5:7b"),
                score("t2", 0.0, judge_model="qwen2.5:1.5b"),
                score("t2", 0.9, simulated=True),
                score("t3", 0.25, judge_model="qwen2.5:7b"),
                score("t3", 1.0, name="thumbs"),
                score("t4", 0.0, judge_model="qwen2.5:7b"),
                score("t1", 0.0, project=env["other"], judge_model="qwen2.5:7b"),
            ]
        )
        db.commit()
    out = _results(env)
    assert out["mixed_traces"] == 1
    assert out["arms"]["a"]["scores"] == [
        {"name": "quality", "judge_model": "qwen2.5:1.5b", "mean": 0.0, "samples": 1},
        {"name": "quality", "judge_model": "qwen2.5:7b", "mean": 0.75, "samples": 2},
    ]
    assert out["arms"]["a"]["simulated_scores"] == 1
    assert out["arms"]["b"]["scores"] == [
        {"name": "quality", "judge_model": "qwen2.5:7b", "mean": 0.25, "samples": 1},
        {"name": "thumbs", "judge_model": None, "mean": 1.0, "samples": 1},
    ]


def test_an_arm_that_changes_model_starts_counting_again(env):
    _route(env, _arm("a", A), _arm("b", B))
    _backdate(env, 60)
    _log(env, "a")
    _log(env, "b")
    patch = {"arms": [_arm("a", A, 5), _arm("b", BASE)]}
    resp = env["client"].patch(f"{ROUTES}/chat", headers=env["roles"]["admin"], json=patch)
    assert resp.status_code == 200, resp.text
    got = _results(env)["arms"]
    assert (got["a"]["requests"], got["b"]["requests"]) == (1, 0)
    assert got["a"]["since"] < got["b"]["since"]


def test_results_list_the_newest_traces_of_each_arm(env):
    _route(env, _arm("a", A), _arm("b", B), _arm("quiet", BASE))
    _backdate(env, 60)
    for i in range(7):
        _log(env, "a", ago=10 + i, trace=f"a{i}")
    _log(env, "a", ago=1, trace="a6")  # a new call in the oldest trace: it is the newest one now
    _log(env, "a", ago=2)  # not traced (`trace_mode: off`)
    _log(env, "b", ago=3, trace="b0", status="ERROR")
    _log(env, "b", ago=3, trace="x", project=env["other"])
    _log(env, "b", ago=3, trace="y", route="another")
    arms = _results(env)["arms"]
    assert [t["trace_id"] for t in arms["a"]["recent_traces"]] == ["a6", "a0", "a1", "a2", "a3"]
    assert [t["trace_id"] for t in arms["b"]["recent_traces"]] == ["b0"]
    assert arms["quiet"]["recent_traces"] == []
    newest = datetime.fromisoformat(arms["a"]["recent_traces"][0]["ts"])
    assert newest.tzinfo is not None and datetime.now(UTC) - newest < timedelta(minutes=5)
