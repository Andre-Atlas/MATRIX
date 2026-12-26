"""X1 (ciclo 10, AND-125): every gateway chat call becomes an LLM span in the caller's project.

Chat, streaming with TTFT, provider error and fallback, `traceparent`, a key with tracing off or `metadata`,
redaction of the content, and the best-effort writer (a failing span store or a full queue never touch the call).
Hermetic: in-process mock providers and the in-memory span store."""

from __future__ import annotations

import json
import threading
import time

import pytest
from fastapi.testclient import TestClient
from rbac_helpers import add_membership, make_user, session_token
from sqlalchemy import select

from matrix_server import metrics
from matrix_server.app import create_app
from matrix_server.auth import Role, create_project
from matrix_server.config import Settings
from matrix_server.domain.spans import SpanKind
from matrix_server.gateway.router import MockProvider
from matrix_server.gateway.tracing import (
    ERROR_TEXT_NOT_KEPT,
    CallTrace,
    GatewayTracer,
    TraceParent,
    build_span,
    parse_traceparent,
)
from matrix_server.safety.evaluator import redact_sensitive
from matrix_server.storage.models import AuditLog

CHAT = "/api/v1/gateway/chat/completions"
KEYS = "/api/v1/gateway/keys"
PARENT_TRACE = "4bf92f3577b34da6a3ce929d0e0e4736"
PARENT_SPAN = "00f067aa0ba902b7"
CPF = "529.982.247-25"
OPENAI_KEY = "sk-proj-" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6"


@pytest.fixture(autouse=True)
def _hermetic_env(monkeypatch):
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "MATRIX_LOCAL_MODEL_ENDPOINTS", "MATRIX_LOCAL_LLM_URL"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def env(tmp_path):
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path}/x1.db", span_store="memory"))
    factory = app.state.session_factory
    with factory() as db:
        project, _ = create_project(db, "X1", with_key=False)
        db.commit()
        pid = project.id
    uid = make_user(factory)
    add_membership(factory, uid, pid, Role.ADMIN)
    heads = {"Authorization": f"Bearer {session_token(factory, uid)}", "X-Matrix-Project": pid}
    gw = app.state.gateway_router
    gw.providers["mock"].simulated_latency_ms = 0
    yield app, TestClient(app), pid, heads
    app.state.db_engine.dispose()


def _span(app, pid, trace_id):
    tracer = app.state.gateway_router.tracer
    assert tracer.drain(5.0)
    found = app.state.span_store.get_trace(pid, trace_id)
    assert found is not None, "no span for the call"
    _, spans = found
    assert len(spans) == 1
    return spans[0]


def _key(client, heads, **body):
    resp = client.post(KEYS, headers=heads, json={"name": "app", **body})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _chat(client, headers, content="Hello", **extra):
    body = {"model": "gpt-4o", "provider": "mock", "messages": [{"role": "user", "content": content}], **extra}
    return client.post(CHAT, headers=headers, json=body)


# --- traceparent parsing ---------------------------------------------------------------------------


def test_parse_traceparent_accepts_w3c_and_ignores_anything_invalid():
    assert parse_traceparent(f"00-{PARENT_TRACE}-{PARENT_SPAN}-01") == TraceParent(PARENT_TRACE, PARENT_SPAN)
    assert parse_traceparent(f" 00-{PARENT_TRACE.upper()}-{PARENT_SPAN}-00 ") == TraceParent(PARENT_TRACE, PARENT_SPAN)
    # a future version may carry more fields
    assert parse_traceparent(f"01-{PARENT_TRACE}-{PARENT_SPAN}-01-extra") == TraceParent(PARENT_TRACE, PARENT_SPAN)
    for bad in (
        None,
        "",
        "garbage",
        f"ff-{PARENT_TRACE}-{PARENT_SPAN}-01",  # forbidden version
        f"00-{'0' * 32}-{PARENT_SPAN}-01",  # all-zero trace id
        f"00-{PARENT_TRACE}-{'0' * 16}-01",  # all-zero parent id
        f"00-{PARENT_TRACE[:-1]}-{PARENT_SPAN}-01",  # short trace id
        f"00-{PARENT_TRACE}-{PARENT_SPAN}-01-extra",  # version 00 has exactly four fields
        f"00-{PARENT_TRACE}-{PARENT_SPAN}-0g",
        "00-" + "a" * 300,
    ):
        assert parse_traceparent(bad) is None, bad


