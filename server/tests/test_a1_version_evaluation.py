"""A1 (ciclo 9, AND-113): a registry version is evaluated against the local model that serves it.

Before A1 `POST .../versions/{v}/evaluate` queued a fixed `local_sim` benchmark (`simulated=True`): the model was
never called. Now a served version gets a benchmark on the real engine (own fixtures of B1, `require_real`) and,
with a golden dataset, an experiment judged by the local judge; both call the served tag, are linked to the version
(`evaluated_by`) and come out `simulated=false`. A version without `serving` gets 409; the simulation is only the
labelled demo mode.

Hermetic: a throwaway HTTP server on 127.0.0.1 plays the local Ollama (tags, native chat for the experiment and the
judge, OpenAI-compatible chat for the benchmark). The served tag is in no operator list of approved models, so a run
that reaches it proves the binding approved it. The code task (`humaneval`) runs its tests in a stand-in for the
Docker sandbox (B1's `FakeSandbox`), so it needs neither Docker nor lm-eval; the harness tasks run where lm-eval is
installed (the `engines-fixtures` CI job).
"""

from __future__ import annotations

import importlib.util
import json
import os
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from fastapi.testclient import TestClient
from rbac_helpers import project_with_roles
from sqlalchemy import select
from test_b1_own_fixtures import FakeModel, FakeSandbox

from matrix_server import egress
from matrix_server.app import create_app
from matrix_server.benchmarks import code_engine
from matrix_server.benchmarks.catalog import OWN_FIXTURE_LABEL
from matrix_server.benchmarks.local_engine import MAX_SAMPLES
from matrix_server.config import Settings
from matrix_server.evals.providers import DEFAULT_LOCAL_JUDGE_MODEL
from matrix_server.storage.models import ArtifactLineage, AuditLog, BenchmarkRun, Experiment
from matrix_server.workers import runner as worker_runner

needs_lm_eval = pytest.mark.skipif(
    importlib.util.find_spec("lm_eval") is None, reason="lm-eval is not installed (uv sync --extra engines)"
)

SERVED = "matrix-ft:v1"
DIGEST = "d" * 64
JUDGE_REPLY = '{"score": 5, "reason": "matches the expected answer"}'


class FakeOllama(FakeModel):
    """Tags, native chat (variant and judge) and the OpenAI-compatible routes the harness uses (B1's answers)."""

    def __init__(self) -> None:
        super().__init__()
        self.tags: list[dict[str, Any]] = [
            {"name": SERVED, "digest": DIGEST},
            {"name": DEFAULT_LOCAL_JUDGE_MODEL, "digest": "e" * 64},
        ]

    def answer(self, text: str) -> str:
        try:
            return super().answer(text)
        except AssertionError:  # B1's stand-in knows no gsm8k row: any final answer is a real, scored one
            return "The answer is 0.\n#### 0"

    def models_called(self, path: str) -> list[str]:
        return [r["body"].get("model") for r in self.requests if r["path"] == path and r["body"]]


def _handler(fake: FakeOllama):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _reply(self, code: int, payload: Any) -> None:
            body = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            fake.requests.append({"path": self.path, "body": None})
            if self.path == "/api/tags":
                self._reply(200, {"models": fake.tags})
            else:
                self._reply(404, {"error": "nope"})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
            fake.requests.append({"path": self.path, "body": body})
            if self.path == "/api/chat":
                judged = body.get("model") == DEFAULT_LOCAL_JUDGE_MODEL
                content = JUDGE_REPLY if judged else "Paris is the capital of France."
                self._reply(200, {
                    "model": body.get("model"),
                    "message": {"role": "assistant", "content": content},
                    "done": True,
                    "prompt_eval_count": 9,
                    "eval_count": 5,
                })
            elif self.path == "/api/show":
                self._reply(200, {"details": {"family": "qwen2"}})
            elif self.path == "/v1/chat/completions":
                text = fake.answer(body["messages"][0]["content"])
                self._reply(200, {"choices": [{"index": 0, "message": {"role": "assistant", "content": text}}]})
            elif self.path == "/v1/completions":
                self._reply(200, {"choices": [{"index": 0, "text": fake.answer(body["prompt"])}]})
            else:
                self._reply(404, {"error": "nope"})

    return Handler


