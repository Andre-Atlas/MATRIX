"""I1 (ciclo 10, AND-123): the transcript of a sandbox sample is recorded as a MATRIX trace.

Frames are the shape `inspect_entry.py` emits (messages, usage and, new in I1, `events` with wall-clock times). The
real container is exercised by the `docker`-marked test in `test_sandboxes_inspect.py`.
"""

from __future__ import annotations

import time
from typing import Any

import pytest
from fastapi.testclient import TestClient
from rbac_helpers import project_with_roles
from sqlalchemy import select
from test_sandboxes_inspect import FakeDocker, FakeProcess, _run_row, echo_relay

from matrix_server.app import create_app
from matrix_server.config import Settings
from matrix_server.domain.spans import SpanKind
from matrix_server.sandboxes.inspect_engine import execute_inspect_run
from matrix_server.sandboxes.runner import SandboxTask, run_sandbox_job
from matrix_server.sandboxes.tracing import build_sample_spans, record_sample_trace
from matrix_server.storage.models import SandboxRun, SandboxTaskTranscript
from matrix_server.storage.spans import MemorySpanStore

CPF = "123.456.789-09"


@pytest.fixture(autouse=True)
def _operator_env(monkeypatch):
    monkeypatch.setenv("MATRIX_SANDBOX_IMAGES", "python:3.12-slim,matrix-sandbox-inspect:0.3.293")
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", "http://127.0.0.1:11434")
    monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", "http://127.0.0.1:11434")
    monkeypatch.setenv("MATRIX_LOCAL_CHAT_MODEL", "qwen2.5:0.5b")


@pytest.fixture
def env(tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path}/trace.db",
        span_store="memory",
        artifact_backend="local",
        artifact_local_dir=str(tmp_path / "artifacts"),
    )
    app = create_app(settings)
    factory = app.state.session_factory
    project, roles = project_with_roles(factory, "Trace")
    other, other_roles = project_with_roles(factory, "Other")
    return {
        "app": app, "client": TestClient(app), "factory": factory, "project": project, "roles": roles,
        "other": other, "other_roles": other_roles, "store": app.state.span_store,
    }


def _root(spans):
    (root,) = [s for s in spans if s.parent_span_id is None]
    return root


def _events(t0: float) -> list[dict[str, Any]]:
    return [
        {"t": "model", "start": t0, "end": t0 + 0.4, "model": "qwen2.5:0.5b", "input_tokens": 10,
         "output_tokens": 5, "output": "let me look", "tool_calls": [{"name": "bash", "arguments": '{"cmd": "ls"}'}],
         "error": None},
        {"t": "tool", "start": t0 + 0.4, "end": t0 + 0.5, "function": "bash", "arguments": '{"cmd": "ls"}',
         "result": f"a.txt (owner {CPF})", "error": None},
        {"t": "model", "start": t0 + 0.5, "end": t0 + 0.9, "model": "qwen2.5:0.5b", "input_tokens": 20,
         "output_tokens": 2, "output": "the answer is 1", "tool_calls": [], "error": None},
    ]


def _frame(sample_id: str, target: str, *, events: list[dict[str, Any]] | None, total_time: float = 1.0):
    completion = f"the answer is {target}"
    frame = {
        "t": "sample", "id": sample_id, "epoch": 1, "input": f"x={target}", "target": target,
        "completion": completion,
        "messages": [{"role": "user", "content": f"x={target}"}, {"role": "assistant", "content": completion}],
        "score": {"value": 1.0, "raw": "C", "answer": completion, "explanation": "includes the target"},
        "usage": {"input_tokens": 30, "output_tokens": 7, "total_tokens": 37},
        "error": None, "limit": None, "total_time": total_time,
    }
    if events is not None:
        frame["events"] = events
    return frame


def _container(frames_for):
    def behaviour(c: FakeProcess) -> int:
        spec = c.recv()
        for i, s in enumerate(spec["samples"], start=1):
            c.send({"t": "req", "id": i, "method": "POST", "path": "/v1/chat/completions",
                    "body": '{"model": "m", "messages": [{"role": "user", "content": "q"}]}'})
            c.recv()
            c.send(frames_for(s))
        c.send({"t": "done", "inspect_version": "0.3.293", "status": "success", "error": None,
                "metrics": {}, "samples": len(spec["samples"])})
        return 0

    return behaviour


def _execute(env, run_id, docker, store, tasks, **kw):
    execute_inspect_run(
        env["factory"], run_id, project_id=env["project"], tasks=tasks, solver_config={}, scorer_config={},
        sandbox_policy={}, docker=docker, relay=echo_relay, span_store=store, **kw,
    )
    with env["factory"]() as s:
        run = s.get(SandboxRun, run_id)
        ts = s.scalars(select(SandboxTaskTranscript).where(SandboxTaskTranscript.sandbox_run_id == run_id)).all()
        s.expunge_all()
        return run, ts