# --- chat ------------------------------------------------------------------------------------------


def test_chat_call_becomes_an_llm_span_in_the_callers_project(env):
    app, client, pid, heads = env
    resp = _chat(client, heads, "What is MATRIX?", temperature=0.2, max_tokens=50, tools=[{"type": "function"}])
    assert resp.status_code == 200, resp.text
    trace_id, span_id = resp.headers["x-matrix-trace-id"], resp.headers["x-matrix-span-id"]
    assert resp.json()["x_matrix"]["trace"] == {"trace_id": trace_id, "span_id": span_id}
    span = _span(app, pid, trace_id)
    assert span.span_id == span_id and span.parent_span_id is None
    assert span.kind == SpanKind.LLM and span.name == "gateway.chat_completions"
    assert span.status == "ok" and span.status_message is None
    assert span.model == "gpt-4o" and span.provider == "mock"
    usage = resp.json()["usage"]
    assert (span.input_tokens, span.output_tokens) == (usage["prompt_tokens"], usage["completion_tokens"])
    assert span.cost_usd == 0.0  # simulated: free, and no "unknown price" flag
    assert "matrix.cost_unknown_model" not in span.attributes
    assert span.ttft_ms is None  # not streaming
    assert [(m.role, m.content) for m in span.input_messages] == [("user", "What is MATRIX?")]
    assert span.output == resp.json()["choices"][0]["message"]["content"]
    assert span.invocation_parameters == {
        "temperature": 0.2, "max_tokens": 50, "stream": False, "other_params": ["tools"]
    }
    attrs = span.attributes
    assert attrs["matrix.gateway.requested_model"] == "gpt-4o"
    assert attrs["matrix.gateway.status"] == "DIRECT" and attrs["matrix.gateway.cache"] == "MISS"
    assert attrs["matrix.gateway.trace_mode"] == "full" and attrs["matrix.gateway.simulated"] is True
    assert span.duration_ms >= 0 and span.end_time >= span.start_time


@pytest.mark.parametrize("extra", [{}, {"stream": True}, {"provider": "nope"}])
def test_span_names_its_own_request_log(env, extra):
    """The trace screen opens the gateway log of the call by this id, in the caller's project only."""
    app, client, pid, heads = env
    resp = _chat(client, heads, "Which log is mine?", **extra)
    app.state.gateway_router.tracer.drain(5.0)
    if "provider" in extra:  # refused before any log row: the span promises no log
        assert resp.status_code >= 400
        summaries, _ = app.state.span_store.list_traces(pid)
        spans = [s for t in summaries for s in app.state.span_store.get_trace(pid, t.trace_id)[1]]
    else:
        spans = [_span(app, pid, resp.headers["x-matrix-trace-id"])]
    ids = [s.attributes.get("matrix.gateway.request_id") for s in spans]
    logs = client.get("/api/v1/gateway/logs", headers=heads).json()["logs"]
    assert [i for i in ids if i] == [entry["id"] for entry in logs]
    for entry in logs:
        one = client.get("/api/v1/gateway/logs", params={"request_id": entry["id"]}, headers=heads).json()
        assert one == {"logs": [entry], "total": 1}
    unknown = client.get("/api/v1/gateway/logs", params={"request_id": "gw-000000000000"}, headers=heads).json()
    assert unknown == {"logs": [], "total": 0}


def test_cache_hit_is_traced_as_a_free_call(env):
    app, client, pid, heads = env
    assert _chat(client, heads, "same").status_code == 200
    resp = _chat(client, heads, "same")
    assert resp.headers["x-matrix-cache"] == "HIT"
    span = _span(app, pid, resp.headers["x-matrix-trace-id"])
    assert span.provider == "cache" and span.cost_usd == 0.0
    assert span.attributes["matrix.gateway.cache"] == "HIT" and span.attributes["matrix.gateway.status"] == "CACHE_HIT"