@pytest.fixture
def ollama(monkeypatch) -> Iterator[FakeOllama]:
    for name in list(os.environ):
        if name.startswith(("MATRIX_EGRESS_", "MATRIX_LOCAL_", "MATRIX_JUDGE_", "MATRIX_GATEWAY_")):
            monkeypatch.delenv(name)
    monkeypatch.delenv("MATRIX_OPENAI_BASE_URL", raising=False)
    state = FakeOllama()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _handler(state))
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", url)
    monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", url)
    try:
        yield state
    finally:
        srv.shutdown()
        srv.server_close()
        egress.set_resolver_for_tests(None)
        egress.set_dialer_for_tests(None)


@pytest.fixture
def fake_sandbox(monkeypatch):
    FakeSandbox.programs = []
    monkeypatch.setattr(code_engine, "sandbox_reason", lambda: None)
    monkeypatch.setattr(code_engine, "_make_sandbox", lambda workdir, **kw: FakeSandbox())
    return FakeSandbox


@pytest.fixture
def env(tmp_path, ollama):
    app = create_app(
        Settings(
            database_url=f"sqlite:///{tmp_path}/a1.db",
            span_store="memory",
            artifact_backend="local",
            artifact_local_dir=str(tmp_path / "artifacts"),
        )
    )
    factory = app.state.session_factory
    pid_a, roles_a = project_with_roles(factory, "A1 A")
    _pid_b, roles_b = project_with_roles(factory, "A1 B")
    client = TestClient(app)
    worker_runner.load_handler_modules()
    try:
        yield {"client": client, "factory": factory, "pid": pid_a, "a": roles_a, "b": roles_b, "ollama": ollama}
    finally:
        app.state.db_engine.dispose()


def _served_version(env, name: str = "ft") -> tuple[str, dict[str, Any]]:
    client, member = env["client"], env["a"]["member"]
    resp = client.post("/api/v1/mlops/models", headers=member, json={"name": name, "model_type": "lora"})
    assert resp.status_code == 201, resp.text
    mid = resp.json()["id"]
    mv = client.post(f"/api/v1/mlops/models/{mid}/versions", headers=member, json={})
    assert mv.status_code == 201, mv.text
    bound = client.put(f"/api/v1/models/{mid}/versions/1/serving", headers=member, json={"model": SERVED})
    assert bound.status_code == 200, bound.text
    return mid, mv.json()


def _golden(env) -> str:
    client, member = env["client"], env["a"]["member"]
    ds = client.post("/api/v1/datasets", headers=member, json={"name": "golden"}).json()
    for question, answer in (("Capital of France?", "Paris"), ("Largest city of France?", "Paris")):
        item = {"input": {"question": question}, "expected_output": answer}
        assert client.post(f"/api/v1/datasets/{ds['id']}/items", headers=member, json=item).status_code == 201
    return ds["id"]


def _evaluate(env, mid: str, headers: dict[str, str] | None = None, **body: Any):
    return env["client"].post(
        f"/api/v1/models/{mid}/versions/1/evaluate", headers=headers or env["a"]["member"], json=body
    )


def _drain(env) -> None:
    while worker_runner.run_once(env["factory"], "a1-worker"):
        pass


def _lineage_targets(env, mv_id: str) -> set[tuple[str, str]]:
    with env["factory"]() as db:
        rows = db.scalars(
            select(ArtifactLineage).where(
                ArtifactLineage.source_type == "model_version",
                ArtifactLineage.source_id == mv_id,
                ArtifactLineage.relation == "evaluated_by",
            )
        ).all()
        return {(r.target_type, r.target_id) for r in rows}


