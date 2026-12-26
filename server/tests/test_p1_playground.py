"""P1 (ciclo 10, AND-122): side-by-side playground through the gateway.

Two fake models (simulated providers registered on the gateway) answer the same request: from a real span (its
messages and prompt variables), from a prompt version rendered with the span's variables, and from messages
given as they are. Covered: output, tokens, latency and TTFT per model; one model failing or timing out while
the others still answer; one model at a time by default; paid providers and non-local model names refused before
any call; the run stored and linked to the span; saving a run as a dataset case linked to the span; isolation
between projects and roles; the gateway's request log. The local path (an Ollama tag and
`matrix/<model>@<alias>`) runs against a throwaway local model server.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pytest
from fake_ollama import clear_local_env
from fastapi.testclient import TestClient
from gateway_fakes import FakeLocalModelServer
from rbac_helpers import project_with_roles
from sqlalchemy import select

from matrix_server import projects as project_ops
from matrix_server.app import create_app
from matrix_server.config import Settings
from matrix_server.domain.spans import Message, Span, SpanKind
from matrix_server.gateway.models import GatewayRequest
from matrix_server.gateway.ollama import OllamaProvider
from matrix_server.gateway.router import GatewayRouter, MockProvider, OpenAIProvider
from matrix_server.gateway.served import served_ref_cache
from matrix_server.storage.models import DatasetItem, PlaygroundRun

RUNS = "/api/v1/playground/runs"
TRACE = "a" * 32
SPAN = "b" * 16


@dataclass
class SlowMockProvider(MockProvider):
    """A simulated provider that records when each call starts and ends (to see whether calls overlap)."""

    timeline: list = field(default_factory=list)
    wait_for_starts: int = 1  # no call ends before this many have started: an overlap that does not depend on timing

    async def open_stream(self, messages, model, temperature=0.7, max_tokens=None, **kwargs):
        self.timeline.append(("start", self.name))
        await asyncio.sleep(0.05)
        for _ in range(500):  # up to 10 s; calls made one at a time never get there, and the test sees "end" first
            if sum(kind == "start" for kind, _ in self.timeline) >= self.wait_for_starts:
                break
            await asyncio.sleep(0.02)
        self.timeline.append(("end", self.name))
        return await super().open_stream(messages, model, temperature, max_tokens, **kwargs)


def _gateway(**extra) -> GatewayRouter:
    providers = {
        "openai": OpenAIProvider(name="openai"),
        "ollama": OllamaProvider(name="ollama"),
        "mock": MockProvider(name="mock"),
        "fake-a": MockProvider(name="fake-a", mock_content="Paris is the capital", stream_chunk_delay_ms=5),
        "fake-b": MockProvider(name="fake-b", mock_content="It is Paris"),
    }
    providers.update(extra)
    return GatewayRouter(providers=providers, routing_order=["openai"])


def _span(project_id: str, **fields) -> Span:
    now = datetime.now(UTC)
    base = {
        "span_id": SPAN, "trace_id": TRACE, "name": "chat", "kind": SpanKind.LLM, "start_time": now,
        "end_time": now + timedelta(milliseconds=40), "status": "ok", "model": "qwen2.5:7b", "output": "Paris.",
        "input_messages": [Message(role="system", content="Answer briefly."),
                        Message(role="user", content="What is the capital of France?")],
        "attributes": {"llm.prompt_template.variables": json.dumps({"country": "France"})},
        "invocation_parameters": {"temperature": 0.2, "max_tokens": 64},
        "project_id": project_id,
    }
    base.update(fields)
    return Span(**base)


@pytest.fixture
def env(tmp_path, monkeypatch):
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "MATRIX_PLAYGROUND_MAX_PARALLEL",
                 "MATRIX_PLAYGROUND_TIMEOUT_SECONDS"):
        monkeypatch.delenv(name, raising=False)
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path}/p1.db", span_store="memory"))
    app.state.gateway_router = _gateway()
    factory = app.state.session_factory
    pid, roles = project_with_roles(factory, "P1 one")
    other_pid, other_roles = project_with_roles(factory, "P1 two")
    app.state.span_store.insert([_span(pid)])
    try:
        yield {"client": TestClient(app), "app": app, "factory": factory, "pid": pid, "roles": roles,
               "other_pid": other_pid, "other": other_roles}
    finally:
        app.state.db_engine.dispose()


MODELS = [{"model": "fake-model-a", "provider": "fake-a"}, {"model": "fake-model-b", "provider": "fake-b"}]


def _run(env, body, role="member", roles=None):
    return env["client"].post(RUNS, json=body, headers=(roles or env["roles"])[role])


def test_run_from_a_span_calls_both_models_with_the_span_messages(env):
    resp = _run(env, {"span": {"trace_id": TRACE, "span_id": SPAN}, "models": MODELS})
    assert resp.status_code == 201, resp.text
    run = resp.json()
    assert run["source"] == {"kind": "span", "trace_id": TRACE, "span_id": SPAN, "prompt": None}
    assert run["messages"] == [
        {"role": "system", "content": "Answer briefly."},
        {"role": "user", "content": "What is the capital of France?"},
    ]
    assert run["variables"] == {"country": "France"}
    # the span's invocation parameters are the defaults
    assert run["params"]["temperature"] == 0.2 and run["params"]["max_tokens"] == 64
    a, b = run["results"]
    assert (a["index"], a["provider"], a["status"], a["output"]) == (0, "fake-a", "ok", "Paris is the capital")
    assert (b["index"], b["provider"], b["status"], b["output"]) == (1, "fake-b", "ok", "It is Paris")
    for r in (a, b):
        assert r["simulated"] is True  # fakes are labelled, never passed off as real models
        assert r["prompt_tokens"] > 0 and r["completion_tokens"] > 0
        assert r["total_tokens"] == r["prompt_tokens"] + r["completion_tokens"]
        assert r["latency_ms"] > 0 and r["ttft_ms"] is not None and 0 <= r["ttft_ms"] <= r["latency_ms"]
        assert r["error"] is None
    # stored, and readable by a viewer
    got = env["client"].get(f"{RUNS}/{run['id']}", headers=env["roles"]["viewer"])
    assert got.status_code == 200 and got.json() == run
    listed = env["client"].get(RUNS, params={"trace_id": TRACE, "span_id": SPAN}, headers=env["roles"]["viewer"])
    assert [r["id"] for r in listed.json()["runs"]] == [run["id"]]
    assert env["client"].get(RUNS, params={"span_id": "c" * 16}, headers=env["roles"]["viewer"]).json()["runs"] == []


def test_each_call_goes_through_the_gateway_log(env):
    _run(env, {"span": {"trace_id": TRACE, "span_id": SPAN}, "models": MODELS})
    with env["factory"]() as s:
        rows = s.scalars(select(GatewayRequest).where(GatewayRequest.project_id == env["pid"])).all()
    assert sorted(r.provider for r in rows) == ["fake-a", "fake-b"]
    assert {r.route for r in rows} == {RUNS}


def test_one_model_failing_does_not_stop_the_others(env):
    env["app"].state.gateway_router = _gateway(**{
        "fake-a": MockProvider(name="fake-a", should_fail=True, fail_error_message="model crashed"),
    })
    models = [*MODELS, {"model": "fake-model-c", "provider": "mock", "label": "third"}]
    resp = _run(env, {"span": {"trace_id": TRACE, "span_id": SPAN}, "models": models})
    assert resp.status_code == 201, resp.text
    a, b, c = resp.json()["results"]
    assert a["status"] == "error" and a["output"] == "" and a["error"] and a["error_status"] == 503
    assert b["status"] == "ok" and b["output"] == "It is Paris"
    assert c["status"] == "ok" and c["label"] == "third"


def test_a_model_that_breaks_mid_stream_keeps_the_partial_answer(env):
    env["app"].state.gateway_router = _gateway(**{
        "fake-a": MockProvider(name="fake-a", mock_content="one two three", stream_fail_after_chunks=1),
    })
    resp = _run(env, {"messages": [{"role": "user", "content": "count"}], "models": MODELS})
    a, b = resp.json()["results"]
    assert a["status"] == "error" and a["output"] == "one" and a["error"]
    assert b["status"] == "ok"


def test_a_model_past_its_time_limit_times_out_and_the_others_answer(env):
    env["app"].state.gateway_router = _gateway(**{
        "fake-a": MockProvider(name="fake-a", mock_content="slow slow slow slow", stream_chunk_delay_ms=400),
    })
    resp = _run(env, {"messages": [{"role": "user", "content": "hi"}], "models": MODELS, "timeout_seconds": 0.3})
    a, b = resp.json()["results"]
    assert a["status"] == "timeout" and "0.3 s" in a["error"]
    assert b["status"] == "ok"
    assert resp.json()["params"]["timeout_seconds"] == 0.3


def test_operator_cap_on_the_time_limit(env, monkeypatch):
    monkeypatch.setenv("MATRIX_PLAYGROUND_TIMEOUT_SECONDS", "5")
    resp = _run(env, {"messages": [{"role": "user", "content": "hi"}], "models": MODELS, "timeout_seconds": 300})
    assert resp.json()["params"]["timeout_seconds"] == 5


def _timeline_gateway(wait_for_starts: int = 1):
    timeline: list = []
    gw = _gateway(**{
        "fake-a": SlowMockProvider(name="fake-a", timeline=timeline, wait_for_starts=wait_for_starts),
        "fake-b": SlowMockProvider(name="fake-b", timeline=timeline, wait_for_starts=wait_for_starts),
    })
    return gw, timeline


def test_models_run_one_at_a_time_by_default(env):
    gw, timeline = _timeline_gateway()
    env["app"].state.gateway_router = gw
    assert _run(env, {"messages": [{"role": "user", "content": "hi"}], "models": MODELS}).status_code == 201
    assert timeline == [("start", "fake-a"), ("end", "fake-a"), ("start", "fake-b"), ("end", "fake-b")]


def test_operator_may_run_models_in_parallel(env, monkeypatch):
    monkeypatch.setenv("MATRIX_PLAYGROUND_MAX_PARALLEL", "2")
    gw, timeline = _timeline_gateway(wait_for_starts=2)
    env["app"].state.gateway_router = gw
    resp = _run(env, {"messages": [{"role": "user", "content": "hi"}], "models": MODELS})
    assert [r["index"] for r in resp.json()["results"]] == [0, 1]  # order kept
    assert [kind for kind, _ in timeline[:2]] == ["start", "start"]


def test_prompt_version_rendered_with_the_span_variables(env):
    client, member = env["client"], env["roles"]["member"]
    tpl = [{"role": "system", "content": "You are a geography tutor."},
           {"role": "user", "content": "Capital of {{country}}?"}]
    assert client.post("/api/v1/prompts", json={"name": "geo", "type": "chat", "template": tpl,
                                                "config": {"temperature": 0.1}, "labels": ["staging"]},
                       headers=member).status_code == 201
    assert client.post("/api/v1/prompts", json={"name": "geo", "type": "text", "template": "Name {{country}}'s capital."},
                       headers=member).status_code == 201
    resp = _run(env, {"span": {"trace_id": TRACE, "span_id": SPAN}, "prompt": {"name": "geo", "label": "staging"},
                      "models": MODELS})
    assert resp.status_code == 201, resp.text
    run = resp.json()
    assert run["source"]["kind"] == "span_prompt"
    assert run["source"]["prompt"] == {"name": "geo", "version": 1}
    assert run["messages"][1] == {"role": "user", "content": "Capital of France?"}
    assert run["params"]["temperature"] == 0.1  # prompt config beats the span's parameters
    # latest version without a span, variables given in the request
    resp = _run(env, {"prompt": {"name": "geo"}, "variables": {"country": "Peru"}, "models": MODELS[:1]})
    run = resp.json()
    assert run["source"] == {"kind": "prompt", "trace_id": None, "span_id": None, "prompt": {"name": "geo", "version": 2}}
    assert run["messages"] == [{"role": "user", "content": "Name Peru's capital."}]
    # a variable with no value
    resp = _run(env, {"prompt": {"name": "geo"}, "models": MODELS[:1]})
    assert resp.status_code == 422 and "country" in resp.text
    assert _run(env, {"prompt": {"name": "nope"}, "models": MODELS}).status_code == 404
    assert _run(env, {"prompt": {"name": "geo", "label": "nope"}, "models": MODELS}).status_code == 404


def test_prompt_variables_take_every_name_a_template_takes(env):
    client, member = env["client"], env["roles"]["member"]
    assert client.post("/api/v1/prompts", json={"name": "dotted", "type": "text", "template": "{{user.name}} asks about {{order-id}}"},
                       headers=member).status_code == 201
    resp = _run(env, {"prompt": {"name": "dotted"}, "variables": {"user.name": "Ana", "order-id": "42"}, "models": MODELS[:1]})
    assert resp.status_code == 201, resp.text
    assert resp.json()["messages"] == [{"role": "user", "content": "Ana asks about 42"}]


def test_edited_messages_stay_linked_to_the_span(env):
    resp = _run(env, {"span": {"trace_id": TRACE, "span_id": SPAN},
                      "messages": [{"role": "user", "content": "And of Spain?"}], "models": MODELS, "temperature": 0})
    run = resp.json()
    assert run["source"]["kind"] == "messages" and run["source"]["span_id"] == SPAN
    assert run["messages"] == [{"role": "user", "content": "And of Spain?"}]
    assert run["params"]["temperature"] == 0.0


def test_span_without_messages_uses_its_input(env):
    env["app"].state.span_store.insert([
        _span(env["pid"], span_id="c" * 16, input_messages=[], input='{"messages": [{"role": "user", "content": "hi"}]}'),
        _span(env["pid"], span_id="d" * 16, input_messages=[], input="plain question"),
        _span(env["pid"], span_id="e" * 16, input_messages=[], input=None),
    ])
    first = _run(env, {"span": {"trace_id": TRACE, "span_id": "c" * 16}, "models": MODELS[:1]}).json()
    assert first["messages"] == [{"role": "user", "content": "hi"}]
    second = _run(env, {"span": {"trace_id": TRACE, "span_id": "d" * 16}, "models": MODELS[:1]}).json()
    assert second["messages"] == [{"role": "user", "content": "plain question"}]
    resp = _run(env, {"span": {"trace_id": TRACE, "span_id": "e" * 16}, "models": MODELS[:1]})
    assert resp.status_code == 422 and "no input messages" in resp.text


@pytest.mark.parametrize(
    ("models", "code"),
    [
        ([{"model": "gpt-4o"}], "model_not_local"),  # would fall back to a paid API
        ([{"model": "gpt-4o", "provider": "openai"}], "paid_provider_not_allowed"),
        ([{"model": "x", "provider": "nope"}], "unknown_provider"),
        ([{"model": "ollama/not-allowed-model"}], "model_not_allowed"),
        ([{"model": "fake-model-a", "provider": "fake-a"}, {"model": "claude", "provider": "openai"}],
         "paid_provider_not_allowed"),
    ],
)
def test_paid_or_unknown_models_are_refused_before_any_call(env, models, code):
    resp = _run(env, {"messages": [{"role": "user", "content": "hi"}], "models": models})
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == code
    with env["factory"]() as s:
        assert s.scalars(select(GatewayRequest)).all() == []
        assert s.scalars(select(PlaygroundRun)).all() == []


@pytest.mark.parametrize(
    "body",
    [
        {"models": MODELS},  # no source
        {"messages": [{"role": "user", "content": "x"}], "models": []},
        {"messages": [{"role": "user", "content": "x"}], "models": MODELS * 3},  # 6 > 4
        {"messages": [{"role": "robot", "content": "x"}], "models": MODELS},
        {"prompt": {"name": "p"}, "messages": [{"role": "user", "content": "x"}], "models": MODELS},
        {"prompt": {"name": "p", "version": 1, "label": "a"}, "models": MODELS},
        {"messages": [{"role": "user", "content": "x"}], "models": MODELS, "temperature": 3},
        {"messages": [{"role": "user", "content": "x"}], "models": MODELS, "variables": {"a b": "c"}},
        {"messages": [{"role": "user", "content": "x"}], "models": MODELS, "extra": 1},
    ],
)
def test_invalid_bodies(env, body):
    assert _run(env, body).status_code == 422


def test_save_a_run_as_a_dataset_case_linked_to_the_span(env):
    client, member = env["client"], env["roles"]["member"]
    run = _run(env, {"span": {"trace_id": TRACE, "span_id": SPAN}, "models": MODELS}).json()
    ds = client.post("/api/v1/datasets", json={"name": "golden"}, headers=member).json()
    resp = client.post(f"{RUNS}/{run['id']}/cases", json={"dataset_id": ds["id"], "result_index": 1}, headers=member)
    assert resp.status_code == 201, resp.text
    item = resp.json()
    assert item["expected_output"] == "It is Paris"
    assert item["input"]["question"] == "What is the capital of France?"
    assert item["input"]["country"] == "France"
    assert item["input"]["messages"] == run["messages"]
    with env["factory"]() as s:
        row = s.get(DatasetItem, item["id"])
        assert (row.source_trace_id, row.source_span_id) == (TRACE, SPAN)
        assert row.metadata_ == {"source": "playground", "playground_run_id": run["id"], "model": "fake-model-b",
                                 "simulated": True}
    # by hand, or without an expected output
    resp = client.post(f"{RUNS}/{run['id']}/cases", json={"dataset_id": ds["id"], "expected_output": "Paris"},
                       headers=member)
    assert resp.status_code == 201 and resp.json()["expected_output"] == "Paris"
    resp = client.post(f"{RUNS}/{run['id']}/cases", json={"dataset_id": ds["id"]}, headers=member)
    assert resp.status_code == 201 and resp.json()["expected_output"] is None
    # errors
    assert client.post(f"{RUNS}/{run['id']}/cases", json={"dataset_id": ds["id"], "result_index": 3},
                       headers=member).status_code == 422
    assert client.post(f"{RUNS}/{run['id']}/cases", json={"dataset_id": "nope"}, headers=member).status_code == 404
    assert client.post(f"{RUNS}/nope/cases", json={"dataset_id": ds["id"]}, headers=member).status_code == 404
    assert client.post(f"{RUNS}/{run['id']}/cases", json={"dataset_id": ds["id"], "result_index": 0,
                                                          "expected_output": "x"}, headers=member).status_code == 422


def test_a_failed_model_answer_cannot_be_saved_as_expected(env):
    env["app"].state.gateway_router = _gateway(**{"fake-a": MockProvider(name="fake-a", should_fail=True)})
    run = _run(env, {"messages": [{"role": "user", "content": "hi"}], "models": MODELS}).json()
    ds = env["client"].post("/api/v1/datasets", json={"name": "g"}, headers=env["roles"]["member"]).json()
    resp = env["client"].post(f"{RUNS}/{run['id']}/cases", json={"dataset_id": ds["id"], "result_index": 0},
                              headers=env["roles"]["member"])
    assert resp.status_code == 422 and "no answer" in resp.text


def test_projects_are_isolated(env):
    client = env["client"]
    run = _run(env, {"span": {"trace_id": TRACE, "span_id": SPAN}, "models": MODELS}).json()
    other = env["other"]
    # the span of project one is not visible from project two
    assert _run(env, {"span": {"trace_id": TRACE, "span_id": SPAN}, "models": MODELS}, roles=other).status_code == 404
    assert client.get(f"{RUNS}/{run['id']}", headers=other["viewer"]).status_code == 404
    assert client.get(RUNS, headers=other["viewer"]).json()["runs"] == []
    ds_other = client.post("/api/v1/datasets", json={"name": "theirs"}, headers=other["member"]).json()
    assert client.post(f"{RUNS}/{run['id']}/cases", json={"dataset_id": ds_other["id"]},
                       headers=other["member"]).status_code == 404
    # a dataset of the other project cannot receive a case from this project's run either
    assert client.post(f"{RUNS}/{run['id']}/cases", json={"dataset_id": ds_other["id"]},
                       headers=env["roles"]["member"]).status_code == 404


def test_roles(env):
    client = env["client"]
    body = {"messages": [{"role": "user", "content": "hi"}], "models": MODELS}
    assert _run(env, body, role="viewer").status_code == 403
    assert client.post(RUNS, json=body).status_code == 401
    run = _run(env, body).json()
    assert run["created_by"].startswith("user:")
    assert client.post(f"{RUNS}/{run['id']}/cases", json={"dataset_id": "x"},
                       headers=env["roles"]["viewer"]).status_code == 403
    assert client.get(RUNS, headers=env["roles"]["viewer"]).status_code == 200


def test_deleting_the_project_sweeps_its_runs(env):
    _run(env, {"messages": [{"role": "user", "content": "hi"}], "models": MODELS})
    with env["factory"]() as s, s.begin():
        project_ops.delete_project(s, env["pid"])
    with env["factory"]() as s:
        assert s.scalars(select(PlaygroundRun)).all() == []


# --- the local path: an Ollama tag and `matrix/<model>@<alias>` ---------------------------------------------


@pytest.fixture
def local_env(tmp_path, monkeypatch):
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    clear_local_env(monkeypatch)
    served_ref_cache.clear()
    with FakeLocalModelServer() as srv:
        srv.tags += [{"name": "served-a:v1", "digest": "a" * 64}]
        monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", srv.url)
        monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", srv.url)
        monkeypatch.setenv("MATRIX_GATEWAY_LOCAL_MODELS", "qwen2.5:0.5b")
        app = create_app(Settings(database_url=f"sqlite:///{tmp_path}/p1l.db", span_store="memory"))
        pid, roles = project_with_roles(app.state.session_factory, "P1 local")
        try:
            yield {"client": TestClient(app), "srv": srv, "pid": pid, "roles": roles}
        finally:
            app.state.db_engine.dispose()
            served_ref_cache.clear()


def test_local_tag_and_registry_alias_side_by_side(local_env):
    client, roles, srv = local_env["client"], local_env["roles"], local_env["srv"]
    mid = client.post("/api/v1/mlops/models", headers=roles["member"], json={"name": "demo", "model_type": "lora"}).json()["id"]
    assert client.post(f"/api/v1/mlops/models/{mid}/versions", headers=roles["member"], json={}).status_code == 201
    assert client.put(f"/api/v1/models/{mid}/versions/1/serving", headers=roles["admin"],
                      json={"model": "served-a:v1"}).status_code == 200
    assert client.put(f"/api/v1/models/{mid}/aliases/champion", headers=roles["admin"],
                      json={"version": 1}).status_code == 200
    resp = client.post(RUNS, headers=roles["member"], json={
        "messages": [{"role": "user", "content": "who are you?"}],
        "models": [{"model": "qwen2.5:0.5b"}, {"model": "matrix/demo@champion"}, {"model": "matrix/demo@nope"}],
    })
    assert resp.status_code == 201, resp.text
    tag, champion, missing = resp.json()["results"]
    assert tag["status"] == "ok" and tag["provider"] == "ollama" and tag["simulated"] is False and tag["output"]
    assert champion["status"] == "ok" and champion["provider"] == "ollama"
    assert champion["served"]["model"] == "served-a:v1" and champion["served"]["version"] == 1
    assert champion["ttft_ms"] is not None
    assert missing["status"] == "error" and missing["error"]  # an alias with nothing served: clear error, no fallback
    upstream = [body.get("model") for _m, p, body in srv.requests if p == "/v1/chat/completions"]
    assert upstream == ["qwen2.5:0.5b", "served-a:v1"]