def test_paid_provider_cost_comes_from_the_gateway(env):
    app, client, pid, heads = env
    from matrix_server.gateway.router import GatewayRouter

    gw: GatewayRouter = app.state.gateway_router
    paid = MockProvider(name="paidmock", simulated_latency_ms=0)
    paid.is_simulated = False  # stands for a remote provider that bills
    gw.register_provider(paid)
    resp = _chat(client, heads, "price me", provider="paidmock")
    assert resp.status_code == 200, resp.text
    span = _span(app, pid, resp.headers["x-matrix-trace-id"])
    row = gw.get_logs(project_id=pid, limit=1)[0]
    assert span.cost_usd == pytest.approx(row["cost_usd"]) and span.cost_usd > 0


# --- streaming -------------------------------------------------------------------------------------


def test_stream_span_has_ttft_and_the_relayed_text(env):
    app, client, pid, heads = env
    resp = _chat(client, heads, "stream it", stream=True)
    assert resp.status_code == 200, resp.text
    trace_id = resp.headers["x-matrix-trace-id"]
    chunks = [json.loads(b[6:]) for b in resp.text.split("\n\n") if b.startswith("data: {")]
    text = "".join(c["choices"][0]["delta"].get("content") or "" for c in chunks if c.get("choices"))
    assert chunks[-1]["x_matrix"]["trace"]["trace_id"] == trace_id
    span = _span(app, pid, trace_id)
    assert span.status == "ok" and span.output == text and text
    assert span.ttft_ms is not None and 0 <= span.ttft_ms <= span.duration_ms + 1
    assert [e.name for e in span.events] == ["first_token"]
    assert span.attributes["matrix.gateway.stream"] is True and span.attributes["matrix.gateway.cache"] == "BYPASS"
    assert span.invocation_parameters["stream"] is True


def _delta(**delta) -> dict:
    return {"id": "c", "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": delta, "finish_reason": None}]}


def _part(index, id_=None, name=None, arguments=None) -> dict:
    function = {k: v for k, v in (("name", name), ("arguments", arguments)) if v is not None}
    return {k: v for k, v in (("index", index), ("id", id_), ("function", function)) if v is not None}


@pytest.mark.parametrize("deltas", [
    [  # OpenAI: the arguments of two calls in pieces
        [_part(0, "a", "search", "")], [_part(0, arguments='{"q": ')], [_part(1, "b", "refund", '{"id"')],
        [_part(0, arguments='"x"}')], [_part(1, arguments=": 7}")],
    ],
    [[_part(None, "a", "search", '{"q": "x"}')], [_part(None, "b", "refund", {"id": 7})]],  # whole calls, no index
])
def test_streamed_tool_calls_are_put_together_in_the_span(env, monkeypatch, deltas):
    """They only showed up as raw pieces inside the text, so no metric or screen could read them."""
    app, client, pid, heads = env
    upstream = type(app.state.gateway_router.providers["mock"])
    original = upstream.open_stream

    async def with_tools(self, *args, **kwargs):
        opened = await original(self, *args, **kwargs)

        async def chunks():
            for parts in deltas:
                yield _delta(tool_calls=parts)

        opened.chunks = chunks
        return opened

    monkeypatch.setattr(upstream, "open_stream", with_tools)
    resp = _chat(client, heads, "use the tools", stream=True)
    assert resp.status_code == 200, resp.text
    (out,) = _span(app, pid, resp.headers["x-matrix-trace-id"]).output_messages
    assert [c.name for c in out.tool_calls] == ["search", "refund"]
    assert [json.loads(c.arguments) if isinstance(c.arguments, str) else c.arguments for c in out.tool_calls] == [{"q": "x"}, {"id": 7}]


