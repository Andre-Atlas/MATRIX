"""B1 (Ciclo 9, AND-109): real benchmarks on own fixtures: IFEval, multiple choice (MMLU-Pro format),
BBH and code (HumanEval format, tests in the Docker sandbox).

Hermetic: a throwaway HTTP server on 127.0.0.1 plays the local model server and answers from the
fixtures themselves (right or wrong on purpose); the harness, the fixtures, the scoring, the egress
client and, for code, the Docker sandbox are the real ones. Every real result carries the own-fixture
label. The run against the real Ollama is in `test_benchmarks_real_ollama.py` (marker `engines`).
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

import pytest
from fastapi.testclient import TestClient
from rbac_helpers import project_with_roles

from matrix_server import egress
from matrix_server.app import create_app
from matrix_server.benchmarks import code_engine, lm_eval_engine, own_scoring
from matrix_server.benchmarks.catalog import OWN_FIXTURE_LABEL, TASK_CATALOG
from matrix_server.config import Settings

needs_lm_eval = pytest.mark.skipif(
    importlib.util.find_spec("lm_eval") is None, reason="lm-eval is not installed (uv sync --extra engines)"
)
FIXTURES = Path(lm_eval_engine.FIXTURES_DIR)
LETTERS = own_scoring.LETTERS


def _rows(fixture: str, split: str = "test") -> list[dict[str, Any]]:
    path = FIXTURES / fixture / f"{split}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


IFEVAL = _rows("ifeval_mini")
MCQ = _rows("mcq_mini", "train") + _rows("mcq_mini")
BBH = _rows("bbh_mini", "train") + _rows("bbh_mini")
CODE = _rows("code_mini")


# --- a fake local model server that answers from the fixtures -----------------------------------


class FakeModel:
    def __init__(self) -> None:
        self.mode = "correct"  # or "wrong"
        self.requests: list[dict[str, Any]] = []

    def _last(self, text: str, rows: list[dict[str, Any]], field: str) -> tuple[int, dict[str, Any] | None]:
        best: tuple[int, dict[str, Any] | None] = (-1, None)
        for row in rows:
            pos = text.rfind(str(row[field]))
            if pos > best[0]:
                best = (pos, row)
        return best

    def answer(self, text: str) -> str:
        right = self.mode == "correct"
        if "Complete the following Python function" in text or "def " in text and any(r["prompt"] in text for r in CODE):
            row = next(r for r in CODE if r["prompt"] in text)
            body = row["canonical_solution"] if right else "    return None\n"
            if "Complete the following Python function" not in text:  # raw completion of the body
                return body
            return f"Here it is:\n```python\n{row['prompt']}{body}```"
        candidates = [
            ("ifeval", *self._last(text, IFEVAL, "prompt")),
            ("mcq", *self._last(text, MCQ, "question")),
            ("bbh", *self._last(text, BBH, "input")),
        ]
        kind, _, row = max(candidates, key=lambda c: c[1])
        assert row is not None, text
        if kind == "ifeval":
            return row["reference_response"] if right else "Okay, Here It Is, Fine."
        if kind == "mcq":
            letter = row["answer"] if right else LETTERS[(row["answer_index"] + 1) % len(row["options"])]
            return f"{letter}. {row['options'][LETTERS.index(letter)]}"
        return row["target"] if right else "maybe"


def _handler(fake: FakeModel):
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
                self._reply(200, {"models": [{"name": "qwen2.5:0.5b"}]})
            else:
                self._reply(404, {"error": "nope"})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
            fake.requests.append({"path": self.path, "body": body})
            if self.path == "/v1/chat/completions":
                text = fake.answer(body["messages"][0]["content"])
                self._reply(200, {"choices": [{"index": 0, "message": {"role": "assistant", "content": text}}]})
            elif self.path == "/v1/completions":
                self._reply(200, {"choices": [{"index": 0, "text": fake.answer(body["prompt"])}]})
            else:
                self._reply(404, {"error": "nope"})

    return Handler


@pytest.fixture
def fake(monkeypatch):
    for name in list(os.environ):
        if name.startswith(("MATRIX_EGRESS_", "MATRIX_LOCAL_", "MATRIX_BENCHMARK_DATA_DIR")):
            monkeypatch.delenv(name)
    state = FakeModel()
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
    app = create_app(
        Settings(
            database_url=f"sqlite:///{tmp_path}/b1.db",
            span_store="memory",
            artifact_backend="local",
            artifact_local_dir=str(tmp_path / "artifacts"),
        )
    )
    _, roles = project_with_roles(app.state.session_factory, "Project A")
    return {"client": TestClient(app), "member": roles["member"], "viewer": roles["viewer"]}


class FakeSandbox:
    """Stands in for the Docker sandbox where no daemon runs: a program passes when it holds the
    problem's reference body. The Docker-backed test below runs the real container."""

    programs: ClassVar[list[str]] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    def execute_python(self, program: str, timeout: float | None = None) -> tuple[int, str, str]:
        FakeSandbox.programs.append(program)
        ok = any(r["canonical_solution"] in program for r in CODE) and "return None" not in program
        return (0, "", "") if ok else (1, "", "Traceback ...\nAssertionError")

    def cleanup(self) -> None:
        pass


