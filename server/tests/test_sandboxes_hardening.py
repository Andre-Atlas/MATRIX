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


# --- scorer regex: compiling is as dangerous as matching (the server compiles to validate) ----------

REGEX_BOMBS = [
    r"(?:(?:a{500}){500}){500}",
    r"(?:(?:(?:a{200}){200}){200}){200}",
    r"((a{100}){100}){100}",
    r"(?:a{1000}){1000}",
    r"(?:\p{L}{255}){255}",
]


@pytest.mark.parametrize("pattern", REGEX_BOMBS)
def test_regex_compile_bomb_is_refused_without_compiling(pattern):
    """Run in a child with a memory cap: before the fix the compile alone exhausted memory (or time)."""
    import subprocess
    import sys

    code = (
        "import resource, sys, time\n"
        # macOS refuses to lower RLIMIT_AS; there the time bound and the child timeout are the guard.
        "try:\n"
        "    resource.setrlimit(resource.RLIMIT_AS, (2 * 1024**3, 2 * 1024**3))\n"
        "except (ValueError, OSError):\n"
        "    if sys.platform != 'darwin':\n"
        "        raise\n"
        "from matrix_server.sandboxes.runner import SandboxPolicyError, validate_regex_pattern\n"
        "t = time.monotonic()\n"
        "try:\n"
        "    validate_regex_pattern(sys.argv[1])\n"
        "except SandboxPolicyError:\n"
        "    print('refused', time.monotonic() - t < 1.0)\n"
    )
    out = subprocess.run(
        [sys.executable, "-I", "-c", code, pattern], check=False, capture_output=True, text=True, timeout=60
    )
    assert out.stdout.strip() == "refused True", (out.stdout, out.stderr[-300:])


@pytest.mark.parametrize("pattern", [
    r"\d{4}-\d{2}-\d{2}", r"(?i)^answer:\s*(\w+)$", r"(?:\w+\s){1,100}", r"[a-z]{1,64}@[a-z]{2,10}\.com",
    r"(?<=x)\d+", r"\p{L}{3,5}", r"\{3\}\[a{9999}\]",
])
def test_regex_estimate_accepts_ordinary_patterns(pattern):
    from matrix_server.sandboxes.runner import validate_regex_pattern

    assert validate_regex_pattern(pattern) == pattern


def test_memory_with_trailing_newline_is_refused():
    from matrix_server.sandboxes.runner import SandboxPolicyError, validate_sandbox_policy

    for bad in ("1g\n", "1g\r", "1g\x00", "1g "):
        with pytest.raises(SandboxPolicyError):
            validate_sandbox_policy({"memory": bad})


# --- a container must not turn the relay into a memory or CPU sink ---------------------------------


def test_request_flood_is_cut_off_and_fails_the_run(env):
    calls = []

    def flood(c: FakeProcess) -> int:
        c.recv()
        for i in range(1, 2000):
            c.send({"t": "req", "id": i, "method": "GET", "path": "/v1/models", "body": ""})
        time.sleep(30)
        return 0

    def counting_relay(m, p, b):
        calls.append(1)
        return 200, "{}"

    run_id = _run_row(env["factory"], env["project"])
    (run, _), took = _run_with_deadline(lambda: _execute(env, run_id, FakeDocker(flood), relay=counting_relay), 30)
    assert run.status == "failed" and "flood" in run.error, run.error
    assert run.engine_info["flooded"] is True and took < 15
    assert len(calls) < 200


def test_request_ids_that_are_not_small_scalars_get_no_answer(env):
    seen = []

    def sneaky(c: FakeProcess) -> int:
        c.recv()
        c.send({"t": "req", "id": "x" * 1_000_000, "method": "GET", "path": "/v1/models", "body": ""})
        c.send({"t": "req", "id": {"a": [1] * 1000}, "method": "GET", "path": "/v1/models", "body": ""})
        c.send({"t": "req", "id": 7, "method": "GET", "path": "/v1/models", "body": ""})
        seen.append(c.recv())
        return 0

    run_id = _run_row(env["factory"], env["project"])
    run, _ = _execute(env, run_id, FakeDocker(sneaky), relay=lambda m, p, b: (200, "{}"))
    assert seen and seen[0]["id"] == 7  # the first answer on the wire is for the only valid id
    assert run.engine_info["protocol_errors"] >= 2