def test_stream_failing_midway_is_an_error_span(env):
    app, client, pid, heads = env
    app.state.gateway_router.providers["mock"].stream_fail_after_chunks = 1
    resp = _chat(client, heads, "break midway", stream=True)
    assert resp.status_code == 200
    span = _span(app, pid, resp.headers["x-matrix-trace-id"])
    assert span.status == "error" and span.status_message
    assert span.attributes["matrix.gateway.status"] == "ERROR"


# --- errors and fallback ---------------------------------------------------------------------------


def test_provider_error_is_an_error_span_with_the_http_status(env):
    app, client, pid, heads = env
    gw = app.state.gateway_router
    gw.providers["mock"].should_fail = True
    resp = _chat(client, heads, "fail")
    assert resp.status_code == 503
    trace_id = resp.headers.get("x-matrix-trace-id")
    assert trace_id is None  # an error answer carries no routing headers; find the span by project
    tracer = gw.tracer
    assert tracer.drain(5.0)
    traces = app.state.span_store.list_traces(pid)
    items = traces[0] if isinstance(traces, tuple) else traces
    assert len(items) == 1
    span = _span(app, pid, items[0].trace_id)
    assert span.status == "error" and span.attributes["http.status_code"] == 503
    assert "Mock provider forced failure" in span.status_message
    assert span.attributes["matrix.gateway.status"] == "ERROR" and span.provider == "mock"


def test_fallback_attempts_are_events_on_the_span(env):
    app, client, pid, heads = env
    gw = app.state.gateway_router
    gw.register_provider(MockProvider(name="flaky", should_fail=True, simulated_latency_ms=0))
    gw.register_provider(MockProvider(name="steady", simulated_latency_ms=0))
    gw.set_routing_order(["flaky", "steady"])
    body = {"model": "gpt-4o", "messages": [{"role": "user", "content": "fallback"}]}
    resp = client.post(CHAT, headers=heads, json=body)
    assert resp.status_code == 200, resp.text
    span = _span(app, pid, resp.headers["x-matrix-trace-id"])
    assert span.status == "ok" and span.provider == "steady"
    assert span.attributes["matrix.gateway.status"] == "FALLBACK"
    [event] = span.events
    assert event.name == "gateway.attempt_error" and event.attributes["llm.provider"] == "flaky"
    assert "forced failure" in event.attributes["exception.message"]


def test_refused_call_is_traced_too(env):
    app, client, pid, heads = env
    key = _key(client, heads, allowed_models=["mock/other"])
    resp = _chat(client, {"Authorization": f"Bearer {key['secret']}"}, "not allowed")
    assert resp.status_code == 403
    gw = app.state.gateway_router
    assert gw.tracer.drain(5.0)
    traces = app.state.span_store.list_traces(pid)
    items = traces[0] if isinstance(traces, tuple) else traces
    span = _span(app, pid, items[0].trace_id)
    assert span.status == "error" and span.attributes["http.status_code"] == 403
    assert "model_not_allowed_for_key" in span.status_message
    assert span.attributes["matrix.gateway.virtual_key_id"] == key["key"]["id"]


# --- caller's trace --------------------------------------------------------------------------------


@pytest.mark.parametrize("stream", [False, True])
def test_traceparent_puts_the_span_in_the_callers_trace(env, stream):
    app, client, pid, heads = env
    headers = {**heads, "traceparent": f"00-{PARENT_TRACE}-{PARENT_SPAN}-01"}
    resp = _chat(client, headers, "child", stream=stream)
    assert resp.status_code == 200
    assert resp.headers["x-matrix-trace-id"] == PARENT_TRACE
    span = _span(app, pid, PARENT_TRACE)
    assert span.trace_id == PARENT_TRACE and span.parent_span_id == PARENT_SPAN
    assert span.span_id == resp.headers["x-matrix-span-id"] != PARENT_SPAN


def test_invalid_traceparent_starts_a_new_trace(env):
    app, client, pid, heads = env
    resp = _chat(client, {**heads, "traceparent": f"00-{'0' * 32}-{PARENT_SPAN}-01"}, "new trace")
    assert resp.status_code == 200
    trace_id = resp.headers["x-matrix-trace-id"]
    assert trace_id != "0" * 32
    assert _span(app, pid, trace_id).parent_span_id is None


