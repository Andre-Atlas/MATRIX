"""C6 adversarial review (AND-50): hostile containers, relay bodies, policy bypasses, regex bombs."""

# ruff: noqa: F811, RUF059  (fixtures are re-exported from test_sandboxes_inspect; unpacked results may be unused)

from __future__ import annotations

import json
import os
import threading
import time

import pytest
from rbac_helpers import project_with_roles
from test_sandboxes_inspect import (  # noqa: F401 - fixtures are re-exported on purpose
    FakeDocker,
    FakeProcess,
    _execute,
    _operator_env,
    _run_row,
    _tasks,
    answer_all,
    echo_relay,
    env,
)

from matrix_server.sandboxes.inspect_engine import ModelRelay
from matrix_server.storage.db import Base, init_db, make_engine, make_session_factory


def _hostile(*frames):
    """A container that reads the spec, then emits raw frames/bytes and a clean done."""

    def behaviour(c: FakeProcess) -> int:
        c.recv()
        for f in frames:
            c.send(f)
        return 0

    return behaviour


class _Boom:
    def request(self, *a, **k):  # pragma: no cover - must never be reached
        raise AssertionError("relay must refuse before calling the model")


def test_frame_nested_too_deep_is_a_protocol_error_not_a_crash(env):
    deep = b"[" * 400_000 + b"]" * 400_000 + b"\n"
    run_id = _run_row(env["factory"], env["project"])
    run, ts = _execute(env, run_id, FakeDocker(_hostile(deep)))
    assert run.status == "failed" and "internal error" not in (run.error or "")
    assert run.engine_info["protocol_errors"] == 1


def test_relay_body_nested_too_deep_is_refused():
    relay = ModelRelay(model="m", base_url="http://x", project_id="p", session_factory=None,
                       max_calls=5, client=_Boom())
    status, _ = relay.handle("POST", "/v1/chat/completions", "[" * 500_000)
    assert status == 400 and relay.calls == 0


def test_huge_int_in_score_or_metrics_does_not_crash(env):
    big = 10**400
    frame = {"t": "sample", "id": "t1", "score": {"value": big}, "usage": {}, "total_time": big}
    done = {"t": "done", "status": "success", "inspect_version": "0.3.293", "metrics": {"a": big, "b": 1.0}}
    run_id = _run_row(env["factory"], env["project"])
    run, ts = _execute(env, run_id, FakeDocker(_hostile(frame, done)), tasks=_tasks(1))
    assert run.status == "completed", run.error
    assert ts[0].score == 0.0 and run.engine_info["metrics"] == {"b": 1.0}


def _run_with_deadline(fn, seconds):
    """Run `fn` in a thread; fail (instead of hanging the suite) if it is still stuck."""
    box: dict = {}

    def target():
        try:
            box["result"] = fn()
        except BaseException as exc:  # noqa: BLE001
            box["error"] = exc

    t = threading.Thread(target=target, daemon=True)
    t0 = time.monotonic()
    t.start()
    t.join(seconds)
    assert not t.is_alive(), f"still blocked after {seconds}s (deadline/cancel not honoured)"
    if "error" in box:
        raise box["error"]
    return box["result"], time.monotonic() - t0


# --- the server must never block on a container that stopped reading its stdin -------------------


def test_container_that_never_reads_stdin_still_times_out(env):
    def deaf(c: FakeProcess) -> int:
        time.sleep(60)
        return 0

    big = [type(_tasks(1)[0])(task_key="t1", prompt="x" * 400_000, scorer_target="1")]
    run_id = _run_row(env["factory"], env["project"], sandbox_policy={"timeout_seconds": 1})
    docker = FakeDocker(deaf)
    (run, ts), took = _run_with_deadline(
        lambda: _execute(env, run_id, docker, tasks=big, sandbox_policy={"timeout_seconds": 1}), 20
    )
    assert run.status == "failed" and "timed out" in run.error and took < 15
    assert len(docker.removed) == 1