def test_spec_larger_than_the_container_accepts_fails_before_starting(env):
    big = [type(_tasks(1)[0])(task_key=f"t{i}", prompt="x" * 150_000, scorer_target="1") for i in range(30)]
    run_id = _run_row(env["factory"], env["project"])
    docker = FakeDocker()
    run, ts = _execute(env, run_id, docker, tasks=big)
    assert run.status == "failed" and "too large" in run.error and not docker.started and ts == []


def test_cloud_models_are_never_accepted(monkeypatch):
    from matrix_server.sandboxes.inspect_engine import validate_inspect_config
    from matrix_server.sandboxes.runner import SandboxPolicyError

    for name in ("gpt-oss:120b-cloud", "qwen3-coder:480b-cloud", "kimi-k2:cloud", "x-cloud", "Llama:CLOUD"):
        monkeypatch.setenv("MATRIX_LOCAL_CHAT_MODEL", name)
        with pytest.raises(SandboxPolicyError, match="cloud"):
            validate_inspect_config({}, {})
    monkeypatch.setenv("MATRIX_LOCAL_CHAT_MODEL", "qwen2.5:0.5b")
    assert validate_inspect_config({}, {})["model"] == "qwen2.5:0.5b"


# --- host disk: the daemon must not keep a copy of what the container prints -----------------------


def test_every_sandbox_container_runs_without_a_daemon_log():
    from matrix_server.sandboxes.inspect_engine import build_inspect_run_args, resolve_inspect_policy
    from matrix_server.sandboxes.runner import build_docker_run_args

    argv = build_inspect_run_args(resolve_inspect_policy({}), "matrix-sbx-x-inspect-0001", "x")
    assert argv[argv.index("--log-driver") + 1] == "none"
    argv = build_docker_run_args(None, "/tmp/w", {}, container_name="matrix-sbx-x", run_id="x")
    assert argv[argv.index("--log-driver") + 1] == "none"


# --- real Docker: orphan protection and containment of what the daemon would otherwise keep ---------

import shutil
import subprocess
import uuid

from test_sandboxes_inspect import _require_docker, inspect_image_built  # noqa: F401

from matrix_server.sandboxes.inspect_engine import (
    DEFAULT_INSPECT_IMAGE,
    CliDockerClient,
    build_inspect_run_args,
    resolve_inspect_policy,
    run_inspect_container,
)


def _docker_out(*args: str) -> str:
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=30, check=False).stdout.strip()


def _hung_spec(**extra) -> dict:
    # a sample whose model call is never answered: Inspect waits for the relay for minutes
    return {"t": "spec", "name": "c6", "model": "qwen2.5:0.5b", "samples": [{"id": "a", "input": "x", "target": "y"}],
            "scorer": {"name": "includes"}, "system_message": None, "generate": {"max_tokens": 8, "temperature": 0.0},
            "limits": {"time_limit": 600, "message_limit": 4}, "model_call_timeout": 120, **extra}


@pytest.mark.docker
def test_live_container_exits_by_itself_when_the_server_never_comes_back(inspect_image_built):
    """Watchdog: with the server gone nobody kills the container; it must stop on its own clock."""
    _require_docker()
    name = f"matrix-sbx-c6wd-inspect-{uuid.uuid4().hex[:8]}"
    argv = build_inspect_run_args(resolve_inspect_policy({}), name, "c6wd")
    t0 = time.monotonic()
    try:
        outcome = run_inspect_container(
            docker=CliDockerClient(), argv=argv, container_name=name, spec=_hung_spec(watchdog_seconds=6),
            relay=lambda m, p, b: (time.sleep(120) or (500, "{}")), timeout_seconds=90, is_cancelled=lambda: False,
        )
    finally:
        _docker_out("rm", "-f", name)
    assert outcome.exit_code == 124 and not outcome.timed_out, (outcome.exit_code, outcome.timed_out)
    assert time.monotonic() - t0 < 60