@pytest.fixture
def fake_sandbox(monkeypatch):
    FakeSandbox.programs = []
    monkeypatch.setattr(code_engine, "sandbox_reason", lambda: None)
    monkeypatch.setattr(code_engine, "_make_sandbox", lambda workdir, **kw: FakeSandbox())
    return FakeSandbox


def _body(task: str, **over: Any) -> dict[str, Any]:
    body = {
        "name": f"b1-{task}",
        "suite": "lm_eval",
        "tasks": [task],
        "runner_backend": "lm_eval",
        "eval_mode": "generate_until",
        "target_model": "qwen2.5:0.5b",
        "runner_config": {"limit": 50, "require_real": True},
        "sync_exec": True,
    }
    body.update(over)
    return body


def _post(env, body: dict[str, Any]) -> dict[str, Any]:
    resp = env["client"].post("/api/v1/benchmarks/runs", json=body, headers=env["member"])
    assert resp.status_code == 201, resp.text
    return resp.json()


def _real_task(data: dict[str, Any]) -> dict[str, Any]:
    assert data["status"] == "completed", data["error"]
    assert data["simulated"] is False and data["simulated_reason"] is None
    (task,) = data["task_results"]
    assert task["simulated"] is False
    details = task["details"]
    assert details["fixture_label"] == OWN_FIXTURE_LABEL and details["comparable_with_published"] is False
    assert details["data_source"] == "bundled"
    assert data["summary_metrics"]["fixture_label"] == OWN_FIXTURE_LABEL
    assert data["summary_metrics"]["comparable_with_published"] is False
    return task


# --- the fixtures themselves ---------------------------------------------------------------------


def test_fixtures_follow_the_official_formats():
    for row in IFEVAL:
        assert {"key", "prompt", "instruction_id_list", "kwargs"} <= set(row)
        assert len(row["instruction_id_list"]) == len(row["kwargs"])
        assert set(row["instruction_id_list"]) <= set(own_scoring.IFEVAL_CHECKS)
    for row in MCQ:
        assert {"question_id", "question", "options", "answer", "answer_index", "category"} <= set(row)
        assert 4 <= len(row["options"]) <= 10 and row["answer"] == LETTERS[row["answer_index"]]
    for row in BBH:
        assert {"input", "target"} <= set(row) and row["target"].strip()
    for row in CODE:
        assert {"task_id", "prompt", "canonical_solution", "test", "entry_point"} <= set(row)
        assert f"def {row['entry_point']}" in row["prompt"] and "def check(candidate)" in row["test"]
    assert len({r["key"] for r in IFEVAL}) == len(IFEVAL) == 12
    assert len(_rows("mcq_mini")) == len(_rows("bbh_mini")) == 12 and len(CODE) == 8


def test_every_ifeval_reference_answer_follows_its_instructions():
    for row in IFEVAL:
        strict, loose = own_scoring.ifeval_follows(row, row["reference_response"])
        assert all(strict) and all(loose), row["key"]


