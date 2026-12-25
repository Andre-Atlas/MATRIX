"""L4: Inspect AI sandbox engine, policy limits and the ReDoS guard (ADR-016, AND-50).

Unit tests drive `execute_inspect_run` / `run_inspect_container` with a fake Docker client that
speaks the stdio protocol of `inspect_entry.py`. The `docker`-marked tests at the end run the real
image under the hardened flags (and, with Ollama up, a real Inspect evaluation of qwen2.5:0.5b).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from rbac_helpers import project_with_roles
from sqlalchemy import select

import matrix_server.sandboxes.inspect_engine as engine_mod
from matrix_server.app import create_app
from matrix_server.config import Settings
from matrix_server.egress import EgressError
from matrix_server.sandboxes.inspect_engine import (
    DEFAULT_INSPECT_IMAGE,
    ModelRelay,
    build_inspect_run_args,
    execute_inspect_run,
    resolve_inspect_policy,
    validate_inspect_config,
)
from matrix_server.sandboxes.runner import (
    MAX_REGEX_PATTERN_CHARS,
    FakeSandbox,
    SandboxPolicyError,
    SandboxTask,
    evaluate_scorer,
    is_docker_available,
    run_sandbox_job,
    safe_regex_search,
    validate_sandbox_policy,
    validate_scorer_config,
)
from matrix_server.storage.models import AuditLog, SandboxRun, SandboxTaskTranscript
from matrix_server.workers.context import JobContext, JobLost, current_job

REPO = Path(__file__).resolve().parents[2]
IMAGES = f"python:3.12-slim,{DEFAULT_INSPECT_IMAGE}"
REDOS_PATTERN = r"(a|aa)+$"  # `regex` defuses (a+)+ but not this one
REDOS_INPUT = "a" * 40 + "!"


@pytest.fixture(autouse=True)
def _operator_env(monkeypatch):
    monkeypatch.setenv("MATRIX_SANDBOX_IMAGES", IMAGES)
    monkeypatch.delenv("MATRIX_SANDBOX_INSPECT_IMAGE", raising=False)
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", "http://127.0.0.1:11434")
    monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", "http://127.0.0.1:11434")
    monkeypatch.setenv("MATRIX_LOCAL_CHAT_MODEL", "qwen2.5:0.5b")


@pytest.fixture
def env(tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path}/inspect.db",
        span_store="memory",
        artifact_backend="local",
        artifact_local_dir=str(tmp_path / "artifacts"),
    )
    app = create_app(settings)
    factory = app.state.session_factory
    project, roles = project_with_roles(factory, "Inspect")
    return {"app": app, "client": TestClient(app), "factory": factory, "project": project, "roles": roles}


# ---------------------------------------------------------------------------------------------------
# Fake Docker: a "container" thread speaking the inspect_entry protocol over real pipes
# ---------------------------------------------------------------------------------------------------


class FakeProcess:
    def __init__(self, behaviour, argv):
        self.argv = argv
        in_r, in_w = os.pipe()
        out_r, out_w = os.pipe()
        err_r, err_w = os.pipe()
        self.stdin = os.fdopen(in_w, "wb", buffering=0)
        self.stdout = os.fdopen(out_r, "rb")
        self.stderr = os.fdopen(err_r, "rb")
        self._c_in = os.fdopen(in_r, "rb")
        self._c_out = os.fdopen(out_w, "wb", buffering=0)
        self._c_err = os.fdopen(err_w, "wb", buffering=0)
        self.returncode: int | None = None
        self._reading = False
        self.killed = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(behaviour,), daemon=True)
        self._thread.start()

    # container side
    def send(self, frame: dict[str, Any] | bytes) -> None:
        if self.killed.is_set():
            raise BrokenPipeError
        data = frame if isinstance(frame, bytes) else json.dumps(frame).encode() + b"\n"
        self._c_out.write(data)

    def recv(self) -> dict[str, Any] | None:
        self._reading = True
        try:
            line = self._c_in.readline()
        finally:
            self._reading = False
        return json.loads(line) if line else None

    def log(self, text: str) -> None:
        self._c_err.write(text.encode())

    def _run(self, behaviour):
        code = 0
        try:
            code = behaviour(self)
        except Exception:  # noqa: BLE001 - the fake container "dies" (stdin closed, pipe broken)
            code = 137
        finally:
            for f in (self._c_out, self._c_err):
                try:
                    f.close()
                except OSError:
                    pass
            if self.returncode is None:
                self.returncode = code

    # host side (subprocess.Popen-like)
    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if self.killed.is_set():  # like Popen: a killed process is reaped at once
            return self.returncode
        self._thread.join(timeout)
        if self._thread.is_alive():
            raise subprocess.TimeoutExpired("docker", timeout)
        return self.returncode

    def kill(self):
        self.killed.set()
        self.returncode = -9
        # A dead process closes its pipe ends. Closing a buffered reader that another thread is blocked
        # in deadlocks, so a container blocked in recv() is woken by closing the host's write end instead.
        ends = [self._c_out, self._c_err, self.stdin if self._reading else self._c_in]
        for f in ends:
            try:
                f.close()
            except OSError:
                pass


class FakeDocker:
    def __init__(self, behaviour=None, *, available=True, image_id="sha256:fake"):
        self.behaviour = behaviour or answer_all
        self._available = available
        self._image_id = image_id
        self.started: list[FakeProcess] = []
        self.removed: list[str] = []

    def available(self):
        return self._available

    def image_id(self, image):
        return self._image_id

    def start(self, argv):
        proc = FakeProcess(self.behaviour, argv)
        self.started.append(proc)
        return proc

    def remove(self, name):
        self.removed.append(name)


def answer_all(c: FakeProcess) -> int:
    """Well-behaved container: one relayed model call per sample, correct when target is in it."""
    spec = c.recv()
    assert spec and spec["t"] == "spec"
    for i, s in enumerate(spec["samples"], start=1):
        c.send({"t": "req", "id": i, "method": "POST", "path": "/v1/chat/completions",
                "body": json.dumps({"model": spec["model"], "messages": [{"role": "user", "content": s["input"]}]})})
        res = c.recv()
        completion = json.loads(res["body"])["choices"][0]["message"]["content"]
        ok = s["target"] in completion
        c.send({
            "t": "sample", "id": s["id"], "epoch": 1, "input": s["input"], "target": s["target"],
            "completion": completion,
            "messages": [{"role": "user", "content": s["input"]}, {"role": "assistant", "content": completion}],
            "score": {"value": 1.0 if ok else 0.0, "raw": "C" if ok else "I", "answer": completion},
            "usage": {"input_tokens": 10, "output_tokens": 2, "total_tokens": 12},
            "error": None, "limit": None, "total_time": 0.5,
        })
    c.send({"t": "done", "inspect_version": "0.3.293", "status": "success", "error": None,
            "metrics": {"includes/accuracy": 1.0}, "samples": len(spec["samples"])})
    return 0


def echo_relay(method, path, body):
    payload = json.loads(body)
    content = "the answer is " + payload["messages"][-1]["content"].split("=")[-1].strip()
    return 200, json.dumps({"choices": [{"message": {"role": "assistant", "content": content}}]})


def _run_row(factory, project, backend="inspect", **kw) -> str:
    with factory() as s, s.begin():
        run = SandboxRun(
            project_id=project, name="r", runner_backend=backend, status="queued",
            solver_config=kw.pop("solver_config", {}), scorer_config=kw.pop("scorer_config", {}),
            sandbox_policy=kw.pop("sandbox_policy", {}), simulated=False,
        )
        s.add(run)
        s.flush()
        return run.id


def _tasks(n=2):
    return [SandboxTask(task_key=f"t{i}", prompt=f"x={i}", scorer_target=str(i)) for i in range(1, n + 1)]


def _execute(env, run_id, docker, tasks=None, relay=echo_relay, **kw):
    execute_inspect_run(
        env["factory"], run_id, project_id=env["project"], tasks=tasks or _tasks(),
        solver_config=kw.get("solver_config", {}), scorer_config=kw.get("scorer_config", {}),
        sandbox_policy=kw.get("sandbox_policy", {}), docker=docker, relay=relay,
    )
    with env["factory"]() as s:
        run = s.get(SandboxRun, run_id)
        ts = s.scalars(select(SandboxTaskTranscript).where(SandboxTaskTranscript.sandbox_run_id == run_id)).all()
        s.expunge_all()
        return run, ts


# ---------------------------------------------------------------------------------------------------
# Container arguments
# ---------------------------------------------------------------------------------------------------


def test_inspect_run_args_are_hardened_and_mount_free(monkeypatch):
    monkeypatch.setenv("MATRIX_SECRET_PROBE", "leak-me")
    resolved = resolve_inspect_policy({})
    argv = build_inspect_run_args(resolved, "matrix-sbx-r1-inspect-abcd", "r1")
    def flag(f: str) -> str:
        return argv[argv.index(f) + 1]

    assert argv[:4] == ["docker", "run", "-i", "--rm"]
    assert flag("--network") == "none" and "--read-only" in argv and flag("--user") == "65534:65534"
    assert flag("--cap-drop") == "ALL" and flag("--security-opt") == "no-new-privileges:true"
    assert flag("--pull") == "never" and flag("--ipc") == "none" and "--init" in argv
    assert flag("--memory") == "1g" and flag("--memory-swap") == "1g"
    assert flag("--pids-limit") == "128" and flag("--cpus") == "1"
    assert flag("--tmpfs") == "/tmp:rw,noexec,nosuid,size=256m"
    assert "-v" not in argv and "--mount" not in argv and "--volume" not in argv and "--privileged" not in argv
    envs = [argv[i + 1] for i, a in enumerate(argv) if a == "-e"]
    assert all(e.split("=", 1)[0] in {"HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME",
                                      "PYTHONDONTWRITEBYTECODE"} for e in envs)
    assert "leak-me" not in " ".join(argv)
    image_idx = argv.index(DEFAULT_INSPECT_IMAGE)
    assert argv[image_idx + 1:image_idx + 4] == ["python", "-I", "-c"]
    assert "def main()" in argv[-1]


def test_inspect_image_must_be_allowlisted(monkeypatch):
    monkeypatch.setenv("MATRIX_SANDBOX_IMAGES", "python:3.12-slim")
    with pytest.raises(SandboxPolicyError, match="allowlist"):
        resolve_inspect_policy({})
    monkeypatch.setenv("MATRIX_SANDBOX_IMAGES", IMAGES)
    with pytest.raises(SandboxPolicyError, match="allowlist"):
        resolve_inspect_policy({"image": "evil/inspect:latest"})


# ---------------------------------------------------------------------------------------------------
# execute_inspect_run with a fake Docker
# ---------------------------------------------------------------------------------------------------


def test_inspect_run_persists_real_frames_only(env):
    run_id = _run_row(env["factory"], env["project"])
    docker = FakeDocker()
    run, ts = _execute(env, run_id, docker)
    assert run.status == "completed" and run.error is None
    assert run.simulated is False and run.total_cost_usd == 0.0
    assert (run.total_tasks, run.passed_tasks, run.pass_rate) == (2, 2, 1.0)
    assert run.total_tokens == 24
    info = run.engine_info
    assert info["executed"] is True and info["inspect_version"] == "0.3.293" and info["exit_code"] == 0
    assert info["model"] == "qwen2.5:0.5b" and info["metrics"] == {"includes/accuracy": 1.0}
    assert {t.task_key for t in ts} == {"t1", "t2"}
    t1 = next(t for t in ts if t.task_key == "t1")
    assert t1.simulated is False and t1.status == "passed" and t1.score == 1.0
    assert t1.scorer_details["engine"] == "inspect" and t1.scorer_details["completion"] == "the answer is 1"
    assert [s["role"] for s in t1.steps] == ["user", "assistant"]
    # the container was always removed by name
    assert docker.removed == [docker.started[0].argv[docker.started[0].argv.index("--name") + 1]]


def test_docker_unavailable_is_sandbox_unavailable_without_results(env):
    run_id = _run_row(env["factory"], env["project"])
    docker = FakeDocker(available=False)
    run, ts = _execute(env, run_id, docker)
    assert run.status == "sandbox_unavailable" and "Docker daemon is not available" in run.error
    assert ts == [] and run.total_tasks == 0 and run.pass_rate is None
    assert run.engine_info["executed"] is False and docker.started == []


def test_missing_image_is_sandbox_unavailable(env):
    run_id = _run_row(env["factory"], env["project"])
    docker = FakeDocker(image_id=None)
    run, ts = _execute(env, run_id, docker)
    assert run.status == "sandbox_unavailable" and "make sandbox-image" in run.error
    assert ts == [] and docker.started == []


def test_local_model_not_configured_fails_without_starting(env, monkeypatch):
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", "")
    run_id = _run_row(env["factory"], env["project"])
    docker = FakeDocker()
    run, _ = _execute(env, run_id, docker, relay=None)
    assert run.status == "failed" and "MATRIX_LOCAL_MODEL_ENDPOINTS" in run.error
    assert docker.started == []


def test_container_crash_without_done_never_fakes_success(env):
    def crash(c):
        c.recv()
        c.log("Traceback: boom\n")
        return 1

    run_id = _run_row(env["factory"], env["project"])
    run, ts = _execute(env, run_id, FakeDocker(crash))
    assert run.status == "failed" and "without a result (exit code 1)" in run.error and "boom" in run.error
    assert ts == [] and run.engine_info["executed"] is False and run.pass_rate is None


def test_partial_samples_mark_run_failed(env):
    def one_then_die(c):
        spec = c.recv()
        s = spec["samples"][0]
        c.send({"t": "sample", "id": s["id"], "score": {"value": 1.0}, "usage": {}, "messages": []})
        return 1

    run_id = _run_row(env["factory"], env["project"])
    run, ts = _execute(env, run_id, FakeDocker(one_then_die))
    assert run.status == "failed" and [t.task_key for t in ts] == ["t1"]
    assert run.engine_info["executed"] is True


def test_untrusted_frames_are_validated(env):
    def hostile(c):
        c.recv()
        c.send(b"not json\n")
        c.send({"t": "sample", "id": "unknown-task", "score": {"value": 1.0}})
        c.send({"t": "sample", "id": "t1", "score": {"value": 7.5}, "usage": {"input_tokens": -4}})
        c.send({"t": "sample", "id": "t1", "score": {"value": 1.0}})  # duplicate
        c.send({"t": "sample", "id": "t2", "score": {"value": float("nan")}, "error": "x" * 9000})
        c.send({"t": "what"})
        c.send({"t": "done", "inspect_version": "0.3.293", "status": "success", "metrics": {"a": "NaN"}})
        return 0

    run_id = _run_row(env["factory"], env["project"])
    run, ts = _execute(env, run_id, FakeDocker(hostile))
    by_key = {t.task_key: t for t in ts}
    assert set(by_key) == {"t1", "t2"}
    # Z1-L7: a score outside [0, 1] is a scorer error, not a failed answer
    assert by_key["t1"].score == 0.0 and by_key["t1"].input_tokens == 0 and by_key["t1"].status == "error"
    assert by_key["t1"].scorer_details["invalid_score"] is True and "invalid score" in by_key["t1"].error
    assert by_key["t2"].status == "error" and len(by_key["t2"].error) == 2000
    assert run.engine_info["protocol_errors"] == 4 and run.engine_info["metrics"] == {}


@pytest.mark.parametrize("bad", [None, float("nan"), float("inf"), -0.5, 1.5, "1.0", True])
def test_invalid_score_is_an_error_outside_the_pass_rate(env, bad):
    """Z1-L7: missing/NaN/out-of-range score -> `error` with its reason, not counted as reprovação."""

    def one_bad(c):
        spec = c.recv()
        first, second = spec["samples"]
        score = {} if bad is None else {"value": bad}
        c.send({"t": "sample", "id": first["id"], "score": score, "usage": {}, "messages": []})
        c.send({"t": "sample", "id": second["id"], "score": {"value": 1.0}, "usage": {}, "messages": []})
        c.send({"t": "done", "inspect_version": "0.3.293", "status": "success"})
        return 0

    run_id = _run_row(env["factory"], env["project"])
    run, ts = _execute(env, run_id, FakeDocker(one_bad))
    by_key = {t.task_key: t for t in ts}
    bad_t = by_key["t1"]
    assert bad_t.status == "error" and bad_t.error.startswith("Inspect scorer returned an invalid score")
    assert "incorrect" not in bad_t.error
    assert bad_t.scorer_details["invalid_score"] is True and bad_t.scorer_details["value"] is None
    assert by_key["t2"].status == "passed" and by_key["t2"].scorer_details["invalid_score"] is False
    assert run.status == "completed" and (run.total_tasks, run.passed_tasks) == (2, 1)
    assert run.pass_rate == 1.0  # 1 passed / 1 validly scored sample
    assert run.engine_info["invalid_scores"] == 1


def test_all_invalid_scores_leave_no_pass_rate(env):
    def all_bad(c):
        spec = c.recv()
        for s in spec["samples"]:
            c.send({"t": "sample", "id": s["id"], "score": {"value": float("nan")}})
        c.send({"t": "done", "inspect_version": "0.3.293", "status": "success"})
        return 0

    run_id = _run_row(env["factory"], env["project"])
    run, ts = _execute(env, run_id, FakeDocker(all_bad))
    assert {t.status for t in ts} == {"error"} and run.passed_tasks == 0
    assert run.pass_rate is None and run.engine_info["invalid_scores"] == 2


def test_sample_error_is_not_an_invalid_score():
    """Z1 do ciclo 5: a sample with `error` has no score, but that is a model error, not a scorer error."""
    transcript, _ = engine_mod._transcript_from_frame(
        {"id": "t1", "score": {}, "error": "ModelTimeout"}, project_id="p", run_id="r", scorer="match"
    )
    assert transcript.status == "error" and transcript.error == "ModelTimeout"
    assert transcript.scorer_details["invalid_score"] is False


def test_model_errors_stay_in_the_pass_rate_denominator(env):
    """Z1 do ciclo 5: 9 model errors and 1 correct answer is a 10% pass rate, not 100%."""

    def nine_errors(c):
        spec = c.recv()
        first, *rest = spec["samples"]
        c.send({"t": "sample", "id": first["id"], "score": {"value": 1.0}, "usage": {}, "messages": []})
        for s in rest:
            c.send({"t": "sample", "id": s["id"], "score": {}, "error": "ModelTimeout", "usage": {}})
        c.send({"t": "done", "inspect_version": "0.3.293", "status": "success"})
        return 0

    run_id = _run_row(env["factory"], env["project"])
    run, ts = _execute(env, run_id, FakeDocker(nine_errors), tasks=_tasks(10))
    assert sorted(t.status for t in ts) == ["error"] * 9 + ["passed"]
    assert run.status == "completed" and (run.total_tasks, run.passed_tasks) == (10, 1)
    assert run.pass_rate == pytest.approx(0.1)
    assert "invalid_scores" not in run.engine_info


def test_oversized_frame_is_dropped_and_flagged(env, monkeypatch):
    monkeypatch.setattr(engine_mod, "MAX_FRAME_BYTES", 4096)

    def huge(c):
        spec = c.recv()
        c.send({"t": "sample", "id": "t1", "completion": "y" * 50_000, "score": {"value": 1.0}})
        for s in spec["samples"]:
            c.send({"t": "sample", "id": s["id"], "score": {"value": 1.0}})
        c.send({"t": "done", "inspect_version": "0.3.293", "status": "success"})
        return 0

    run_id = _run_row(env["factory"], env["project"])
    run, ts = _execute(env, run_id, FakeDocker(huge))
    assert run.engine_info["truncated"] is True and run.status == "completed" and len(ts) == 2


def test_transcript_cap_stops_storing(env, monkeypatch):
    monkeypatch.setattr(engine_mod, "MAX_TRANSCRIPT_BYTES", 300)

    def chatty(c):
        spec = c.recv()
        for s in spec["samples"]:
            c.send({"t": "sample", "id": s["id"], "completion": "z" * 200, "score": {"value": 1.0}})
        c.send({"t": "done", "inspect_version": "0.3.293", "status": "success"})
        return 0

    run_id = _run_row(env["factory"], env["project"])
    run, ts = _execute(env, run_id, FakeDocker(chatty))
    assert len(ts) == 1 and run.status == "failed" and "size cap" in run.error


def test_timeout_kills_and_removes_container(env):
    def hang(c):
        c.recv()
        c.killed.wait(30)
        return 0

    run_id = _run_row(env["factory"], env["project"], sandbox_policy={"timeout_seconds": 1})
    docker = FakeDocker(hang)
    t0 = time.monotonic()
    run, ts = _execute(env, run_id, docker, sandbox_policy={"timeout_seconds": 1})
    assert time.monotonic() - t0 < 10
    assert run.status == "failed" and "timed out after 1s" in run.error and ts == []
    assert docker.started[0].killed.is_set() and len(docker.removed) == 1
    assert run.engine_info["timed_out"] is True


def test_cancellation_kills_container_and_keeps_cancelled(env):
    run_id = _run_row(env["factory"], env["project"])

    def cancel_then_hang(c):
        c.recv()
        with env["factory"]() as s, s.begin():
            s.get(SandboxRun, run_id).status = "cancelled"
        c.killed.wait(30)
        return 0

    docker = FakeDocker(cancel_then_hang)
    run, _ = _execute(env, run_id, docker)
    assert run.status == "cancelled" and run.engine_info["cancelled"] is True
    assert docker.started[0].killed.is_set() and len(docker.removed) == 1


def test_lost_lease_kills_container_and_raises(env):
    def hang(c):
        c.recv()
        c.killed.wait(30)
        return 0

    run_id = _run_row(env["factory"], env["project"])
    docker = FakeDocker(hang)
    ctx = JobContext(job_id="j", worker_id="w")
    ctx.lost.set()
    token = current_job.set(ctx)
    try:
        with pytest.raises(JobLost):
            _execute(env, run_id, docker)
    finally:
        current_job.reset(token)
    assert docker.started[0].killed.is_set() and len(docker.removed) == 1


def test_container_removed_even_if_relay_raises(env):
    def boom_relay(*_):
        raise RuntimeError("relay exploded")

    run_id = _run_row(env["factory"], env["project"])
    docker = FakeDocker()
    with pytest.raises(RuntimeError, match="relay exploded"):
        _execute(env, run_id, docker, relay=boom_relay)
    assert len(docker.removed) == 1 and docker.started[0].poll() is not None


def test_worker_marks_run_failed_on_unexpected_error(env, monkeypatch):
    docker = FakeDocker()
    monkeypatch.setattr(engine_mod, "CliDockerClient", lambda: docker)

    def boom(self, method, path, body):
        raise RuntimeError("secret detail must not leak")

    monkeypatch.setattr(ModelRelay, "handle", boom)
    run_id = _run_row(
        env["factory"], env["project"], solver_config={"tasks": [{"task_key": "k", "prompt": "x=1"}]}
    )
    run_sandbox_job(env["factory"], run_id)
    with env["factory"]() as s:
        run = s.get(SandboxRun, run_id)
        assert run.status == "failed" and run.error == "internal error: RuntimeError"
    assert len(docker.removed) == 1


def test_relay_answers_are_written_back(env):
    seen = []

    def relay(method, path, body):
        seen.append((method, path))
        return 403, '{"error": {"message": "nope"}}'

    def ask(c):
        spec = c.recv()
        c.send({"t": "req", "id": 9, "method": "POST", "path": "/api/pull", "body": "{}"})
        res = c.recv()
        assert res == {"t": "res", "id": 9, "status": 403, "body": '{"error": {"message": "nope"}}'}
        for s in spec["samples"]:
            c.send({"t": "sample", "id": s["id"], "score": {"value": 0.0}})
        c.send({"t": "done", "inspect_version": "0.3.293", "status": "success"})
        return 0

    run_id = _run_row(env["factory"], env["project"])
    run, _ = _execute(env, run_id, FakeDocker(ask), relay=relay)
    assert seen == [("POST", "/api/pull")] and run.status == "completed" and run.pass_rate == 0.0


def test_inspect_input_validation_before_any_container(env):
    docker = FakeDocker()
    run_id = _run_row(env["factory"], env["project"])
    run, _ = _execute(env, run_id, docker, tasks=[SandboxTask(task_key="t1", prompt="  ")])
    assert run.status == "failed" and "no prompt" in run.error
    run_id = _run_row(env["factory"], env["project"])
    run, _ = _execute(env, run_id, docker, tasks=[SandboxTask("a", "p"), SandboxTask("a", "q")])
    assert run.status == "failed" and "unique" in run.error
    assert docker.started == []


def test_worker_path_dispatches_inspect_backend(env, monkeypatch):
    docker = FakeDocker()
    monkeypatch.setattr(engine_mod, "CliDockerClient", lambda: docker)
    real_init = ModelRelay.__init__

    def init(self, **kw):
        real_init(self, **kw, client=FakeModelClient())

    monkeypatch.setattr(ModelRelay, "__init__", init)
    run_id = _run_row(
        env["factory"], env["project"],
        solver_config={"tasks": [{"task_key": "k1", "prompt": "x=7", "expected_output": "7"}]},
    )
    run_sandbox_job(env["factory"], run_id)
    with env["factory"]() as s:
        run = s.get(SandboxRun, run_id)
        assert run.status == "completed" and run.passed_tasks == 1 and run.engine_info["model_calls"] == 1


# ---------------------------------------------------------------------------------------------------
# Model relay
# ---------------------------------------------------------------------------------------------------


class FakeResponse:
    def __init__(self, status=200, content=b'{"choices":[{"message":{"content":"the answer is 7"}}]}'):
        self.status_code = status
        self.content = content


class FakeModelClient:
    def __init__(self, error: EgressError | None = None):
        self.calls: list[tuple[str, str, bytes | None]] = []
        self.error = error

    def request(self, method, url, *, content=None, headers=None):
        self.calls.append((method, url, content))
        if self.error:
            raise self.error
        return FakeResponse()


def _relay(client=None, max_calls=5):
    return ModelRelay(
        model="qwen2.5:0.5b", base_url="http://127.0.0.1:11434", project_id="p",
        session_factory=None, max_calls=max_calls, client=client or FakeModelClient(),
    )


def _chat(**extra):
    return json.dumps({"model": "qwen2.5:0.5b", "messages": [{"role": "user", "content": "hi"}], **extra})


def test_model_relay_forwards_only_the_operator_chat_model():
    client = FakeModelClient()
    relay = _relay(client)
    assert relay.handle("POST", "/v1/chat/completions", _chat(max_tokens=16))[0] == 200
    assert relay.handle("GET", "/v1/models", "")[0] == 200
    assert [(m, u) for m, u, _ in client.calls] == [
        ("POST", "http://127.0.0.1:11434/v1/chat/completions"),
        ("GET", "http://127.0.0.1:11434/v1/models"),
    ]
    refused = [
        ("POST", "/api/pull", "{}"),
        ("POST", "/api/create", "{}"),
        ("DELETE", "/api/delete", "{}"),
        ("POST", "/v1/chat/completions?x=1", _chat()),
        ("POST", "//evil.example/v1/chat/completions", _chat()),
        ("POST", "/v1/embeddings", _chat()),
        ("GET", "/v1/chat/completions", ""),
        ("POST", "/v1/chat/completions", json.dumps({"model": "llama3:70b", "messages": []})),
        ("POST", "/v1/chat/completions", json.dumps({"model": "gpt-oss:20b-cloud", "messages": []})),
        ("POST", "/v1/chat/completions", _chat(stream=True)),
        ("POST", "/v1/chat/completions", _chat(n=3)),
        ("POST", "/v1/chat/completions", _chat(max_tokens=0)),
        ("POST", "/v1/chat/completions", _chat(max_tokens=10**6)),
        ("POST", "/v1/chat/completions", "not json"),
        ("POST", "/v1/chat/completions", "[1]"),
        ("POST", "/v1/chat/completions", "x" * (2 * 1024 * 1024)),
        (None, "/v1/models", ""),
    ]
    for method, path, body in refused:
        status, _ = relay.handle(method, path, body)
        assert 400 <= status < 500, (method, path)
    assert len(client.calls) == 2 and relay.refused == len(refused)


def test_model_relay_call_budget_and_egress_errors():
    relay = _relay(max_calls=2)
    assert relay.handle("POST", "/v1/chat/completions", _chat())[0] == 200
    assert relay.handle("POST", "/v1/chat/completions", _chat())[0] == 200
    status, body = relay.handle("POST", "/v1/chat/completions", _chat())
    assert status == 429 and "budget" in body
    failing = _relay(FakeModelClient(EgressError("public_address", "blocked")))
    status, body = failing.handle("POST", "/v1/chat/completions", _chat())
    assert status == 502 and "public_address" in body


def test_default_relay_uses_the_adr016_local_model_client(monkeypatch):
    built = {}

    def fake_client(**kw):
        built.update(kw)
        return FakeModelClient()

    monkeypatch.setattr(engine_mod, "local_model_client", fake_client)
    ModelRelay(model="m", base_url="http://127.0.0.1:11434", project_id="p", session_factory=None, max_calls=1)
    assert built["purpose"] == "model" and built["project_id"] == "p" and "settings" not in built


# ---------------------------------------------------------------------------------------------------
# Policy limits: null, zero, negative, oversized (MEDIUM, audit-final item 3)
# ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "policy",
    [
        {"task_timeout_seconds": None},
        {"max_steps": None},
        {"timeout_seconds": None},
        {"pids_limit": None},
        {"memory": None},
        {"cpus": None},
        {"max_steps": 0},
        {"max_steps": -1},
        {"max_steps": 101},
        {"max_steps": 2.5},
        {"max_steps": "5"},
        {"max_steps": True},
        {"task_timeout_seconds": 0},
        {"task_timeout_seconds": -5},
        {"task_timeout_seconds": 601},
        {"timeout_seconds": 0},
        {"timeout_seconds": 3601},
        {"pids_limit": 0},
        {"pids_limit": -1},
        {"pids_limit": 5000},
        {"cpus": 0},
        {"cpus": -1},
        {"cpus": 4.5},
        {"memory": "0m"},
        {"memory": "-1m"},
        {"memory": "1m"},
        {"memory": "9g"},
        {"memory": "99999999999g"},
        {"memory_mb": 0},
        {"memory_mb": 8193},
        {"memory": "512m", "memory_mb": 512},
        {"unknown_limit": 1},
    ],
)
def test_policy_rejects_null_zero_negative_and_oversized(policy):
    with pytest.raises(SandboxPolicyError):
        validate_sandbox_policy(policy)


def test_policy_defaults_and_memory_mb_alias():
    resolved = validate_sandbox_policy({})
    assert (resolved["pids_limit"], resolved["memory"], resolved["cpus"]) == (128, "512m", 1.0)
    assert resolved["max_steps"] is None and resolved["task_timeout_seconds"] is None
    assert validate_sandbox_policy({"memory_mb": 1024})["memory"] == "1024m"
    assert validate_sandbox_policy({"memory": "1G", "cpus": 2, "max_steps": 100})["memory"] == "1g"


def test_api_rejects_null_limits_with_422(env):
    client, member = env["client"], env["roles"]["member"]
    for policy in ({"task_timeout_seconds": None}, {"max_steps": None}, {"max_steps": 0}, {"cpus": -1}):
        for backend in ("docker", "inspect"):
            r = client.post("/api/v1/sandboxes/runs", headers=member,
                            json={"name": "n", "runner_backend": backend, "sandbox_policy": policy})
            assert r.status_code == 422, (policy, backend, r.text)
            assert "sandbox_policy" in r.json()["detail"]


def test_legacy_null_limits_in_stored_rows_use_server_defaults(env, monkeypatch):
    """Rows written before L4 may hold explicit nulls: the worker must not crash on them."""
    monkeypatch.setenv("MATRIX_ENV", "test")
    run_id = _run_row(env["factory"], env["project"], backend="fake", solver_config={"command": "true"},
                      sandbox_policy={"task_timeout_seconds": None, "max_steps": None})
    run_sandbox_job(env["factory"], run_id)
    with env["factory"]() as s:
        run = s.get(SandboxRun, run_id)
        assert run.status == "completed", run.error
        assert run.simulated is True


# ---------------------------------------------------------------------------------------------------
# ReDoS guard (MEDIUM, audit-final item 3)
# ---------------------------------------------------------------------------------------------------


def test_safe_regex_times_out_on_catastrophic_backtracking():
    t0 = time.monotonic()
    with pytest.raises(TimeoutError):
        safe_regex_search(REDOS_PATTERN, REDOS_INPUT, timeout=0.2)
    assert time.monotonic() - t0 < 5
    assert safe_regex_search(r"\bok\b", "it is ok") is True


def test_regex_scorer_fails_closed_on_redos(tmp_path, monkeypatch):
    monkeypatch.setenv("MATRIX_ENV", "test")
    monkeypatch.setattr("matrix_server.sandboxes.runner.REGEX_TIMEOUT_SECONDS", 0.2)
    sandbox = FakeSandbox(workdir=tmp_path / "w")
    steps = [{"stdout": REDOS_INPUT, "exit_code": 0}]
    t0 = time.monotonic()
    status, score, details, _, error = evaluate_scorer(
        sandbox, SandboxTask("t"), {"name": "regex", "pattern": REDOS_PATTERN}, steps
    )
    assert time.monotonic() - t0 < 5
    assert (status, score) == ("failed", 0.0) and details["timed_out"] is True and "ReDoS" in error


def test_regex_scorer_config_is_validated():
    assert validate_scorer_config({"name": "regex", "pattern": r"\d+"}) == "regex"
    for bad in ({"name": "regex"}, {"name": "regex", "pattern": ""}, {"name": "regex", "pattern": "("},
                {"name": "regex", "pattern": "a" * (MAX_REGEX_PATTERN_CHARS + 1)},
                {"name": "regex", "pattern": 5}):
        with pytest.raises(SandboxPolicyError):
            validate_scorer_config(bad)
    assert validate_scorer_config({"name": "regex", "pattern": "x"}, backend="inspect") == "regex"
    assert validate_scorer_config(None, backend="inspect") == "includes"
    with pytest.raises(SandboxPolicyError):
        validate_scorer_config({"name": "unit_test"}, backend="inspect")
    with pytest.raises(SandboxPolicyError):
        validate_scorer_config({"name": "includes"}, backend="docker")


def test_api_rejects_bad_regex_and_inspect_config(env):
    client, member = env["client"], env["roles"]["member"]
    cases = [
        {"runner_backend": "docker", "scorer_config": {"name": "regex", "pattern": "(unclosed"}},
        {"runner_backend": "inspect", "scorer_config": {"name": "regex"}},
        {"runner_backend": "inspect", "scorer_config": {"name": "file_exists"}},
        {"runner_backend": "inspect", "solver_config": {"model": "llama3:70b"}},
        {"runner_backend": "inspect", "solver_config": {"max_tokens": 0}},
        {"runner_backend": "inspect", "solver_config": {"max_tokens": None}},
        {"runner_backend": "inspect", "solver_config": {"temperature": 9}},
        {"runner_backend": "inspect", "sandbox_policy": {"image": "python:3.12-slim:evil"}},
    ]
    for extra in cases:
        r = client.post("/api/v1/sandboxes/runs", headers=member, json={"name": "n", **extra})
        assert r.status_code == 422, (extra, r.text)


def test_validate_inspect_config_defaults():
    cfg = validate_inspect_config({"model": "qwen2.5:0.5b", "max_tokens": 64}, {"name": "match"})
    assert cfg["model"] == "qwen2.5:0.5b" and cfg["scorer"]["name"] == "match"
    assert cfg["generate"] == {"max_tokens": 64, "temperature": 0.0, "seed": None}


def test_api_creates_queued_inspect_run_with_engine_info_field(env):
    r = env["client"].post(
        "/api/v1/sandboxes/runs", headers=env["roles"]["member"],
        json={"name": "insp", "runner_backend": "inspect",
              "solver_config": {"tasks": [{"task_key": "a", "prompt": "2+2?", "expected_output": "4"}]}},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["runner_backend"] == "inspect" and body["status"] == "queued"
    assert body["simulated"] is False and body["engine_info"] is None


# ---------------------------------------------------------------------------------------------------
# Real Docker (skip only with the exact reason "Docker daemon not available")
# ---------------------------------------------------------------------------------------------------


def _require_docker() -> None:
    if not is_docker_available():
        pytest.skip("Docker daemon not available")


def _require_ollama() -> None:
    from matrix_server.egress import local_llm_available

    if not local_llm_available(timeout=3.0):
        pytest.skip("Ollama not available")


def _docker(*args: str, timeout: float = 60) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout, check=False)


@pytest.fixture(scope="module")
def inspect_image_built():
    """The pinned Inspect image; built from deploy/sandbox-inspect if absent (a failed build fails)."""
    if not is_docker_available():
        pytest.skip("Docker daemon not available")
    if _docker("image", "inspect", DEFAULT_INSPECT_IMAGE).returncode != 0:
        cmd = ["build", "-t", DEFAULT_INSPECT_IMAGE, str(REPO / "deploy" / "sandbox-inspect")]
        ca = os.environ.get("SSL_CERT_FILE") or os.environ.get("REQUESTS_CA_BUNDLE")
        if ca and Path(ca).is_file():
            cmd[1:1] = ["--secret", f"id=ca,src={ca}"]
        build = _docker(*cmd, timeout=1200)
        assert build.returncode == 0, build.stderr[-2000:]
    return DEFAULT_INSPECT_IMAGE


def _no_containers_for(run_id: str, timeout: float = 15.0) -> bool:
    """Docker removes a `--rm` container in the background, so a stopped one can stay listed for a moment."""
    deadline = time.monotonic() + timeout
    while True:
        out = _docker("ps", "-a", "--filter", f"label=matrix.sandbox_run={run_id}", "--format", "{{.Names}}")
        if out.returncode == 0 and out.stdout.strip() == "":
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.2)


PROBE = r"""
import json, os, socket
res = {"uid": os.getuid(), "gid": os.getgid()}
res["ifaces"] = sorted(os.listdir("/sys/class/net"))
try:
    open("/etc/probe", "w"); res["etc_writable"] = True
