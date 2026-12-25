"""Real benchmark engines (L3, ADR-016): lm-eval for text and the Ollama vision adapter.

Hermetic: a throwaway HTTP server on 127.0.0.1 plays the local model server (Ollama), listed in
`MATRIX_LOCAL_MODEL_ENDPOINTS`; the harness, the fixtures and the egress client are the real ones.
The test against the real Ollama is in `test_benchmarks_real_ollama.py`.
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import os
import re
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from rbac_helpers import project_with_roles
from sqlalchemy import select, update

from matrix_server import egress
from matrix_server.app import create_app
from matrix_server.benchmarks import lm_eval_engine, local_engine, vision_engine
from matrix_server.benchmarks.catalog import TASK_CATALOG, list_catalog
from matrix_server.benchmarks.runner import run_benchmark_job
from matrix_server.config import Settings
from matrix_server.storage.models import AuditLog, BenchmarkRun, BenchmarkTaskResult
from matrix_server.workers import runner as worker_runner

needs_lm_eval = pytest.mark.skipif(
    importlib.util.find_spec("lm_eval") is None, reason="lm-eval is not installed (uv sync --extra engines)"
)

FIXTURES = Path(lm_eval_engine.FIXTURES_DIR)
GSM = {
    r["question"]: r["answer"]
    for name in ("train", "test")
    for r in map(json.loads, (FIXTURES / "gsm8k_mini" / f"{name}.jsonl").read_text().splitlines())
}
IMAGE_NAMES = {
    hashlib.sha256(p.read_bytes()).hexdigest(): p.stem for p in (FIXTURES / "pope_mini").glob("*.png")
}
ALLOWED_PATHS = {"/api/tags", "/v1/chat/completions", "/v1/completions"}


# --- a fake local model server -----------------------------------------------------------------


class FakeOllama:
    """What the engines talk to. `mode` is `correct` (right answers / right captions), `wrong`, `empty` or `null`."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.models = ["qwen2.5:0.5b", "moondream:latest"]
        self.mode = "correct"
        self.delay = 0.0
        self.http_status = 200
        self.after_chat: Any = None  # called with the number of chat/completion requests served
        self.chats = 0

    def count(self, path: str) -> int:
        return sum(1 for r in self.requests if r["path"] == path)

    def answer(self, body: dict[str, Any]) -> str | None:
        if self.mode in ("empty", "null"):
            return "" if self.mode == "empty" else None
        prompt = body.get("prompt")
        if prompt is None:
            content = body["messages"][0]["content"]
            if isinstance(content, list):
                url = next(p["image_url"]["url"] for p in content if p["type"] == "image_url")
                raw = base64.b64decode(url.split(",", 1)[1])
                color, shape = IMAGE_NAMES[hashlib.sha256(raw).hexdigest()].split("_")
                return f"A {color} {shape}." if self.mode == "correct" else "A photo of a cat."
            prompt = content
        questions = re.findall(r"Question: (.*)\n", prompt)
        truth = GSM[questions[-1]]
        return f"The answer is {truth}" if self.mode == "correct" else "The answer is 999"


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
            fake.requests.append({"method": "GET", "path": self.path, "body": None})
            if self.path == "/api/tags":
                self._reply(200, {"models": [{"name": m} for m in fake.models]})
            else:
                self._reply(404, {"error": "nope"})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
            fake.requests.append({"method": "POST", "path": self.path, "body": body})
            if self.path not in ("/v1/chat/completions", "/v1/completions"):
                self._reply(404, {"error": "nope"})
                return
            if fake.delay:
                time.sleep(fake.delay)
            if fake.http_status != 200:
                self._reply(fake.http_status, {"error": {"message": "model runner crashed"}})
                return
            text = fake.answer(body)
            fake.chats += 1
            if fake.after_chat is not None:
                fake.after_chat(fake.chats)
            if self.path == "/v1/chat/completions":
                self._reply(200, {"choices": [{"index": 0, "message": {"role": "assistant", "content": text}}]})
            else:
                self._reply(200, {"choices": [{"index": 0, "text": text}]})

    return Handler


@pytest.fixture
def fake(monkeypatch):
    for name in list(os.environ):
        if name.startswith(("MATRIX_EGRESS_", "MATRIX_LOCAL_")):
            monkeypatch.delenv(name)
    state = FakeOllama()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _handler(state))
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", url)
    monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", url)
    yield state
    srv.shutdown()
    srv.server_close()
    egress.set_resolver_for_tests(None)
    egress.set_dialer_for_tests(None)