# --- the refusal ------------------------------------------------------------------------------------


def test_version_without_serving_is_refused_and_nothing_is_queued(env):
    client, member = env["client"], env["a"]["member"]
    resp = client.post("/api/v1/mlops/models", headers=member, json={"name": "plain", "model_type": "lora"})
    mid = resp.json()["id"]
    assert client.post(f"/api/v1/mlops/models/{mid}/versions", headers=member, json={}).status_code == 201
    ds = _golden(env)

    refused = _evaluate(env, mid, dataset_id=ds)
    assert refused.status_code == 409, refused.text
    assert "not served" in refused.json()["detail"] and "demo" in refused.json()["detail"]
    with env["factory"]() as db:
        assert db.scalars(select(BenchmarkRun)).first() is None
        assert db.scalars(select(Experiment)).first() is None

    demo = _evaluate(env, mid, demo=True)
    assert demo.status_code == 202, demo.text
    assert demo.json()["mode"] == "demo" and demo.json()["label"].startswith("demo:")
    _drain(env)
    run = client.get(f"/api/v1/benchmarks/runs/{demo.json()['benchmark_run_id']}", headers=member).json()
    assert run["simulated"] is True and run["runner_backend"] == "local_sim" and run["name"].startswith("[demo]")
    assert env["ollama"].requests == []  # the demo calls no model


# --- the real evaluation ----------------------------------------------------------------------------


def test_served_version_gets_a_real_judged_experiment_and_benchmark(env, fake_sandbox):
    """The test that failed before A1: a served version's evaluation is `simulated=false`, calls the served tag
    and is linked to the version."""
    client, viewer = env["client"], env["a"]["viewer"]
    mid, mv = _served_version(env)
    ds = _golden(env)

    resp = _evaluate(env, mid, dataset_id=ds, tasks=["humaneval"], limit=4)
    assert resp.status_code == 202, resp.text
    out = resp.json()
    assert out["mode"] == "real"
    assert out["served"] == {"provider": "ollama", "model": SERVED, "digest": DIGEST, "version": 1}
    assert out["benchmark_run_id"] and out["experiment_id"] and out["job_id"] and out["experiment_job_id"]
    _drain(env)

    run = client.get(f"/api/v1/benchmarks/runs/{out['benchmark_run_id']}", headers=viewer).json()
    assert run["status"] == "completed", run["error"]
    assert run["simulated"] is False and run["simulated_reason"] is None
    assert run["target_model"] == SERVED and run["model_version_id"] == mv["id"]
    assert run["runner_backend"] == "lm_eval" and run["runner_config"]["require_real"] is True
    assert run["runner_config"]["served"]["digest"] == DIGEST
    (task,) = run["task_results"]
    assert task["simulated"] is False and task["details"]["fixture_label"] == OWN_FIXTURE_LABEL
    assert task["primary_score"] == 1.0  # the stand-in answers with the reference solutions
    assert set(env["ollama"].models_called("/v1/chat/completions")) == {SERVED}

    exp = client.get(f"/api/v1/experiments/{out['experiment_id']}", headers=viewer).json()
    assert exp["experiment"]["status"] == "done", exp["experiment"]["error"]
    assert exp["experiment"]["simulated"] is False
    assert exp["experiment"]["judge_kind"] == "llm" and exp["experiment"]["judge_model"] == DEFAULT_LOCAL_JUDGE_MODEL
    (variant,) = exp["experiment"]["variants"]
    assert variant["model"]["name"] == SERVED and variant["label"] == "ft@v1"
    for row in exp["results"]:
        assert row["error"] is None and row["output"].startswith("Paris")
        score = row["scores"]["correctness"]
        assert score["value"] == 1.0 and score["simulated"] is False and score["judge_kind"] == "llm"
    chats = env["ollama"].models_called("/api/chat")
    assert chats.count(SERVED) == 2 and chats.count(DEFAULT_LOCAL_JUDGE_MODEL) == 2

    assert _lineage_targets(env, mv["id"]) == {("benchmark_run", out["benchmark_run_id"]),
                                               ("experiment", out["experiment_id"])}
    with env["factory"]() as db:
        (row,) = db.scalars(select(AuditLog).where(AuditLog.action == "model.evaluate")).all()
        assert row.detail["served_model"] == SERVED and row.detail["tasks"] == ["humaneval"]