def _tasks(n=1):
    return [SandboxTask(task_key=f"t{i}", prompt=f"x={i}", scorer_target=str(i)) for i in range(1, n + 1)]


def test_inspect_transcript_becomes_a_span_tree(env):
    t0 = time.time() - 5
    docker = FakeDocker(_container(lambda s: _frame(s["id"], s["target"], events=_events(t0))))
    run_id = _run_row(env["factory"], env["project"])
    run, ts = _execute(env, run_id, docker, env["store"], _tasks())
    assert run.status == "completed"
    (t,) = ts
    trace_id = t.scorer_details["trace_id"]
    summary, spans = env["store"].get_trace(env["project"], trace_id)
    by_kind = {k: [s for s in spans if s.kind == k] for k in SpanKind}
    root = _root(spans)
    assert root.parent_span_id is None and root.kind == SpanKind.AGENT and root.name == "sandbox.sample t1"
    assert root.status == "ok" and root.input == "x=1" and root.output == "the answer is 1"
    assert root.attributes["matrix.sandbox.run_id"] == run_id and root.attributes["matrix.sandbox.score"] == 1.0
    llms = sorted(by_kind[SpanKind.LLM], key=lambda s: s.start_time)
    assert [(s.model, s.provider, s.input_tokens, s.output_tokens) for s in llms] == [
        ("qwen2.5:0.5b", "ollama", 10, 5), ("qwen2.5:0.5b", "ollama", 20, 2)
    ]
    assert llms[0].output_messages[0].tool_calls[0].name == "bash"
    assert all(s.parent_span_id == root.span_id and s.cost_usd == 0.0 for s in spans if s is not root)
    assert all("matrix.unknown_model" not in s.attributes and not s.attributes.get("matrix.simulated") for s in spans)
    (tool,) = by_kind[SpanKind.TOOL]
    assert tool.tool is not None and tool.tool.name == "bash"
    assert CPF not in (tool.output or "") and "redacted" in (tool.output or "").lower()
    (ev,) = by_kind[SpanKind.EVALUATOR]
    assert ev.attributes["matrix.sandbox.score"] == 1.0 and ev.start_time >= llms[-1].end_time
    # times: model call, tool call, model call in order, inside the root
    assert llms[0].end_time <= tool.start_time <= tool.end_time <= llms[1].start_time
    assert root.start_time <= llms[0].start_time and root.end_time >= ev.end_time
    # tokens of the transcript = tokens of the LLM spans (no double count on the root)
    assert summary.input_tokens == 30 and summary.output_tokens == 7


def test_trace_is_isolated_by_project_and_linked_from_the_api(env):
    docker = FakeDocker(_container(lambda s: _frame(s["id"], s["target"], events=_events(time.time() - 3))))
    run_id = _run_row(env["factory"], env["project"])
    _run, (t,) = _execute(env, run_id, docker, env["store"], _tasks())
    trace_id = t.scorer_details["trace_id"]
    assert env["store"].get_trace(env["other"], trace_id) is None
    client = env["client"]
    listing = client.get(f"/api/v1/sandboxes/runs/{run_id}/transcripts", headers=env["roles"]["viewer"]).json()
    detail = client.get(f"/api/v1/sandboxes/runs/{run_id}/transcripts/t1", headers=env["roles"]["viewer"]).json()
    assert listing[0]["trace_id"] == trace_id and detail["trace_id"] == trace_id


def test_failing_span_store_never_breaks_the_run(env):
    class Broken(MemorySpanStore):
        def insert(self, spans):
            raise RuntimeError("clickhouse down")

    docker = FakeDocker(_container(lambda s: _frame(s["id"], s["target"], events=_events(time.time() - 3))))
    run_id = _run_row(env["factory"], env["project"])
    run, (t,) = _execute(env, run_id, docker, Broken(), _tasks())
    assert run.status == "completed" and run.pass_rate == 1.0 and t.status == "passed"
    assert "trace_id" not in t.scorer_details


def test_no_span_store_keeps_the_previous_behaviour(env):
    docker = FakeDocker(_container(lambda s: _frame(s["id"], s["target"], events=None)))
    run_id = _run_row(env["factory"], env["project"])
    run, (t,) = _execute(env, run_id, docker, None, _tasks())
    assert run.status == "completed" and "trace_id" not in t.scorer_details


def test_frame_without_events_gets_one_llm_span_from_the_messages(env):
    docker = FakeDocker(_container(lambda s: _frame(s["id"], s["target"], events=None)))
    run_id = _run_row(env["factory"], env["project"])
    _run, (t,) = _execute(env, run_id, docker, env["store"], _tasks())
    _summary, spans = env["store"].get_trace(env["project"], t.scorer_details["trace_id"])
    llm = [s for s in spans if s.kind == SpanKind.LLM]
    assert len(llm) == 1 and llm[0].input_tokens == 30 and llm[0].provider == "ollama"
    assert [m.role for m in llm[0].input_messages] == ["user"] and [m.role for m in llm[0].output_messages] == ["assistant"]