@pytest.mark.docker
def test_live_container_exits_when_stdin_closes_without_a_kill(inspect_image_built):
    """The `docker run` client dying closes stdin; the orphan must notice and exit (no kill by name)."""
    _require_docker()
    name = f"matrix-sbx-c6eof-inspect-{uuid.uuid4().hex[:8]}"
    argv = build_inspect_run_args(resolve_inspect_policy({}), name, "c6eof")
    argv.remove("--rm")  # keep the exited container visible to `docker inspect`
    proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        proc.stdin.write(json.dumps(_hung_spec()).encode() + b"\n")
        proc.stdin.flush()
        time.sleep(5)
        assert _docker_out("inspect", "-f", "{{.State.Running}}", name) == "true"
        proc.stdin.close()
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and _docker_out("inspect", "-f", "{{.State.Running}}", name) == "true":
            time.sleep(0.5)
        assert _docker_out("inspect", "-f", "{{.State.Running}} {{.State.ExitCode}}", name) == "false 125"
    finally:
        proc.kill()
        _docker_out("rm", "-f", name)


@pytest.mark.docker
def test_live_chatty_container_leaves_no_daemon_log(inspect_image_built):
    _require_docker()
    name = f"matrix-sbx-c6log-inspect-{uuid.uuid4().hex[:8]}"
    argv = build_inspect_run_args(resolve_inspect_policy({}), name, "c6log")
    argv.remove("--rm")
    argv[-1] = "import sys; sys.stderr.write('x' * 20_000_000); print('done')"
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL, check=False)
        assert proc.returncode == 0 and "done" in proc.stdout and len(proc.stderr) == 20_000_000
        assert _docker_out("inspect", "-f", "{{.HostConfig.LogConfig.Type}} [{{.LogPath}}]", name) == "none []"
    finally:
        _docker_out("rm", "-f", name)
    assert shutil.which("docker") and DEFAULT_INSPECT_IMAGE


# --- numbers in solver_config / sandbox_policy: huge ints are not floats -----------------------------


@pytest.mark.parametrize("key", ["max_tokens", "temperature", "seed"])
def test_api_huge_integer_in_solver_config_is_422_not_500(env, key):
    body = f'{{"name": "n", "runner_backend": "inspect", "solver_config": {{"{key}": {10**400}}}}}'
    r = env["client"].post(
        "/api/v1/sandboxes/runs", headers={**env["roles"]["member"], "content-type": "application/json"},
        content=body,
    )
    assert r.status_code == 422, (r.status_code, r.text[:200])


@pytest.mark.parametrize("key", ["timeout_seconds", "task_timeout_seconds", "cpus", "pids_limit", "max_steps", "memory_mb"])
@pytest.mark.parametrize("backend", ["inspect", "docker"])
def test_api_huge_integer_in_sandbox_policy_is_422_not_500(env, key, backend):
    body = f'{{"name": "n", "runner_backend": "{backend}", "sandbox_policy": {{"{key}": {10**400}}}}}'
    r = env["client"].post(
        "/api/v1/sandboxes/runs", headers={**env["roles"]["member"], "content-type": "application/json"},
        content=body,
    )
    assert r.status_code == 422, (r.status_code, r.text[:200])


# --- shape of solver_config.tasks: a 500 here, or a poisoned row the worker chokes on --------------


@pytest.mark.parametrize("backend", ["inspect", "docker"])
@pytest.mark.parametrize("tasks", [
    "abc", 5, ["x"], [None], [[1]], [{"task_key": "a", "initial_files": 5}],
    [{"task_key": "a", "initial_files": ["x"]}], [{"task_key": "a", "prompt": 7}], [{"task_key": 5}],
    [{"task_key": "a", "prompt": "p", "env": "x"}], {"a": 1},
])
def test_api_malformed_tasks_are_422_or_400_never_500(env, backend, tasks):
    r = env["client"].post(
        "/api/v1/sandboxes/runs", headers=env["roles"]["member"],
        json={"name": "n", "runner_backend": backend, "solver_config": {"tasks": tasks}},
    )
    assert r.status_code in (400, 422), (r.status_code, r.text[:200])