@pytest.fixture
def env(tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path}/real_engines.db",
        span_store="memory",
        artifact_backend="local",
        artifact_local_dir=str(tmp_path / "artifacts"),
    )
    app = create_app(settings)
    project, roles = project_with_roles(app.state.session_factory, "Project A")
    return {
        "app": app,
        "client": TestClient(app),
        "factory": app.state.session_factory,
        "project": project,
        "member": roles["member"],
        "viewer": roles["viewer"],
    }


def _text_body(**over: Any) -> dict[str, Any]:
    body = {
        "name": "real-text",
        "suite": "lm_eval",
        "tasks": ["gsm8k"],
        "runner_backend": "lm_eval",
        "target_model": "qwen2.5:0.5b",
        "runner_config": {"limit": 3},
        "sync_exec": True,
    }
    body.update(over)
    return body


def _vision_body(**over: Any) -> dict[str, Any]:
    body = {
        "name": "real-vision",
        "suite": "vlmevalkit",
        "tasks": ["pope"],
        "runner_backend": "vlmeval",
        "eval_mode": "multimodal",
        "target_model": "moondream",
        "runner_config": {"limit": 2},
        "sync_exec": True,
    }
    body.update(over)
    return body


def _post_sim(env, body: dict[str, Any]) -> dict[str, Any]:
    """A run that explicitly accepts the labelled simulation of what the real engine cannot run (AND-134)."""
    return _post(env, {**body, "runner_config": {**body.get("runner_config", {}), "allow_simulation": True}})


def _post(env, body: dict[str, Any]) -> dict[str, Any]:
    resp = env["client"].post("/api/v1/benchmarks/runs", json=body, headers=env["member"])
    assert resp.status_code == 201, resp.text
    return resp.json()


# --- text: lm-eval on the local server ---------------------------------------------------------


@needs_lm_eval
def test_lm_eval_real_run_scores_the_model_answers(env, fake):
    data = _post(env, _text_body())
    assert data["status"] == "completed", data["error"]
    assert data["simulated"] is False and data["simulated_reason"] is None
    (task,) = data["task_results"]
    assert task["simulated"] is False
    assert task["task_name"] == "gsm8k" and task["primary_metric"] == "exact_match"
    assert task["primary_score"] == 1.0 and task["sample_count"] == 3
    assert task["metrics"]["exact_match"] == 1.0 and "exact_match_stderr" in task["metrics"]
    assert task["latency_ms_p50"] is not None and task["latency_ms_p95"] is not None
    details = task["details"]
    assert details["engine"] == "lm-eval" and details["engine_version"]
    assert details["fixture"] == "fixture:gsm8k_mini" and details["model"] == "qwen2.5:0.5b"
    assert details["fixture_label"] == "fixture própria, não comparável com números publicados"
    assert details["comparable_with_published"] is False and details["data_source"] == "bundled"
    assert data["summary_metrics"]["fixture_label"] == details["fixture_label"]
    assert data["summary_metrics"]["comparable_with_published"] is False
    assert details["samples"] == 3 and details["limit"] == 3 and len(details["examples"]) == 3
    assert data["progress"]["tasks_done"] == 1 and data["progress"]["task_samples_done"] == 3
    assert "task_details" not in data["summary_metrics"]
    assert data["summary_metrics"]["real_tasks"] == ["gsm8k"] and data["summary_metrics"]["simulated_tasks"] == []


@needs_lm_eval
def test_lm_eval_wrong_answers_score_zero(env, fake):
    fake.mode = "wrong"
    data = _post(env, _text_body())
    assert data["simulated"] is False
    assert data["task_results"][0]["primary_score"] == 0.0


@needs_lm_eval
def test_lm_eval_sample_limit_tokens_and_request_shape(env, fake):
    data = _post(env, _text_body(runner_config={"limit": 2, "max_tokens": 16, "seed": 7}))
    assert data["task_results"][0]["sample_count"] == 2
    chats = [r for r in fake.requests if r["path"] == "/v1/chat/completions"]
    assert len(chats) == 2
    body = chats[0]["body"]
    assert body["model"] == "qwen2.5:0.5b" and body["temperature"] == 0 and body["seed"] == 7
    assert body["max_tokens"] == 16 and body["stream"] is False
    assert body["messages"][0]["role"] == "user" and "Question:" in body["messages"][0]["content"]
    assert "Question:" in body["stop"]