@needs_lm_eval
def test_default_tasks_run_the_harness_on_the_own_fixtures(env):
    client, viewer = env["client"], env["a"]["viewer"]
    mid, _mv = _served_version(env)
    resp = _evaluate(env, mid, limit=3)
    assert resp.status_code == 202, resp.text
    assert resp.json()["experiment_id"] is None  # no dataset: benchmark only
    _drain(env)
    run = client.get(f"/api/v1/benchmarks/runs/{resp.json()['benchmark_run_id']}", headers=viewer).json()
    assert run["status"] == "completed", run["error"]
    assert run["simulated"] is False
    assert sorted(t["task_name"] for t in run["task_results"]) == ["bbh", "gsm8k", "ifeval", "mmlu_pro"]
    assert all(t["simulated"] is False for t in run["task_results"])
    assert run["summary_metrics"]["fixture_label"] == OWN_FIXTURE_LABEL
    assert set(env["ollama"].models_called("/v1/chat/completions")) == {SERVED}


def test_binding_cleared_after_queueing_is_not_called(env, fake_sandbox):
    """The served tag is approved by the binding when the run starts, not when it was queued."""
    client, member, viewer = env["client"], env["a"]["member"], env["a"]["viewer"]
    mid, _mv = _served_version(env)
    ds = _golden(env)
    out = _evaluate(env, mid, dataset_id=ds, tasks=["humaneval"]).json()
    assert client.delete(f"/api/v1/models/{mid}/versions/1/serving", headers=member).status_code == 200
    _drain(env)

    run = client.get(f"/api/v1/benchmarks/runs/{out['benchmark_run_id']}", headers=viewer).json()
    assert run["status"] == "failed" and "not an approved" in run["error"]
    exp = client.get(f"/api/v1/experiments/{out['experiment_id']}", headers=viewer).json()["experiment"]
    # A configuration error: recorded on the experiment, retried by the queue until its last attempt.
    assert exp["status"] in ("queued", "failed") and "no longer served" in exp["error"]
    assert SERVED not in env["ollama"].models_called("/api/chat")
    assert SERVED not in env["ollama"].models_called("/v1/chat/completions")


def test_served_tag_is_not_approved_for_other_benchmarks_or_experiments(env):
    """Only the evaluation of the bound version may call the served tag; a plain run naming it is refused."""
    client, member = env["client"], env["a"]["member"]
    _served_version(env)
    ds = _golden(env)
    created = client.post("/api/v1/experiments", headers=member, json={
        "name": "direct",
        "dataset_id": ds,
        "variants": [{"label": "x", "prompt": {"template": "Q: {{question}}"},
                      "model": {"provider": "ollama", "name": SERVED}}],
        "metrics": [{"type": "contains"}],
    })
    assert created.status_code == 201, created.text
    sneaky = client.post("/api/v1/experiments", headers=member, json={
        "name": "sneaky",
        "dataset_id": ds,
        "variants": [{"label": "x", "prompt": {"template": "Q: {{question}}"},
                      "model": {"provider": "ollama", "name": SERVED, "served_version_id": "x"}}],
        "metrics": [{"type": "contains"}],
    })
    assert sneaky.status_code == 422  # the marker is server-side only
    bench = client.post("/api/v1/benchmarks/runs", headers=member, json={
        "name": "direct", "suite": "lm_eval", "tasks": ["gsm8k"], "runner_backend": "lm_eval",
        "target_model": SERVED, "runner_config": {"require_real": True},
    })
    assert bench.status_code == 201, bench.text
    _drain(env)
    exp = client.get(f"/api/v1/experiments/{created.json()['id']}", headers=member).json()["experiment"]
    assert exp["status"] == "failed" and "not allowed" in exp["error"]
    run = client.get(f"/api/v1/benchmarks/runs/{bench.json()['id']}", headers=member).json()
    assert run["status"] == "failed"
    assert SERVED not in env["ollama"].models_called("/api/chat")