@pytest.mark.parametrize(
    ("instruction", "kwargs", "good", "bad"),
    [
        ("punctuation:no_comma", {}, "no commas here", "one, two"),
        ("change_case:english_lowercase", {}, "all quiet", "Not quiet"),
        ("change_case:english_capital", {}, "LOUD", "Loud"),
        ("length_constraints:number_words", {"relation": "less than", "num_words": 3}, "two words", "this has four words"),
        ("length_constraints:number_words", {"relation": "at least", "num_words": 3}, "three small words", "two words"),
        ("length_constraints:number_paragraphs", {"num_paragraphs": 2}, "one\n***\ntwo", "one\n***\n***\ntwo"),
        ("detectable_format:number_bullet_lists", {"num_bullets": 2}, "* a\n* b", "* a\n* b\n- c"),
        ("detectable_format:json_format", {}, '```json\n{"a": 1}\n```', "{a: 1}"),
        ("detectable_format:title", {}, "<<Title>>\ntext", "<<>> text"),
        ("detectable_content:postscript", {"postscript_marker": "P.S."}, "hi\nP.S. bye", "hi\nPS bye"),
        ("detectable_content:number_placeholders", {"num_placeholders": 2}, "[name] at [place]", "[name] only"),
        ("startend:end_checker", {"end_phrase": "Thanks."}, "Done. Thanks.", "Thanks. Done."),
        ("startend:quotation", {}, '"quoted"', 'not "quoted"'),
        ("keywords:existence", {"keywords": ["sun"]}, "the Sun rises", "the moon rises"),
        ("keywords:forbidden_words", {"forbidden_words": ["pan"]}, "a panel", "a pan"),
        ("keywords:frequency", {"keyword": "go", "frequency": 2, "relation": "at least"}, "go go", "go"),
    ],
)
def test_ifeval_checks(instruction, kwargs, good, bad):
    doc = {"instruction_id_list": [instruction], "kwargs": [kwargs]}
    assert own_scoring.ifeval_follows(doc, good)[0] == [True]
    assert own_scoring.ifeval_follows(doc, bad)[0] == [False]


def test_ifeval_loose_score_forgives_a_greeting_line_and_markdown():
    doc = {"instruction_id_list": ["change_case:english_lowercase"], "kwargs": [{}]}
    strict, loose = own_scoring.ifeval_follows(doc, "Sure!\nall lowercase here")
    assert strict == [False] and loose == [True]
    assert own_scoring.ifeval_follows(doc, "")[0] == [False]
    with pytest.raises(ValueError, match="unsupported IFEval instruction"):
        own_scoring.ifeval_follows({"instruction_id_list": ["language:response_language"], "kwargs": [{}]}, "x")


def test_choice_extraction():
    options = ["Paris", "Rome", "Lisbon", "Madrid"]
    for text, letter in [
        ("C", "C"), ("(C)", "C"), ("C. Lisbon", "C"), ("The answer is (B).", "B"), ("answer is d", "D"),
        ("Lisbon", "C"), ("I pick option A", "A"), ("A", "A"), ("E", None), ("no idea", None), ("A good one is C", None),
    ]:
        assert own_scoring.extract_choice(text, options) == letter, text


def test_bbh_matching():
    assert own_scoring.bbh_matches("False", "False") and own_scoring.bbh_matches("false.", "False")
    assert own_scoring.bbh_matches("So the answer is -21.", "-21")
    assert own_scoring.bbh_matches("A", "(A)") and own_scoring.bbh_matches("(A) The red book", "(A)")
    assert own_scoring.bbh_matches("apple mango pear\nbecause...", "apple mango pear")
    assert not own_scoring.bbh_matches("True", "False") and not own_scoring.bbh_matches("(B)", "(A)")


def test_code_extraction_keeps_the_prompt_imports_and_the_body():
    row = CODE[3]  # uses `from typing import List`
    whole = f"```python\ndef running_max(values):\n{row['canonical_solution']}```"
    code = own_scoring.extract_code(whole, row["prompt"], row["entry_point"])
    assert code.startswith("from typing import List") and "def running_max" in code
    body_only = own_scoring.extract_code(row["canonical_solution"], row["prompt"], row["entry_point"])
    assert body_only == row["prompt"] + row["canonical_solution"]
    program = own_scoring.code_program(code, row["test"], row["entry_point"])
    assert program.rstrip().endswith("check(running_max)")


# --- catalog and labels --------------------------------------------------------------------------


def test_catalog_labels_the_own_fixtures(env):
    tasks = {t["name"]: t for t in env["client"].get("/api/v1/benchmarks/catalog", headers=env["viewer"]).json()["tasks"]}
    for name, fixture in [("ifeval", "ifeval_mini"), ("mmlu_pro", "mcq_mini"), ("bbh", "bbh_mini"), ("humaneval", "code_mini")]:
        assert tasks[name]["real_engine"] is True and tasks[name]["real_fixture"] == fixture
        assert tasks[name]["real_fixture_label"] == OWN_FIXTURE_LABEL
        assert tasks[name]["comparable_with_published"] is False
    assert tasks["gpqa_diamond"]["real_engine"] is False and tasks["gpqa_diamond"]["real_fixture_label"] is None
    assert TASK_CATALOG["humaneval"].real_fixture == "code_mini"