@needs_lm_eval
def test_lm_eval_completions_api_and_fewshot(env, fake):
    data = _post(env, _text_body(num_fewshot=2, runner_config={"limit": 2, "api": "completions"}))
    assert data["status"] == "completed" and data["simulated"] is False
    assert fake.count("/v1/completions") == 2 and fake.count("/v1/chat/completions") == 0
    prompt = next(r for r in fake.requests if r["path"] == "/v1/completions")["body"]["prompt"]
    assert prompt.count("Answer:") == 3  # two few-shot examples + the question
    assert data["task_results"][0]["num_fewshot"] == 2


def test_real_runs_touch_only_inference_paths_and_loopback(env, fake, monkeypatch):
    peers: list[Any] = []
    original = socket.socket.connect

    def spy(self, address, *a, **kw):
        peers.append(address)
        return original(self, address, *a, **kw)

    monkeypatch.setattr(socket.socket, "connect", spy)
    _post(env, _text_body(runner_config={"limit": 1}))
    _post(env, _vision_body(runner_config={"limit": 1}))
    assert {r["path"] for r in fake.requests} <= ALLOWED_PATHS
    assert {r["method"] for r in fake.requests} <= {"GET", "POST"}
    assert peers and all(isinstance(p, tuple) and p[0] == "127.0.0.1" for p in peers), peers


@needs_lm_eval
def test_real_calls_are_audited_as_local_model_requests(env, fake):
    data = _post(env, _text_body(runner_config={"limit": 2}))
    with env["factory"]() as s:
        rows = s.scalars(
            select(AuditLog).where(AuditLog.action == "egress.request", AuditLog.project_id == env["project"])
        ).all()
    assert len(rows) == len(fake.requests) >= 3  # the model listing + two answers
    assert all(r.detail["purpose"] == "model" and r.detail["local"] is True for r in rows)
    assert data["status"] == "completed"


def test_lm_eval_restores_the_environment_and_never_sets_local_settings(env, fake):
    before = {k: os.environ.get(k) for k in lm_eval_engine._OFFLINE_ENV}
    _post(env, _text_body(runner_config={"limit": 1}))
    assert {k: os.environ.get(k) for k in lm_eval_engine._OFFLINE_ENV} == before
    # C3 review: production code never passes `settings=` to the local client
    import ast

    sources = (local_engine, lm_eval_engine, vision_engine, sys.modules["matrix_server.benchmarks.runner"])
    for mod in sources:
        for node in ast.walk(ast.parse(Path(mod.__file__).read_text())):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") in (
                "local_model_client", "LocalModelClient"
            ):
                assert "settings" not in {kw.arg for kw in node.keywords}, mod.__name__


# --- fallbacks: labelled simulation, or a failure with require_real ---------------------------


def _assert_simulated(data: dict[str, Any], reason: str) -> None:
    assert data["status"] == "completed", data["error"]
    assert data["simulated"] is True
    assert reason in data["simulated_reason"]
    assert all(t["simulated"] is True for t in data["task_results"])


@needs_lm_eval
def test_no_local_server_configured_falls_back_to_a_labelled_simulation(env, monkeypatch):
    monkeypatch.delenv("MATRIX_LOCAL_MODEL_ENDPOINTS", raising=False)
    _assert_simulated(_post_sim(env, _text_body()), "no local model server configured")
    _assert_simulated(_post_sim(env, _vision_body()), "no local model server configured")


@needs_lm_eval
def test_server_down_falls_back_and_require_real_fails(env, fake, monkeypatch):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()  # nothing listens there
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", f"http://127.0.0.1:{port}")
    monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", f"http://127.0.0.1:{port}")
    _assert_simulated(_post_sim(env, _text_body()), "local model server unreachable")
    failed = _post(env, _text_body(runner_config={"limit": 1, "require_real": True}))
    assert failed["status"] == "failed" and "unreachable" in failed["error"]


@needs_lm_eval
def test_model_not_pulled_and_not_approved_fall_back(env, fake, monkeypatch):
    fake.models = ["other:1b"]
    _assert_simulated(_post_sim(env, _text_body()), "is not pulled")
    fake.models = ["qwen2.5:0.5b"]
    _assert_simulated(_post_sim(env, _text_body(target_model="llama-3")), "is not an approved local text model")
    # the vision model is not a text model and vice versa
    _assert_simulated(_post_sim(env, _text_body(target_model="moondream")), "is not an approved local text model")
    _assert_simulated(_post_sim(env, _vision_body(target_model="qwen2.5:0.5b")), "approved local vision model")


