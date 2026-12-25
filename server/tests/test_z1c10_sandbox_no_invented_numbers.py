"""The `docker` and `fake` sandbox backends call no model: they never make up steps, tokens or cost (audit Z-05)."""

from __future__ import annotations

import subprocess

import pytest
from test_sandboxes_api import env  # noqa: F401 - fixture

import matrix_server.sandboxes.runner as runner_mod
from matrix_server.sandboxes.runner import run_sandbox_job
from matrix_server.storage.models import Dataset, DatasetItem, SandboxRun, SandboxTaskTranscript

RUNS = "/api/v1/sandboxes/runs"
STEP = {"tool_name": "bash", "tool_args": {"cmd": "echo hi"}}


@pytest.fixture
def docker_ok(monkeypatch):
    """A Docker that answers: each container prints the same line and exits 0."""
    monkeypatch.setenv("MATRIX_ENV", "test")
    monkeypatch.setattr(runner_mod, "is_docker_available", lambda *a, **k: True)
    calls: list[list[str]] = []

    def run_capped(cmd, **_):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout=b"hi\n", stderr=b"")

    monkeypatch.setattr(runner_mod, "run_capped", run_capped)
    return calls


def _post(env, **body):  # noqa: F811
    return env["client"].post(RUNS, headers=env["member_a"], json={"name": "r", "sync_exec": True, **body})


@pytest.mark.parametrize("backend", ["docker", "fake"])
@pytest.mark.parametrize(
    "solver",
    [
        {},
        {"name": "react", "model": "claude-3-5-sonnet"},
        {"name": "plan_and_solve", "steps": []},
        {"tasks": [{"task_key": "a", "prompt": "p", "test_cmd": "true"}]},
        {"tasks": [{"task_key": "a", "steps": [STEP]}, {"task_key": "b"}]},
    ],
)
def test_a_run_without_steps_is_refused(env, docker_ok, backend, solver):  # noqa: F811
    resp = _post(env, runner_backend=backend, solver_config=solver, scorer_config={"name": "regex", "pattern": "x"})
    assert resp.status_code == 422, resp.text
    assert "calls no model" in resp.json()["detail"] and "inspect" in resp.json()["detail"]
    assert docker_ok == []


def test_a_dataset_run_needs_the_steps_in_the_solver(env, docker_ok):  # noqa: F811
    with env["app"].state.session_factory() as s, s.begin():
        ds = Dataset(project_id=env["project_a"], name="d")
        s.add(ds)
        s.flush()
        s.add(DatasetItem(dataset_id=ds.id, project_id=env["project_a"], input={"task_key": "k", "prompt": "p"}))
        dataset_id = ds.id
    # Tasks of the request do not count: the run takes its tasks from the dataset.
    body = {"runner_backend": "docker", "dataset_id": dataset_id, "scorer_config": {"name": "regex", "pattern": "hi"}}
    assert _post(env, **body, solver_config={"tasks": [{"task_key": "a", "steps": [STEP]}]}).status_code == 422
    run = _post(env, **body, solver_config={"command": "echo hi"})
    assert run.status_code == 201, run.text
    assert run.json()["status"] == "completed" and run.json()["pass_rate"] == 1.0


def test_docker_steps_record_no_estimated_tokens_and_no_cost(env, docker_ok):  # noqa: F811
    run = _post(env, runner_backend="docker", solver_config={"model": "claude-3-5-sonnet", "steps": [STEP, STEP]},
                scorer_config={"name": "regex", "pattern": "hi"}).json()
    assert run["status"] == "completed" and run["simulated"] is False
    assert run["total_tokens"] == 0 and run["total_cost_usd"] == 0.0
    detail = env["client"].get(f"{RUNS}/{run['id']}/transcripts/task_1", headers=env["viewer_a"]).json()
    assert detail["input_tokens"] == 0 and detail["output_tokens"] == 0
    assert [s["tool_args"]["cmd"] for s in detail["steps"]] == ["echo hi", "echo hi"]


def test_the_command_is_the_only_step(env, docker_ok):  # noqa: F811
    run = _post(env, runner_backend="docker", solver_config={"command": "echo hi"},
                scorer_config={"name": "regex", "pattern": "hi"}).json()
    detail = env["client"].get(f"{RUNS}/{run['id']}/transcripts/task_1", headers=env["viewer_a"]).json()
    assert [s["tool_args"] for s in detail["steps"]] == [{"cmd": "echo hi"}]


def test_tokens_a_step_brings_are_kept_and_never_priced(env, docker_ok):  # noqa: F811
    steps = [
        {"tool_name": "bash", "tool_args": {"cmd": "a", "input_tokens": 100, "output_tokens": 7}},
        {"tool_name": "bash", "tool_args": {"cmd": "b", "input_tokens": "many", "output_tokens": -3}},
        {"tool_name": "bash", "tool_args": {"cmd": "c", "input_tokens": True, "output_tokens": 10**12}},
    ]
    run = _post(env, runner_backend="docker", solver_config={"steps": steps},
                scorer_config={"name": "regex", "pattern": "hi"}).json()
    assert run["status"] == "completed", run["error"]
    assert run["total_tokens"] == 107 and run["total_cost_usd"] == 0.0


def test_a_stored_run_without_steps_fails_and_says_why(env, docker_ok):  # noqa: F811
    """A row queued before this check: the worker refuses it too, instead of running a script of its own."""
    factory = env["app"].state.session_factory
    with factory() as s, s.begin():
        run = SandboxRun(project_id=env["project_a"], name="old", runner_backend="docker", status="queued",
                         solver_config={"name": "react", "model": "gpt-4o"}, scorer_config={}, sandbox_policy={},
                         simulated=False)
        s.add(run)
        s.flush()
        run_id = run.id
    run_sandbox_job(factory, run_id)
    with factory() as s:
        run = s.get(SandboxRun, run_id)
        assert run.status == "failed" and "has no steps" in run.error
        assert run.pass_rate is None and run.total_tokens == 0 and run.total_cost_usd == 0.0
        assert s.query(SandboxTaskTranscript).filter_by(sandbox_run_id=run_id).count() == 0
    assert docker_ok == []