# --- the harness tasks -----------------------------------------------------------------------------


@needs_lm_eval
def test_ifeval_real_run(env, fake):
    task = _real_task(_post(env, _body("ifeval")))
    assert task["primary_metric"] == "strict_acc" and task["primary_score"] == 1.0
    assert task["sample_count"] == 12
    assert task["metrics"]["loose_acc"] == 1.0 and task["metrics"]["inst_strict_acc"] == 1.0
    assert task["details"]["engine"] == "lm-eval" and task["details"]["fixture"] == "fixture:ifeval_mini"
    assert task["details"]["max_tokens"] == 256  # IFEval answers need room
    chats = [r["body"] for r in fake.requests if r["path"] == "/v1/chat/completions"]
    assert chats[0]["max_tokens"] == 256 and "stop" not in chats[0]
    fake.mode = "wrong"
    wrong = _real_task(_post(env, _body("ifeval")))
    assert wrong["primary_score"] <= 0.5


@needs_lm_eval
def test_mcq_real_run_with_fewshot_and_completions(env, fake):
    task = _real_task(_post(env, _body("mmlu_pro")))
    assert task["primary_metric"] == "acc" and task["primary_score"] == 1.0 and task["sample_count"] == 12
    assert task["details"]["fixture"] == "fixture:mcq_mini"
    first = next(r["body"] for r in fake.requests if r["path"] == "/v1/chat/completions")
    content = first["messages"][0]["content"]
    assert "Options:\nA. " in content and content.rstrip().endswith("Answer:")
    fake.requests.clear()
    shots = _real_task(_post(env, _body("mmlu_pro", num_fewshot=2, runner_config={"limit": 2, "api": "completions"})))
    assert shots["primary_score"] == 1.0 and shots["num_fewshot"] == 2
    prompt = next(r["body"] for r in fake.requests if r["path"] == "/v1/completions")["prompt"]
    assert prompt.count("Answer:") == 3
    fake.mode = "wrong"
    assert _real_task(_post(env, _body("mmlu_pro")))["primary_score"] == 0.0


@needs_lm_eval
def test_bbh_real_run(env, fake):
    task = _real_task(_post(env, _body("bbh")))
    assert task["primary_metric"] == "exact_match" and task["primary_score"] == 1.0 and task["sample_count"] == 12
    assert "no length-normalised" in task["details"]["scoring"]
    fake.mode = "wrong"
    assert _real_task(_post(env, _body("bbh")))["primary_score"] == 0.0


@needs_lm_eval
def test_the_four_text_and_code_tasks_in_one_run(env, fake, fake_sandbox):
    data = _post(env, _body("ifeval", tasks=["ifeval", "mmlu_pro", "bbh", "humaneval"], runner_config={"limit": 3}))
    assert data["status"] == "completed", data["error"]
    assert data["simulated"] is False
    assert sorted(data["summary_metrics"]["real_tasks"]) == ["bbh", "humaneval", "ifeval", "mmlu_pro"]
    assert {t["primary_metric"] for t in data["task_results"]} == {"strict_acc", "acc", "exact_match", "pass@1"}
    assert data["summary_metrics"]["mean_primary_score"] == 1.0


@needs_lm_eval
def test_ifeval_does_not_take_fewshot_examples(env, fake):
    data = _post(env, _body("ifeval", num_fewshot=1, runner_config={"limit": 1, "allow_simulation": True}))
    assert data["status"] == "completed" and data["simulated"] is True
    assert "above the 0 the fixture supports" in data["simulated_reason"]


@needs_lm_eval
def test_operator_data_directory_is_used_and_labelled(env, fake, tmp_path, monkeypatch):
    target = tmp_path / "data" / "mcq_mini"
    target.mkdir(parents=True)
    (target / "test.jsonl").write_text(json.dumps(_rows("mcq_mini")[0]) + "\n", encoding="utf-8")
    monkeypatch.setenv(lm_eval_engine.DATA_DIR_ENV, str(tmp_path / "data"))
    data = _post(env, _body("mmlu_pro", runner_config={"limit": 5}))
    task = data["task_results"][0]
    assert data["status"] == "completed" and task["sample_count"] == 1
    assert task["details"]["data_source"] == "operator"
    assert task["details"]["fixture_label"] == lm_eval_engine.OPERATOR_DATA_LABEL
    assert "não comparável" in data["summary_metrics"]["fixture_label"]
    # a directory without the fixture falls back to the bundled data
    monkeypatch.setenv(lm_eval_engine.DATA_DIR_ENV, str(tmp_path / "nothing-here"))
    assert lm_eval_engine.data_directory("mcq_mini") == (lm_eval_engine.FIXTURES_DIR / "mcq_mini", "bundled")