@needs_lm_eval
def test_cloud_models_are_never_approved(env, fake, monkeypatch):
    fake.models = ["qwen3-coder:480b-cloud", "qwen2.5:0.5b"]
    monkeypatch.setenv("MATRIX_LOCAL_BENCHMARK_MODELS", "qwen3-coder:480b-cloud, qwen2.5:0.5b")
    assert local_engine.allowed_models(vision=False) == ["qwen2.5:0.5b"]
    _assert_simulated(_post_sim(env, _text_body(target_model="qwen3-coder:480b-cloud")), "not an approved")
    assert not [r for r in fake.requests if r["method"] == "POST"]


@needs_lm_eval
def test_operator_can_approve_more_local_models(env, fake, monkeypatch):
    fake.models = ["qwen2.5:0.5b", "tinyllama:1.1b"]
    monkeypatch.setenv("MATRIX_LOCAL_BENCHMARK_MODELS", "tinyllama:1.1b")
    data = _post(env, _text_body(target_model="tinyllama:1.1b", runner_config={"limit": 1}))
    assert data["simulated"] is False and data["task_results"][0]["details"]["model"] == "tinyllama:1.1b"


def test_lm_eval_missing_falls_back(env, fake, monkeypatch):
    monkeypatch.setattr(lm_eval_engine, "lm_eval_version", lambda: None)
    _assert_simulated(_post_sim(env, _text_body()), "lm-eval is not installed")
    assert not fake.requests  # the server is not even asked


@needs_lm_eval
def test_loglikelihood_and_unknown_tasks_are_simulated_per_task(env, fake):
    _assert_simulated(_post_sim(env, _text_body(eval_mode="loglikelihood")), "prompt log-probabilities")
    mixed = _post_sim(env, _text_body(tasks=["gsm8k", "gpqa_diamond"], runner_config={"limit": 1}))
    assert mixed["status"] == "completed" and mixed["simulated"] is True
    by_task = {t["task_name"]: t for t in mixed["task_results"]}
    assert by_task["gsm8k"]["simulated"] is False and by_task["gpqa_diamond"]["simulated"] is True
    assert "task 'gpqa_diamond' has no local fixture" in mixed["simulated_reason"]
    assert by_task["gpqa_diamond"]["details"]["simulated_reason"].startswith("task 'gpqa_diamond'")
    assert mixed["summary_metrics"]["real_tasks"] == ["gsm8k"]
    assert mixed["summary_metrics"]["simulated_tasks"] == ["gpqa_diamond"]
    failed = _post(env, _text_body(tasks=["gpqa_diamond"], runner_config={"require_real": True}))
    assert failed["status"] == "failed" and "no local fixture" in failed["error"]
    assert _post_sim(env, _text_body(num_fewshot=5))["simulated"] is True
    # Not asked for: the same run fails instead of coming back simulated (AND-134)
    refused = _post(env, _text_body(tasks=["gpqa_diamond"], runner_config={"limit": 1}))
    assert refused["status"] == "failed" and "no local fixture" in refused["error"]


def test_simulated_runs_say_why(env):
    data = _post(env, _text_body(runner_backend="local_sim", runner_config={}))
    assert data["simulated"] is True and "simulator" in data["simulated_reason"]
    assert data["progress"]["tasks_done"] == data["progress"]["tasks_total"] == 1


# --- limits: timeout, run budget, errors, cancellation, validation -----------------------------


@needs_lm_eval
def test_request_timeout_fails_the_run_without_replacing_it_by_numbers(env, fake):
    fake.delay = 3.0
    data = _post(env, _text_body(runner_config={"limit": 1, "timeout_seconds": 1}))
    assert data["status"] == "failed" and data["simulated"] is False  # no number was produced: nothing to label
    assert "timed out" in data["error"]
    assert data["task_results"] == []


@needs_lm_eval
def test_run_budget_stops_the_run(env, fake):
    data = _post(env, _text_body(runner_config={"limit": 5, "max_seconds": 0.01}))
    assert data["status"] == "failed" and "time limit" in data["error"]