except OSError:
    res["etc_writable"] = False
try:
    open("/usr/local/lib/python3.12/site-packages/inspect_ai/x", "w"); res["site_writable"] = True
except OSError:
    res["site_writable"] = False
res["tmp_writable"] = bool(open("/tmp/ok", "w").write("1"))
reach = {}
for host in ("172.17.0.1", "127.0.0.1", "1.1.1.1"):
    s = socket.socket(); s.settimeout(1.5)
    try:
        s.connect((host, 11434 if host != "1.1.1.1" else 443)); reach[host] = True
    except OSError:
        reach[host] = False
    finally:
        s.close()
res["reach"] = reach
res["secret"] = os.environ.get("MATRIX_SECRET_PROBE")
res["caps"] = [l.split()[1] for l in open("/proc/self/status") if l.startswith("CapEff")][0]
res["nnp"] = [l.split()[1] for l in open("/proc/self/status") if l.startswith("NoNewPrivs")][0]
print(json.dumps(res))
"""


@pytest.mark.docker
def test_live_inspect_container_containment(inspect_image_built, monkeypatch):
    """The exact argv of the Inspect engine, with a probe instead of the entry script."""
    _require_docker()
    monkeypatch.setenv("MATRIX_SECRET_PROBE", "leak-me")
    argv = build_inspect_run_args(resolve_inspect_policy({}), "matrix-sbx-probe-inspect-0001", "probe")
    argv[-1] = PROBE
    proc = subprocess.run(
        argv, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL, check=False
    )
    assert proc.returncode == 0, proc.stderr
    res = json.loads(proc.stdout.strip().splitlines()[-1])
    assert (res["uid"], res["gid"]) == (65534, 65534)
    # only loopback (OrbStack/LinuxKit may add inactive virtual interfaces such as tunl0/ip6tnl0)
    assert "lo" in res["ifaces"] and not any(i.startswith(("eth", "en", "wl")) for i in res["ifaces"])
    assert res["etc_writable"] is False and res["site_writable"] is False and res["tmp_writable"] is True
    assert res["reach"] == {"172.17.0.1": False, "127.0.0.1": False, "1.1.1.1": False}
    assert res["secret"] is None and int(res["caps"], 16) == 0 and res["nnp"] == "1"
    assert _no_containers_for("probe")


@pytest.mark.docker
def test_live_inspect_timeout_removes_container(env, inspect_image_built):
    _require_docker()
    run_id = _run_row(env["factory"], env["project"], sandbox_policy={"timeout_seconds": 2})

    def never(*_):  # never reached: Inspect alone takes longer than 2 s to import
        return 500, "{}"

    t0 = time.monotonic()
    run, ts = _execute(env, run_id, None, relay=never, sandbox_policy={"timeout_seconds": 2})
    assert time.monotonic() - t0 < 30
    assert run.status == "failed" and "timed out" in run.error and ts == []
    assert run.engine_info["timed_out"] is True
    assert _no_containers_for(run_id)


@pytest.mark.docker
def test_live_inspect_dead_daemon_is_sandbox_unavailable(env, tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKER_HOST", f"unix://{tmp_path / 'dead.sock'}")
    run_id = _run_row(env["factory"], env["project"])
    run, ts = _execute(env, run_id, None, relay=echo_relay)
    assert run.status == "sandbox_unavailable" and ts == [] and run.engine_info["executed"] is False


@pytest.mark.docker
def test_live_inspect_eval_with_ollama(env, inspect_image_built):
    """A real Inspect AI evaluation of qwen2.5:0.5b served by Ollama, through the API."""
    _require_docker()
    _require_ollama()
    tasks = [
        {"task_key": "add", "prompt": "What is 2+2? Reply with only the number.", "expected_output": "4"},
        {"task_key": "capital", "prompt": "What is the capital of France? Reply with one word.",
         "expected_output": "Paris"},
    ]
    r = env["client"].post(
        "/api/v1/sandboxes/runs", headers=env["roles"]["member"],
        json={"name": "live-inspect", "runner_backend": "inspect", "sync_exec": True,
              "solver_config": {"tasks": tasks, "max_tokens": 32, "seed": 7},
              "scorer_config": {"name": "includes"},
              "sandbox_policy": {"timeout_seconds": 600}},
    )
    assert r.status_code == 201, r.text
    run = r.json()
    assert run["status"] == "completed", run
    assert run["simulated"] is False and run["total_tasks"] == 2
    info = run["engine_info"]
    assert info["executed"] is True and info["inspect_version"] == "0.3.293" and info["exit_code"] == 0
    assert info["model"] == "qwen2.5:0.5b" and info["model_calls"] == 2 and info["model_calls_refused"] == 0
    assert info["image_id"].startswith("sha256:")
    detail = env["client"].get(
        f"/api/v1/sandboxes/runs/{run['id']}/transcripts/add", headers=env["roles"]["viewer"]
    ).json()
    assert detail["simulated"] is False and detail["input_tokens"] > 0 and detail["output_tokens"] > 0
    assert detail["scorer_details"]["engine"] == "inspect" and detail["scorer_details"]["completion"]
    assert [s["role"] for s in detail["steps"]][-1] == "assistant"
    with env["factory"]() as s:
        audits = s.scalars(select(AuditLog).where(AuditLog.action == "egress.request")).all()
        local = [a for a in audits if (a.detail or {}).get("local") is True and a.detail.get("purpose") == "model"]
        assert len(local) == 2 and all(a.detail.get("status") == 200 for a in local)
    assert _no_containers_for(run["id"])
    # I1 (AND-123): the real transcript is also a trace: root agent, one LLM span per model call, the scorer.
    trace_id = detail["trace_id"]
    assert trace_id and trace_id == detail["scorer_details"]["trace_id"]
    _summary, spans = env["app"].state.span_store.get_trace(env["project"], trace_id)
    root = next(s for s in spans if s.parent_span_id is None)
    llm = [s for s in spans if s.kind == "LLM"]
    assert root.kind == "AGENT" and root.attributes["matrix.sandbox.run_id"] == run["id"]
    assert root.input and root.output and not root.attributes.get("matrix.simulated")
    assert len(llm) == 1 and llm[0].model == "qwen2.5:0.5b" and llm[0].provider == "ollama"
    assert llm[0].input_tokens > 0 and llm[0].output_tokens > 0 and llm[0].duration_ms > 0
    assert llm[0].start_time >= root.start_time and llm[0].end_time <= root.end_time
    assert [s for s in spans if s.kind == "EVALUATOR"]


@pytest.mark.docker
def test_live_parallel_runs_leave_no_orphans(env, inspect_image_built):
    _require_docker()
    ids = [_run_row(env["factory"], env["project"], sandbox_policy={"timeout_seconds": 3}) for _ in range(3)]
    errors: dict[str, BaseException] = {}
    finished: dict[str, str] = {}

    def go(rid: str) -> None:  # T-18: an exception in a thread no longer vanishes with the thread
        try:
            run, _ts = _execute(env, rid, None, relay=echo_relay, sandbox_policy={"timeout_seconds": 3})
            finished[rid] = run.status
        except BaseException as exc:  # noqa: BLE001 - reported below
            errors[rid] = exc

    threads = [threading.Thread(target=go, args=(rid,)) for rid in ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join(120)
    assert not any(t.is_alive() for t in threads), "a parallel run never finished"
    assert errors == {}
    assert sorted(finished) == sorted(ids)
    with env["factory"]() as s:  # every run reached an end state, none was left queued or running
        final = {rid: (s.get(SandboxRun, rid).status, s.get(SandboxRun, rid).error) for rid in ids}
    for rid, (status, error) in final.items():
        assert status in ("completed", "failed", "cancelled") and status == finished[rid], (rid, status, error)
        assert "internal error" not in (error or ""), (rid, error)
    assert all(_no_containers_for(rid) for rid in ids)
    assert shutil.which("docker")