# --- virtual key trace mode ------------------------------------------------------------------------


def test_key_with_trace_off_writes_no_span_and_metadata_writes_no_content(env):
    app, client, pid, heads = env
    off = _key(client, heads, trace_mode="off")
    meta = _key(client, heads, trace_mode="metadata")
    assert off["key"]["trace_mode"] == "off" and meta["key"]["trace_mode"] == "metadata"

    resp = _chat(client, {"Authorization": f"Bearer {off['secret']}"}, "secret plan")
    assert resp.status_code == 200
    assert "x-matrix-trace-id" not in resp.headers and "trace" not in resp.json()["x_matrix"]
    assert app.state.gateway_router.tracer.drain(5.0)
    traces = app.state.span_store.list_traces(pid)
    assert not (traces[0] if isinstance(traces, tuple) else traces)

    resp = _chat(client, {"Authorization": f"Bearer {meta['secret']}"}, "private words", stream=True)
    assert resp.status_code == 200
    span = _span(app, pid, resp.headers["x-matrix-trace-id"])
    assert span.input_messages == [] and span.output is None and span.output_messages == []
    assert "private words" not in span.model_dump_json()
    assert span.input_tokens > 0 and span.ttft_ms is not None  # metadata stays
    assert span.attributes["matrix.gateway.trace_mode"] == "metadata"
    assert span.attributes["matrix.gateway.virtual_key_prefix"] == meta["key"]["prefix"]


def test_metadata_keeps_no_text_of_a_provider_error(env):
    """The provider's message can quote the prompt (audit Z-07)."""
    app, client, pid, heads = env
    gw = app.state.gateway_router
    gw.register_provider(MockProvider(name="flaky", should_fail=True, simulated_latency_ms=0))
    gw.register_provider(MockProvider(name="steady", simulated_latency_ms=0))
    gw.set_routing_order(["flaky", "steady"])
    auth = {"Authorization": f"Bearer {_key(client, heads, trace_mode='metadata')['secret']}"}
    body = {"model": "gpt-4o", "messages": [{"role": "user", "content": "private words"}]}
    resp = client.post(CHAT, headers=auth, json=body)
    assert resp.status_code == 200, resp.text
    span = _span(app, pid, resp.headers["x-matrix-trace-id"])
    [event] = span.events
    assert event.attributes["llm.provider"] == "flaky"
    assert event.attributes["exception.message"] == ERROR_TEXT_NOT_KEPT

    gw.set_routing_order(["flaky"])
    resp = client.post(CHAT, headers=auth, json={**body, "model": "gpt-4o-mini"})
    assert resp.status_code >= 500
    assert gw.tracer.drain(5.0)
    traces = app.state.span_store.list_traces(pid)
    items = traces[0] if isinstance(traces, tuple) else traces
    failed = [s for s in (_span(app, pid, t.trace_id) for t in items) if s.status == "error"]
    assert len(failed) == 1 and failed[0].status_message == ERROR_TEXT_NOT_KEPT
    assert failed[0].attributes["http.status_code"] == resp.status_code
    assert "forced failure" not in failed[0].model_dump_json()


def test_admin_changes_the_trace_mode_of_a_key(env):
    app, client, _pid, heads = env
    created = _key(client, heads)
    assert created["key"]["trace_mode"] == "full"
    kid = created["key"]["id"]
    resp = client.patch(f"{KEYS}/{kid}", headers=heads, json={"trace_mode": "off"})
    assert resp.status_code == 200 and resp.json()["key"]["trace_mode"] == "off"
    assert client.patch(f"{KEYS}/{kid}", headers=heads, json={"trace_mode": "nope"}).status_code == 422
    assert client.patch(f"{KEYS}/{kid}", headers=heads, json={"trace_mode": "off", "x": 1}).status_code == 422
    assert client.patch(f"{KEYS}/missing", headers=heads, json={"trace_mode": "off"}).status_code == 404
    # takes effect on the next call
    resp = _chat(client, {"Authorization": f"Bearer {created['secret']}"}, "after patch")
    assert resp.status_code == 200 and "x-matrix-trace-id" not in resp.headers
    with app.state.session_factory() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.action == "gateway_key.update")).all()
    assert len(rows) == 1 and rows[0].detail["trace_mode"] == {"from": "full", "to": "off"}