@needs_lm_eval
def test_server_error_fails_the_run_with_a_short_reason(env, fake):
    fake.http_status = 500
    data = _post(env, _text_body(runner_config={"limit": 1}))
    assert data["status"] == "failed"
    assert "HTTP 500" in data["error"] and "model runner crashed" in data["error"]


@needs_lm_eval
def test_cancel_stops_the_run_at_the_next_sample(env, fake):
    seen: dict[str, str] = {}

    def cancel_after_first(count: int) -> None:
        if count == 1:
            with env["factory"]() as s, s.begin():
                s.execute(update(BenchmarkRun).where(BenchmarkRun.id == seen["id"]).values(status="cancelled"))

    fake.after_chat = cancel_after_first
    resp = env["client"].post("/api/v1/benchmarks/runs", json=_text_body(sync_exec=False, runner_config={"limit": 5}),
                              headers=env["member"])
    seen["id"] = resp.json()["id"]
    run_benchmark_job(env["factory"], seen["id"])
    assert fake.count("/v1/chat/completions") == 1
    with env["factory"]() as s:
        run = s.get(BenchmarkRun, seen["id"])
        assert run.status == "cancelled"
        assert s.scalars(select(BenchmarkTaskResult).where(BenchmarkTaskResult.benchmark_run_id == seen["id"])).all() == []


@needs_lm_eval
def test_runs_through_the_worker_queue(env, fake):
    import matrix_server.workers.handlers  # noqa: F401  (registers the benchmark.run handler)

    resp = env["client"].post("/api/v1/benchmarks/runs", json=_text_body(sync_exec=False, runner_config={"limit": 1}),
                              headers=env["member"])
    assert resp.status_code == 201 and resp.json()["status"] == "queued" and resp.json()["simulated"] is False
    assert worker_runner.run_once(env["factory"], "w1")
    got = env["client"].get(f"/api/v1/benchmarks/runs/{resp.json()['id']}", headers=env["viewer"]).json()
    assert got["status"] == "completed" and got["simulated"] is False
    assert got["task_results"][0]["details"]["engine"] == "lm-eval"


@pytest.mark.parametrize(
    "cfg",
    [
        {"limit": 0}, {"limit": 51}, {"limit": True}, {"limit": 1.5}, {"max_tokens": 0}, {"max_tokens": 257},
        {"max_seconds": 0}, {"max_seconds": 3601}, {"api": "grpc"}, {"require_real": "yes"}, {"seed": -1},
    ],
)
def test_invalid_real_options_are_rejected(env, cfg):
    for backend, body in (("lm_eval", _text_body), ("vlmeval", _vision_body)):
        resp = env["client"].post("/api/v1/benchmarks/runs", json=body(runner_config=cfg), headers=env["member"])
        assert resp.status_code == 422, (backend, cfg, resp.text)


def test_limits_are_capped_even_if_the_server_is_slow_to_answer(env, fake):
    cfg = local_engine.parse_real_config({"timeout_seconds": 99999}, vision=False)
    assert cfg.request_timeout == local_engine.MAX_REQUEST_TIMEOUT
    assert cfg.limit == local_engine.DEFAULT_TEXT_LIMIT and cfg.max_tokens == local_engine.DEFAULT_TEXT_TOKENS
    assert local_engine.parse_real_config({}, vision=True).limit == local_engine.DEFAULT_VISION_LIMIT


# --- engines status, catalog -------------------------------------------------------------------


@needs_lm_eval
def test_engines_endpoint_reports_availability_and_reason(env, fake, monkeypatch):
    got = env["client"].get("/api/v1/benchmarks/engines", headers=env["viewer"]).json()
    assert got["engines"]["lm_eval"]["available"] is True and got["engines"]["lm_eval"]["reason"] is None
    assert got["engines"]["lm_eval"]["tasks"] == ["bbh", "gsm8k", "humaneval", "ifeval", "mmlu_pro"]
    assert got["engines"]["lm_eval"]["package_version"]
    assert got["engines"]["lm_eval"]["approved_models"] == ["qwen2.5:0.5b"]
    assert got["engines"]["vlmeval"]["available"] is True and got["engines"]["vlmeval"]["tasks"] == ["pope"]
    assert got["engines"]["vlmeval"]["adapter"] == "ollama-vision-adapter"
    assert got["limits"]["max_samples"] == local_engine.MAX_SAMPLES
    fake.models = ["moondream:latest"]
    got = env["client"].get("/api/v1/benchmarks/engines", headers=env["viewer"]).json()
    assert got["engines"]["lm_eval"]["available"] is False and "not pulled" in got["engines"]["lm_eval"]["reason"]
    assert got["engines"]["vlmeval"]["available"] is True
    monkeypatch.delenv("MATRIX_LOCAL_MODEL_ENDPOINTS")
    got = env["client"].get("/api/v1/benchmarks/engines", headers=env["viewer"]).json()
    assert got["engines"]["vlmeval"]["available"] is False
    assert "no local model server configured" in got["engines"]["vlmeval"]["reason"]
    assert env["client"].get("/api/v1/benchmarks/engines").status_code == 401