def test_container_that_stops_reading_answers_still_times_out(env):
    def stops_reading(c: FakeProcess) -> int:
        c.recv()
        c.send({"t": "req", "id": 1, "method": "POST", "path": "/v1/chat/completions",
                "body": json.dumps({"model": "qwen2.5:0.5b", "messages": []})})
        time.sleep(60)
        return 0

    def big_relay(m, p, b):
        return 200, json.dumps({"x": "y" * 900_000})

    run_id = _run_row(env["factory"], env["project"], sandbox_policy={"timeout_seconds": 1})
    docker = FakeDocker(stops_reading)
    (run, _), took = _run_with_deadline(
        lambda: _execute(env, run_id, docker, relay=big_relay, sandbox_policy={"timeout_seconds": 1}), 20
    )
    assert run.status == "failed" and "timed out" in run.error and took < 15


def test_slow_model_call_does_not_postpone_the_timeout(env):
    def asks(c: FakeProcess) -> int:
        c.recv()
        c.send({"t": "req", "id": 1, "method": "POST", "path": "/v1/chat/completions", "body": "{}"})
        time.sleep(60)
        return 0

    def slow_relay(m, p, b):
        time.sleep(8)
        return 200, "{}"

    run_id = _run_row(env["factory"], env["project"], sandbox_policy={"timeout_seconds": 1})
    docker = FakeDocker(asks)
    (run, _), took = _run_with_deadline(
        lambda: _execute(env, run_id, docker, relay=slow_relay, sandbox_policy={"timeout_seconds": 1}), 30
    )
    assert run.status == "failed" and "timed out" in run.error
    assert took < 5, f"timeout overshot by a slow model call ({took:.1f}s)"


def test_slow_model_call_does_not_postpone_cancellation(env):
    def asks(c: FakeProcess) -> int:
        c.recv()
        c.send({"t": "req", "id": 1, "method": "POST", "path": "/v1/chat/completions", "body": "{}"})
        time.sleep(60)
        return 0

    def slow_relay(m, p, b):
        time.sleep(8)
        return 200, "{}"

    from matrix_server.storage.models import SandboxRun

    run_id = _run_row(env["factory"], env["project"])

    def cancel_soon():
        time.sleep(0.5)
        with env["factory"]() as s, s.begin():
            s.get(SandboxRun, run_id).status = "cancelled"

    threading.Thread(target=cancel_soon, daemon=True).start()
    (run, _), took = _run_with_deadline(
        lambda: _execute(env, run_id, FakeDocker(asks), relay=slow_relay), 30
    )
    assert run.status == "cancelled" and took < 5, f"cancel waited for the model call ({took:.1f}s)"


# --- text from the container/model must be storable (Postgres refuses NUL; UTF-8 refuses surrogates) --

PG_URL = os.environ.get("MATRIX_TEST_DATABASE_URL")


@pytest.fixture
def pg_env():
    if not PG_URL:
        pytest.skip("MATRIX_TEST_DATABASE_URL not set")
    eng = make_engine(PG_URL)
    Base.metadata.drop_all(eng)
    init_db(eng)
    factory = make_session_factory(eng)
    project, roles = project_with_roles(factory, "PgInspect")
    yield {"factory": factory, "project": project, "roles": roles}
    Base.metadata.drop_all(eng)
    eng.dispose()


@pytest.mark.parametrize("poison", ["a\x00b", "a\ud800b"], ids=["nul", "lone-surrogate"])
def test_nul_and_surrogates_from_the_container_do_not_lose_the_run(pg_env, poison):
    def poisoned(c: FakeProcess) -> int:
        spec = c.recv()
        for s in spec["samples"]:
            c.send(json.dumps({
                "t": "sample", "id": s["id"], "completion": poison, "error": poison,
                "messages": [{"role": "assistant", "content": poison}],
                "score": {"value": 0.0, "answer": poison, "explanation": poison},
            }, ensure_ascii=True).encode() + b"\n")
        c.send(json.dumps({"t": "done", "status": "error", "error": poison, "inspect_version": poison,
                           "metrics": {poison: 1.0}}).encode() + b"\n")
        c.log(poison)
        return 1

    run_id = _run_row(pg_env["factory"], pg_env["project"])
    run, ts = _execute(pg_env, run_id, FakeDocker(poisoned), tasks=_tasks(1))
    assert run.status == "failed" and "internal error" not in (run.error or "")
    assert len(ts) == 1 and "\x00" not in (ts[0].error or "")