# --- validation, roles and isolation ----------------------------------------------------------------


def test_a_benchmark_of_another_model_is_not_filed_under_the_version(env):
    """Both fields came from the caller unchecked: the score of one model showed up as the version's."""
    _, mv = _served_version(env)
    body = {"name": "b", "suite": "lm_eval", "tasks": ["humaneval"], "model_version_id": mv["id"]}
    post = lambda target: env["client"].post(
        "/api/v1/benchmarks/runs", headers=env["a"]["member"], json={**body, "target_model": target}
    )
    refused = post("qwen2.5:0.5b")
    assert refused.status_code == 422 and SERVED in refused.json()["detail"]
    for same in (SERVED, f"ollama/{SERVED}"):
        assert post(same).status_code == 201, post(same).text


def test_validation_roles_and_isolation(env):
    mid, _mv = _served_version(env)
    ds = _golden(env)
    assert _evaluate(env, mid, tasks=["gpqa_diamond"]).status_code == 422  # no real fixture
    assert _evaluate(env, mid, tasks=["pope"]).status_code == 422  # vision, not a text evaluation
    assert _evaluate(env, mid, tasks=[]).status_code == 422  # nothing to evaluate
    assert _evaluate(env, mid, metrics=[{"type": "contains"}]).status_code == 422  # metrics need a dataset
    assert _evaluate(env, mid, dataset_id=ds, metrics=[{"type": "nope"}]).status_code == 422
    assert _evaluate(env, mid, dataset_id=ds, prompt={"name": "missing", "version": 1}).status_code == 422
    assert _evaluate(env, mid, limit=0).status_code == 422
    assert _evaluate(env, mid, limit=MAX_SAMPLES + 1).status_code == 422  # the engine refuses it: not queued to fail
    assert _evaluate(env, mid, unknown=True).status_code == 422
    assert _evaluate(env, mid, headers=env["a"]["viewer"]).status_code == 403
    assert _evaluate(env, mid, headers=env["b"]["member"]).status_code == 404
    assert _evaluate(env, mid, dataset_id=ds, headers=env["b"]["member"]).status_code == 404
    with env["factory"]() as db:
        assert db.scalars(select(BenchmarkRun)).first() is None
        assert db.scalars(select(Experiment)).first() is None


def test_a_tag_recreated_with_other_weights_is_not_scored_as_the_version(env, fake_sandbox):
    """Z1 of ciclo 9: the binding still names the tag, but `ollama create` over it changed the weights between the
    binding and the run. Neither the benchmark nor the experiment calls it."""
    client, member = env["client"], env["a"]["member"]
    mid, _mv = _served_version(env)
    out = _evaluate(env, mid, dataset_id=_golden(env), tasks=["humaneval"], limit=1).json()
    env["ollama"].tags[0] = {"name": SERVED, "digest": "f" * 64}
    _drain(env)

    run = client.get(f"/api/v1/benchmarks/runs/{out['benchmark_run_id']}", headers=member).json()
    assert run["status"] == "failed" and "other weights" in run["error"], run
    exp = client.get(f"/api/v1/experiments/{out['experiment_id']}", headers=member).json()["experiment"]
    assert exp["status"] in ("queued", "failed") and "other weights" in exp["error"], exp  # retried by the queue
    called = env["ollama"].models_called("/api/chat") + env["ollama"].models_called("/v1/chat/completions")
    assert SERVED not in called