def test_engines_endpoint_without_the_extra(env, fake, monkeypatch):
    monkeypatch.setattr("matrix_server.api.benchmarks.lm_eval_version", lambda: None)
    got = env["client"].get("/api/v1/benchmarks/engines", headers=env["viewer"]).json()
    assert got["engines"]["lm_eval"]["available"] is False
    assert "not installed" in got["engines"]["lm_eval"]["reason"]


def test_catalog_marks_the_tasks_the_real_engines_run():
    real = {t["name"] for t in list_catalog() if t["real_engine"]}
    assert real == {"gsm8k", "pope", "ifeval", "mmlu_pro", "bbh", "humaneval"}
    assert TASK_CATALOG["gsm8k"].to_dict()["real_fixture"] == "gsm8k_mini"
    assert TASK_CATALOG["mmlu_pro"].to_dict()["real_fixture"] == "mcq_mini"
    assert TASK_CATALOG["gpqa_diamond"].to_dict()["real_fixture"] is None


# --- vision: the Ollama adapter ----------------------------------------------------------------


def test_vision_real_run_probes_the_captions(env, fake):
    data = _post(env, _vision_body(runner_config={"limit": 3}))
    assert data["status"] == "completed", data["error"]
    assert data["simulated"] is False and data["simulated_reason"] is None
    (task,) = data["task_results"]
    assert task["simulated"] is False and task["eval_mode"] == "multimodal"
    assert task["primary_metric"] == "f1" and task["primary_score"] == 1.0
    assert task["sample_count"] == 6  # 3 images x 2 probes
    assert task["metrics"] == {"f1": 1.0, "acc": 1.0, "precision": 1.0, "recall": 1.0, "yes_ratio": 0.5}
    details = task["details"]
    assert details["engine"] == "ollama-vision-adapter" and details["images"] == 3
    assert details["confusion"] == {"tp": 3, "fp": 0, "tn": 3, "fn": 0}
    chats = [r["body"] for r in fake.requests if r["path"] == "/v1/chat/completions"]
    assert len(chats) == 3
    parts = chats[0]["messages"][0]["content"]
    assert {p["type"] for p in parts} == {"text", "image_url"}
    assert next(p for p in parts if p["type"] == "image_url")["image_url"]["url"].startswith("data:image/png;base64,")
    assert chats[0]["model"] == "moondream" and chats[0]["max_tokens"] == local_engine.DEFAULT_VISION_TOKENS


def test_vision_wrong_captions_score_low(env, fake):
    fake.mode = "wrong"
    data = _post(env, _vision_body(runner_config={"limit": 2}))
    task = data["task_results"][0]
    assert data["simulated"] is False
    assert task["primary_score"] == 0.0 and task["metrics"]["acc"] == 0.5
    assert task["details"]["confusion"] == {"tp": 0, "fp": 0, "tn": 2, "fn": 2}


def test_vision_other_tasks_are_simulated(env, fake):
    data = _post_sim(env, _vision_body(tasks=["docvqa"]))
    _assert_simulated(data, "task 'docvqa' has no local fixture")
    refused = _post(env, _vision_body(tasks=["docvqa"]))  # not asked for: an error, not a simulation (AND-134)
    assert refused["status"] == "failed" and "no local fixture" in refused["error"]
    assert not [r for r in fake.requests if r["method"] == "POST"]


def test_caption_scoring_helpers():
    assert vision_engine.caption_mentions("A big red circle.", "circle")
    assert vision_engine.caption_mentions("a round blue object", "circle")
    assert not vision_engine.caption_mentions("A square-shaped object", "circle")
    assert vision_engine.caption_mentions("a square-shaped object", "square")
    assert not vision_engine.caption_mentions("circles", "triangle")
    assert vision_engine.score(2, 0, 2, 0)["f1"] == 1.0
    assert vision_engine.score(0, 0, 2, 2) == {
        "f1": 0.0, "acc": 0.5, "precision": 0.0, "recall": 0.0, "yes_ratio": 0.0
    }


