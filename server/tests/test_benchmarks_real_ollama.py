"""Real benchmark engines against the real local Ollama (L3, ADR-016). Marker `engines`.

Skipped with an explicit reason when the local model server (or the optional `lm-eval` extra) is not
there; `make verify-local` brings Ollama up. Numbers are tiny-sample numbers of a 0.5B model: they
prove that the real engines ran, not how good the model is.
"""

from __future__ import annotations

import importlib.util
import os

import pytest
from fastapi.testclient import TestClient
from rbac_helpers import project_with_roles

from matrix_server import egress
from matrix_server.app import create_app
from matrix_server.benchmarks import local_engine
from matrix_server.config import Settings
from matrix_server.workers import runner as worker_runner

pytestmark = pytest.mark.engines

DEFAULT_URL = "http://127.0.0.1:11434"


@pytest.fixture
def ollama(monkeypatch):
    url = os.environ.get("MATRIX_LOCAL_LLM_URL") or DEFAULT_URL
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", os.environ.get("MATRIX_LOCAL_MODEL_ENDPOINTS") or url)
    monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", url)
    if not egress.local_llm_available(timeout=3.0):
        pytest.skip("Ollama not available")
    return url


@pytest.fixture
def env(tmp_path, ollama):
    app = create_app(
        Settings(
            database_url=f"sqlite:///{tmp_path}/real_ollama.db",
            span_store="memory",
            artifact_backend="local",
            artifact_local_dir=str(tmp_path / "artifacts"),
        )
    )
    _, roles = project_with_roles(app.state.session_factory, "Project A")
    return {"client": TestClient(app), "factory": app.state.session_factory, "member": roles["member"]}


def _require_model(vision: bool) -> str:
    status = local_engine.engine_status(vision=vision)
    if not status["available"]:
        print(f"Ollama model not available: {status['reason']}")
        pytest.skip("Ollama model not available")
    return status["approved_models"][0]


def test_lm_eval_runs_for_real_on_ollama_through_the_worker(env):
    if importlib.util.find_spec("lm_eval") is None:
        pytest.skip("lm-eval is not installed (uv sync --extra engines)")
    model = _require_model(vision=False)
    import matrix_server.workers.handlers  # noqa: F401  (registers the benchmark.run handler)

    resp = env["client"].post(
        "/api/v1/benchmarks/runs",
        headers=env["member"],
        json={
            "name": "real gsm8k mini",
            "suite": "lm_eval",
            "tasks": ["gsm8k"],
            "runner_backend": "lm_eval",
            "target_model": model,
            "runner_config": {"limit": 2, "max_tokens": 48, "require_real": True, "timeout_seconds": 240},
        },
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["status"] == "queued"
    assert worker_runner.run_once(env["factory"], "w-real")
    run = env["client"].get(f"/api/v1/benchmarks/runs/{resp.json()['id']}", headers=env["member"]).json()
    assert run["status"] == "completed", run["error"]
    assert run["simulated"] is False and run["simulated_reason"] is None
    (task,) = run["task_results"]
    assert task["simulated"] is False and task["sample_count"] == 2
    assert 0.0 <= task["primary_score"] <= 1.0 and task["primary_metric"] == "exact_match"
    assert task["details"]["engine"] == "lm-eval" and task["details"]["model"] == model
    # T-15: the measurement itself, not just the score's range: every answer came back filled in.
    assert task["details"]["empty_answers"] == 0 and task["details"]["samples"] == 2
    assert task["details"]["examples"] and all(e["response"].strip() for e in task["details"]["examples"])
    assert task["latency_ms_p50"] > 0
    assert run["progress"]["tasks_done"] == 1


def test_vision_adapter_runs_for_real_on_moondream(env):
    model = _require_model(vision=True)
    resp = env["client"].post(
        "/api/v1/benchmarks/runs",
        headers=env["member"],
        json={
            "name": "real pope mini",
            "suite": "vlmevalkit",
            "tasks": ["pope"],
            "runner_backend": "vlmeval",
            "eval_mode": "multimodal",
            "target_model": model,
            "runner_config": {"limit": 1, "require_real": True, "timeout_seconds": 280, "max_seconds": 600},
            "sync_exec": True,
        },
    )
    assert resp.status_code == 201, resp.text
    run = resp.json()
    assert run["status"] == "completed", run["error"]
    assert run["simulated"] is False and run["simulated_reason"] is None
    (task,) = run["task_results"]
    assert task["simulated"] is False and task["sample_count"] == 2  # one image, two probes
    assert 0.0 <= task["primary_score"] <= 1.0 and task["primary_metric"] == "f1"
    assert task["details"]["engine"] == "ollama-vision-adapter" and task["details"]["model"] == model
    # T-15: every caption came back filled in, not only the first one.
    assert task["details"]["empty_answers"] == 0 and task["details"]["images"] == 1
    assert task["details"]["examples"] and all(e["caption"].strip() for e in task["details"]["examples"])


def test_own_fixtures_run_for_real_on_ollama(env):
    """B1 (Ciclo 9): IFEval, multiple choice, BBH and code on the own fixtures, against the real model.
    The code task runs its tests in the Docker sandbox (Docker Desktop or OrbStack on the Mac)."""
    if importlib.util.find_spec("lm_eval") is None:
        pytest.skip("lm-eval is not installed (uv sync --extra engines)")
    model = _require_model(vision=False)
    from matrix_server.benchmarks import code_engine
    from matrix_server.benchmarks.catalog import OWN_FIXTURE_LABEL
    from matrix_server.sandboxes.runner import is_docker_available

    if not is_docker_available():
        pytest.skip("Docker daemon not available")
    assert code_engine.sandbox_reason() is None, code_engine.sandbox_reason()
    resp = env["client"].post(
        "/api/v1/benchmarks/runs",
        headers=env["member"],
        json={
            "name": "real own fixtures",
            "suite": "lm_eval",
            "tasks": ["ifeval", "mmlu_pro", "bbh", "humaneval"],
            "runner_backend": "lm_eval",
            "eval_mode": "generate_until",
            "target_model": model,
            "runner_config": {"limit": 2, "require_real": True, "timeout_seconds": 240, "max_seconds": 1800},
            "sync_exec": True,
        },
    )
    assert resp.status_code == 201, resp.text
    run = resp.json()
    assert run["status"] == "completed", run["error"]
    assert run["simulated"] is False and run["simulated_reason"] is None
    assert run["summary_metrics"]["fixture_label"] == OWN_FIXTURE_LABEL
    by_task = {t["task_name"]: t for t in run["task_results"]}
    assert set(by_task) == {"ifeval", "mmlu_pro", "bbh", "humaneval"}
    for name, metric in [("ifeval", "strict_acc"), ("mmlu_pro", "acc"), ("bbh", "exact_match"), ("humaneval", "pass@1")]:
        task = by_task[name]
        assert task["simulated"] is False and task["primary_metric"] == metric and task["sample_count"] == 2
        assert 0.0 <= task["primary_score"] <= 1.0
        assert task["details"]["fixture_label"] == OWN_FIXTURE_LABEL and task["details"]["model"] == model
        assert task["details"]["empty_answers"] == 0