def test_hostile_events_are_bounded_and_do_not_break(env):
    events = _events(time.time() - 3) + [
        {"t": "tool", "start": "x", "end": None, "function": 5},  # no usable time: skipped
        {"t": "model", "start": time.time(), "end": None, "output": "y" * 50_000, "input_tokens": "many"},
        "not a dict",
    ]
    docker = FakeDocker(_container(lambda s: _frame(s["id"], s["target"], events=events)))
    run_id = _run_row(env["factory"], env["project"])
    run, (t,) = _execute(env, run_id, docker, env["store"], _tasks())
    assert run.status == "completed"
    _summary, spans = env["store"].get_trace(env["project"], t.scorer_details["trace_id"])
    assert max(len(s.output or "") for s in spans) <= 16_000


def test_failed_sample_marks_the_root_and_keeps_the_score(env):
    def frame(s):
        f = _frame(s["id"], s["target"], events=_events(time.time() - 3))
        f["score"] = {"value": 0.0, "raw": "I", "answer": "no", "explanation": "wrong"}
        f["error"] = "model refused"
        return f

    run_id = _run_row(env["factory"], env["project"])
    _run, (t,) = _execute(env, run_id, FakeDocker(_container(frame)), env["store"], _tasks())
    assert t.status == "error"
    _summary, spans = env["store"].get_trace(env["project"], t.scorer_details["trace_id"])
    root = _root(spans)
    assert root.status == "error" and root.status_message == "model refused"
    assert root.attributes["matrix.sandbox.status"] == "error"


def test_fake_backend_trace_is_labeled_simulated(env, monkeypatch):
    monkeypatch.setenv("MATRIX_ENV", "test")
    steps = [
        {"tool_name": "bash", "tool_args": {"cmd": "echo hi"}, "thought": "say hi"},
        {"tool_name": "file_edit", "tool_args": {"path": "a.py", "content": "x = 1\n"}},
    ]
    run_id = _run_row(
        env["factory"], env["project"], backend="fake",
        solver_config={"tasks": [{"task_key": "k", "prompt": "p", "steps": steps}]},
        scorer_config={"name": "file_exists", "files": ["a.py"]},
    )
    run_sandbox_job(env["factory"], run_id, span_store=env["store"])
    with env["factory"]() as s:
        (t,) = s.scalars(select(SandboxTaskTranscript).where(SandboxTaskTranscript.sandbox_run_id == run_id)).all()
        s.expunge_all()
    assert t.simulated is True
    _summary, spans = env["store"].get_trace(env["project"], t.scorer_details["trace_id"])
    root = _root(spans)
    assert root.name == "sandbox.sample k (simulated)" and root.attributes["matrix.simulated"] is True
    assert root.provider == "simulated"
    tools = sorted((s for s in spans if s.kind == SpanKind.TOOL), key=lambda s: s.attributes["matrix.sandbox.step"])
    assert [s.tool.name for s in tools] == ["bash", "file_edit"]
    assert tools[0].end_time <= tools[1].start_time
    assert all(s.attributes["matrix.simulated"] is True for s in spans)


def test_run_through_the_api_links_the_trace(env, monkeypatch):
    monkeypatch.setenv("MATRIX_ENV", "test")
    r = env["client"].post(
        "/api/v1/sandboxes/runs", headers=env["roles"]["member"],
        json={"name": "api", "runner_backend": "fake", "sync_exec": True,
              "solver_config": {"steps": [{"tool_name": "bash", "tool_args": {"cmd": "echo hi"}}]},
              "scorer_config": {"name": "file_exists", "files": []}},
    )
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]
    (row,) = env["client"].get(f"/api/v1/sandboxes/runs/{run_id}/transcripts", headers=env["roles"]["viewer"]).json()
    assert row["trace_id"]
    assert env["store"].get_trace(env["project"], row["trace_id"]) is not None
    assert env["store"].get_trace(env["other"], row["trace_id"]) is None


def test_build_sample_spans_is_pure_and_total():
    trace_id, spans = build_sample_spans(
        project_id="p", run_id="r", backend="docker", task_key="k", status="failed", simulated=False, score=0.0,
        scorer_details={}, steps=[{"tool_name": "bash", "exit_code": 2, "stderr": "boom", "duration_ms": 12}],
        events=None, duration_ms=12.0, input_tokens=1, output_tokens=1, error="x", model=None, max_chars=1000,
    )
    assert spans[0].trace_id == trace_id and spans[0].kind == SpanKind.AGENT and spans[0].status == "ok"  # root first
    (tool,) = [s for s in spans if s.kind == SpanKind.TOOL]
    assert tool.status == "error" and "exit code 2" in (tool.status_message or "")
    assert record_sample_trace(None, None, project_id="p") is None