def test_only_admins_change_the_trace_mode(env):
    app, client, pid, heads = env
    kid = _key(client, heads)["key"]["id"]
    factory = app.state.session_factory
    member = make_user(factory)
    add_membership(factory, member, pid, Role.MEMBER)
    member_heads = {"Authorization": f"Bearer {session_token(factory, member)}", "X-Matrix-Project": pid}
    assert client.patch(f"{KEYS}/{kid}", headers=member_heads, json={"trace_mode": "off"}).status_code == 403


# --- redaction -------------------------------------------------------------------------------------


JWT = "eyJ" + "hbGciOiJub25lIn0" + ".eyJ" + "zdWIiOiJkZW1vIn0" + "." + "x" * 24  # made up
GITHUB = "ghp_" + "a1B2" * 9


@pytest.mark.parametrize(
    ("secret", "marker"),
    [
        ("52998224725", "[redacted:cpf]"),
        ("529982247-25", "[redacted:cpf]"),
        ("3782 822463 10005", "[redacted:card]"),
        ("378282246310005", "[redacted:card]"),
        (GITHUB, "[redacted:github_token]"),
        (JWT, "[redacted:jwt]"),
    ],
)
def test_more_secrets_are_redacted(secret, marker):  # audit Z-08
    assert redact_sensitive(f"use {secret}, please") == f"use {marker}, please"


@pytest.mark.parametrize("text", ["11987654321", "11111111111", "1766620800000", "id 12345678901x", "v1.52998224725", "eyJ.a.b"])
def test_other_numbers_and_ids_stay(text):
    assert redact_sensitive(text) == text


def test_the_model_and_tool_names_are_redacted_too(env):
    app, client, pid, heads = env
    messages = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": GITHUB, "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "c1", "content": "ok"},
    ]
    resp = client.post(CHAT, headers=heads, json={"provider": "mock", "model": OPENAI_KEY, "messages": messages})
    assert resp.status_code == 200, resp.text
    dumped = _span(app, pid, resp.headers["x-matrix-trace-id"]).model_dump_json()
    assert GITHUB not in dumped and OPENAI_KEY not in dumped
    assert "[redacted:github_token]" in dumped and "[redacted:api_key]" in dumped


def test_content_goes_through_the_existing_redaction(env):
    app, client, pid, heads = env
    resp = _chat(client, heads, f"My CPF is {CPF} and my key is {OPENAI_KEY}")
    assert resp.status_code == 200, resp.text
    span = _span(app, pid, resp.headers["x-matrix-trace-id"])
    dumped = span.model_dump_json()
    assert CPF not in dumped and OPENAI_KEY not in dumped
    assert "[redacted:cpf]" in span.input_messages[0].content
    assert "[redacted:api_key]" in span.input_messages[0].content