def test_runs_touch_only_inference_paths_and_loopback(env, fake, fake_sandbox, monkeypatch):
    peers: list[Any] = []
    original = socket.socket.connect

    def spy(self, address, *a, **kw):
        peers.append(address)
        return original(self, address, *a, **kw)

    monkeypatch.setattr(socket.socket, "connect", spy)
    tasks = ["humaneval"] + (["ifeval", "mmlu_pro", "bbh"] if importlib.util.find_spec("lm_eval") else [])
    data = _post(env, _body("humaneval", tasks=tasks, runner_config={"limit": 1}))
    assert data["status"] == "completed", data["error"]
    assert {r["path"] for r in fake.requests} <= {"/api/tags", "/v1/chat/completions", "/v1/completions"}
    assert peers and all(isinstance(p, tuple) and p[0] == "127.0.0.1" for p in peers), peers


# --- code: tests in the sandbox ------------------------------------------------------------------


def test_code_run_scores_the_programs(env, fake, fake_sandbox, monkeypatch):
    monkeypatch.setattr(lm_eval_engine, "lm_eval_version", lambda: None)  # code needs no harness
    task = _real_task(_post(env, _body("humaneval")))
    assert task["primary_metric"] == "pass@1" and task["primary_score"] == 1.0 and task["sample_count"] == 8
    assert task["details"]["engine"] == "docker-sandbox" and task["details"]["passed"] == 8
    assert task["details"]["max_tokens"] == code_engine.DEFAULT_CODE_TOKENS
    assert len(fake_sandbox.programs) == 8
    assert all(p.rstrip().endswith(f"check({r['entry_point']})") for p, r in zip(fake_sandbox.programs, CODE, strict=True))
    fake.mode = "wrong"
    wrong = _real_task(_post(env, _body("humaneval", runner_config={"limit": 2, "api": "completions"})))
    assert wrong["primary_score"] == 0.0 and wrong["details"]["examples"][0]["outcome"] == "AssertionError"
    stops = next(r["body"] for r in fake.requests if r["path"] == "/v1/completions")["stop"]
    assert "\ndef " in stops


def test_code_without_the_sandbox_is_a_labelled_simulation(env, fake, monkeypatch):
    monkeypatch.setattr(code_engine, "sandbox_reason", lambda: "the Docker sandbox is not available (test)")
    data = _post(env, _body("humaneval", runner_config={"limit": 1, "allow_simulation": True, "require_real": False}))
    assert data["status"] == "completed" and data["simulated"] is True
    assert "Docker sandbox is not available" in data["simulated_reason"]
    failed = _post(env, _body("humaneval", runner_config={"limit": 1, "require_real": True}))
    assert failed["status"] == "failed" and "Docker sandbox" in failed["error"]
    assert not [r for r in fake.requests if r["path"].startswith("/v1/")]


def test_a_sandbox_that_cannot_start_fails_the_run(env, fake, monkeypatch):
    class Broken(FakeSandbox):
        def execute_python(self, program, timeout=None):
            return 125, "", "Unable to find image 'python:3.12-slim' locally"

    monkeypatch.setattr(code_engine, "sandbox_reason", lambda: None)
    monkeypatch.setattr(code_engine, "_make_sandbox", lambda workdir, **kw: Broken())
    data = _post(env, _body("humaneval", runner_config={"limit": 1}))
    assert data["status"] == "failed" and "could not start a container" in data["error"]


@pytest.mark.docker
def test_code_runs_in_the_real_docker_sandbox(env, fake):
    if not code_engine.docker_ready():
        pytest.skip("Docker daemon not available")
    reason = code_engine.sandbox_reason()
    assert reason is None, reason  # CI pulls the sandbox image
    task = _real_task(_post(env, _body("humaneval", runner_config={"limit": 4, "require_real": True})))
    assert task["primary_score"] == 1.0 and task["details"]["passed"] == 4
    fake.mode = "wrong"
    wrong = _real_task(_post(env, _body("humaneval", runner_config={"limit": 2})))
    assert wrong["primary_score"] == 0.0
    assert all(e["outcome"] != "passed" for e in wrong["details"]["examples"])
    assert shutil.which("docker")
