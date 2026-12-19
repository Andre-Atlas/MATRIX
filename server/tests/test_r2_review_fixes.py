"""R2 review fixes: a task the scorer could not evaluate is not a failure in the run's pass_rate."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from rbac_helpers import project_with_roles

import matrix_server.sandboxes.runner as sandbox_runner
from matrix_server.app import create_app
from matrix_server.artifacts import build_artifact_store
from matrix_server.config import Settings
from matrix_server.storage.models import SandboxRun


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("MATRIX_ENV", "test")
    application = create_app(
        Settings(
            database_url=f"sqlite:///{tmp_path}/r2review.db",
            span_store="memory",
            artifact_backend="local",
            artifact_local_dir=str(tmp_path / "artifacts"),
        )
    )
    factory = application.state.session_factory
    _pid, roles = project_with_roles(factory, "R2 review")
    yield {"app": application, "client": TestClient(application), "factory": factory, "member": roles["member"]}
    application.state.db_engine.dispose()


def _run(env, tasks) -> SandboxRun:
    resp = env["client"].post(
        "/api/v1/sandboxes/runs",
        headers=env["member"],
        json={
            "name": "r2-review",
            "runner_backend": "fake",
            "solver_config": {"tasks": tasks},
            "scorer_config": {"name": "file_exists"},
            "sync_exec": False,
        },
    )
    assert resp.status_code == 201, resp.text
    run_id = resp.json()["id"]
    sandbox_runner.run_sandbox_job(
        env["factory"], run_id, artifact_store=build_artifact_store(env["app"].state.settings)
    )
    with env["factory"]() as s:
        row = s.get(SandboxRun, run_id)
        s.expunge(row)
        return row


_STEPS = [{"tool_name": "file_edit", "tool_args": {"path": "output.json", "content": "{}"}}]


def test_a_task_the_scorer_could_not_evaluate_is_left_out_of_the_pass_rate(env):
    row = _run(env, [
        {"task_key": "a", "steps": _STEPS, "expected_files": ["output.json"]},
        {"task_key": "b", "steps": _STEPS},  # no expectation: status "error", nothing measured
    ])
    assert row.status == "completed"
    assert row.pass_rate == 1.0  # one evaluated task, one pass; never 0.5
    assert row.engine_info["evaluated_tasks"] == 1 and row.engine_info["errored_tasks"] == 1


def test_a_run_where_no_task_was_evaluated_has_no_pass_rate(env):
    row = _run(env, [{"task_key": "b", "steps": _STEPS}])
    assert row.pass_rate is None
    assert row.engine_info["evaluated_tasks"] == 0