def test_media_parts_are_counted_not_copied():
    tracer = GatewayTracer(store=None)
    captured = []
    tracer.offer = captured.append  # type: ignore[method-assign]
    content = [
        {"type": "text", "text": f"look at {CPF}"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64," + "A" * 1000}},
    ]
    trace = CallTrace(
        tracer=tracer, project_id="p1", route=CHAT, requested_model="m", mode="full",
        messages=[{"role": "user", "content": content}], params={}, stream=False, parent=None, virtual_key=None,
    )
    trace.finish(output_text="ok")
    span = build_span(captured[0], 100_000)
    assert span.input_messages[0].content == "look at [redacted:cpf]"
    assert "base64" not in span.model_dump_json()
    assert span.attributes["matrix.gateway.media_parts_not_copied"] == 1


# --- best effort, off the response path -------------------------------------------------------------


class _FailingStore:
    def __init__(self):
        self.calls = 0

    def insert(self, spans):
        self.calls += 1
        raise RuntimeError("clickhouse down")


def test_failing_span_store_never_touches_the_call(env):
    app, client, _pid, heads = env
    gw = app.state.gateway_router
    store = _FailingStore()
    gw.tracer = GatewayTracer(store, retry_delay=0)
    before = metrics.GATEWAY_TRACE_SPANS.value(outcome="dropped")
    resp = _chat(client, heads, "store is down")
    assert resp.status_code == 200 and resp.json()["choices"]
    assert gw.tracer.drain(5.0)
    assert store.calls == 2  # one retry, then dropped
    assert gw.tracer.dropped == 1 and gw.tracer.written == 0
    assert metrics.GATEWAY_TRACE_SPANS.value(outcome="dropped") == before + 1


class _SlowStore:
    def __init__(self):
        self.release = threading.Event()
        self.spans = []

    def insert(self, spans):
        self.release.wait(5)
        self.spans.extend(spans)


def test_slow_span_store_does_not_delay_the_answer_and_a_full_queue_drops(env):
    app, client, _pid, heads = env
    gw = app.state.gateway_router
    store = _SlowStore()
    gw.tracer = GatewayTracer(store, max_pending=2, flush_spans=1, flush_interval=0.01)
    started = time.monotonic()
    for i in range(5):
        assert _chat(client, heads, f"slow store {i}").status_code == 200
    assert time.monotonic() - started < 4  # nobody waited for the 5 s store
    assert gw.tracer.dropped >= 3
    store.release.set()
    assert gw.tracer.drain(5.0)
    assert len(store.spans) == gw.tracer.written == 5 - gw.tracer.dropped


def test_hooks_run_for_gateway_spans(env):
    app, client, pid, heads = env
    gw = app.state.gateway_router
    seen = []
    gw.tracer.on_written = lambda project_id, spans: seen.append((project_id, [s.span_id for s in spans]))
    resp = _chat(client, heads, "hooks")
    assert gw.tracer.drain(5.0)
    assert seen == [(pid, [resp.headers["x-matrix-span-id"]])]


def test_tracing_can_be_turned_off(tmp_path):
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path}/off.db", span_store="memory", gateway_trace=False))
    try:
        assert app.state.gateway_router.tracer is None
    finally:
        app.state.db_engine.dispose()


# --- span builder ----------------------------------------------------------------------------------


def test_served_reference_keeps_the_model_asked_and_the_version_served():
    tracer = GatewayTracer(store=None)
    captured = []
    tracer.offer = captured.append  # type: ignore[method-assign]
    trace = CallTrace(
        tracer=tracer, project_id="p1", route=CHAT, requested_model="matrix/demo@champion", mode="full",
        messages=[{"role": "user", "content": "hi", "tool_calls": None}], params={}, stream=False, parent=None,
        virtual_key=None,
    )
    trace.record({"model": "matrix-demo:v3", "provider": "ollama", "status": "DIRECT", "prompt_tokens": 3,
                  "completion_tokens": 2, "total_tokens": 5, "cost_usd": 0.0, "latency_ms": 12.5})
    trace.served({"ref": "matrix/demo@champion", "model_name": "demo", "version": 3, "alias": "champion",
                  "model": "matrix-demo:v3", "provider": "ollama"})
    trace.finish(output_text="hello", output_tool_calls=[{"function": {"name": "f", "arguments": "{}"}}])
    trace.finish(output_text="twice")  # finishes once
    [pending] = captured
    span = build_span(pending, 100_000)
    assert span.model == "matrix-demo:v3" and span.provider == "ollama" and span.cost_usd == 0.0
    attrs = span.attributes
    assert attrs["matrix.gateway.requested_model"] == "matrix/demo@champion"
    assert attrs["matrix.gateway.served.version"] == 3 and attrs["matrix.gateway.served.alias"] == "champion"
    assert attrs["matrix.gateway.latency_ms"] == 12.5
    assert "matrix.cost_unknown_model" not in attrs
    assert span.output == "hello"
    [out] = span.output_messages
    assert out.role == "assistant" and out.tool_calls[0].name == "f"