def test_pope_fixture_matches_its_generator():
    from matrix_server.benchmarks.fixtures import make_pope_mini

    built = make_pope_mini.build()
    directory = FIXTURES / "pope_mini"
    assert {p.name for p in directory.iterdir()} == set(built)
    for name, data in built.items():
        assert (directory / name).read_bytes() == data, name
    rows = vision_engine.load_manifest("pope_mini")
    assert len(rows) == 16 and {r["answer"] for r in rows} == {"yes", "no"}
    assert all((directory / r["image"]).exists() for r in rows)
    assert all((directory / r["image"]).stat().st_size < vision_engine.MAX_IMAGE_BYTES for r in rows)


def test_split_metrics_of_the_harness():
    values, errors = lm_eval_engine._split_metrics(
        {"alias": "t", "exact_match,flexible-extract": 0.5, "exact_match_stderr,flexible-extract": "N/A", "x,y": True}
    )
    assert values == {"exact_match": 0.5} and errors == {}


@pytest.mark.parametrize("mode", ["empty", "null"])
def test_vision_without_an_answer_is_not_a_measurement(env, fake, mode):
    fake.mode = mode
    data = _post(env, _vision_body())
    assert data["status"] == "failed"


@needs_lm_eval
@pytest.mark.parametrize("mode", ["empty", "null"])
def test_lm_eval_without_an_answer_is_not_a_measurement(env, fake, mode):
    fake.mode = mode
    data = _post(env, _text_body())
    assert data["status"] == "failed"


# --- AND-134: the real engine is the default; a worker takes only what it can run --------------------


def test_default_backend_is_the_real_engine_and_never_the_simulator(env):
    from matrix_server.benchmarks.runner import default_backend

    assert default_backend(["gsm8k"]) == "lm_eval" and default_backend(["pope"]) == "vlmeval"
    body = {k: v for k, v in _text_body(sync_exec=False).items() if k != "runner_backend"}
    resp = env["client"].post("/api/v1/benchmarks/runs", json=body, headers=env["member"])
    assert resp.status_code == 201, resp.text
    run = resp.json()
    assert run["runner_backend"] == "lm_eval"
    assert run["waiting_reason"] and "lm-eval" in run["waiting_reason"]  # queued: the API says why it waits


def test_a_run_that_needs_lm_eval_is_its_own_job_kind(env):
    from matrix_server.benchmarks.runner import benchmark_job_kind, needs_lm_eval

    assert needs_lm_eval("lm_eval", ["gsm8k"]) and not needs_lm_eval("lm_eval", ["humaneval"])
    assert not needs_lm_eval("local_sim", ["gsm8k"]) and not needs_lm_eval("vlmeval", ["pope"])
    assert benchmark_job_kind("benchmark.run", "lm_eval", ["gsm8k"]) == "benchmark.run.lm_eval"
    assert benchmark_job_kind("benchmark.run", "local_sim", ["gsm8k"]) == "benchmark.run"
    body = _text_body(sync_exec=False)
    resp = env["client"].post("/api/v1/benchmarks/runs", json=body, headers=env["member"])
    with env["factory"]() as s:
        from matrix_server.storage.models import Job

        job = s.get(Job, resp.json()["job_id"])
        assert job.kind == "benchmark.run.lm_eval"


def test_a_worker_without_lm_eval_does_not_claim_the_job(env, monkeypatch):
    """The compose worker has no `lm-eval`: it does not register the kind, so the job waits for a capable one."""
    from matrix_server.storage import jobs
    from matrix_server.workers.runner import HANDLERS

    body = _text_body(sync_exec=False)
    resp = env["client"].post("/api/v1/benchmarks/runs", json=body, headers=env["member"])
    assert resp.status_code == 201
    registered = set(HANDLERS)
    without = sorted(k for k in registered if k != "benchmark.run.lm_eval")  # what a worker without the extra serves
    assert jobs.claim(env["factory"], "compose-worker", kinds=without) is None
    claimed = jobs.claim(env["factory"], "host-worker", kinds=["benchmark.run.lm_eval"])
    assert claimed is not None and claimed.kind == "benchmark.run.lm_eval"
