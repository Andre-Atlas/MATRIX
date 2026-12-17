"""Local LLM judge through Ollama (ADR-018, E1): provider, embedder, defaults, egress and JSON retry.

Hermetic: a throwaway HTTP server on 127.0.0.1 plays Ollama and is listed in
`MATRIX_LOCAL_MODEL_ENDPOINTS`; the egress client is the real one. The test against the real Ollama
is in `test_evals_ollama_judge_live.py`.
"""

from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from matrix_server import egress
from matrix_server.evals import (
    EvalCase,
    HashingEmbedder,
    HeuristicJudge,
    JudgeParseError,
    LLMJudge,
    ProviderError,
    build_metric,
    evaluate_case,
    get_provider,
)
from matrix_server.evals import providers as eval_providers
from matrix_server.evals import runner as eval_runner
from matrix_server.evals.providers import OllamaEmbedder, OllamaProvider
from matrix_server.workers import online_handlers

DEFAULT_JUDGE_MODEL = "qwen2.5:1.5b"


# --- a fake Ollama ---------------------------------------------------------------------------------


class FakeOllama:
    """`replies` is a queue of chat contents (str); when empty, `default_reply` is used."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.replies: list[str] = []
        self.default_reply = '{"statements": ["Paris is the capital of France."]}'
        self.redirect_to: str | None = None
        self.dim = 4

    def chats(self) -> list[dict[str, Any]]:
        return [r["body"] for r in self.requests if r["path"] == "/api/chat"]


def _handler(fake: FakeOllama):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _reply(self, code: int, payload: Any, headers: dict[str, str] | None = None) -> None:
            body = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            fake.requests.append({"method": "GET", "path": self.path, "body": None})
            if self.path == "/api/tags":
                self._reply(200, {"models": [{"name": DEFAULT_JUDGE_MODEL}, {"name": "all-minilm:latest"}]})
            else:
                self._reply(404, {"error": "nope"})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
            fake.requests.append({"method": "POST", "path": self.path, "body": body})
            if fake.redirect_to is not None:
                self._reply(307, {}, {"Location": fake.redirect_to})
                return
            if self.path == "/api/chat":
                content = fake.replies.pop(0) if fake.replies else fake.default_reply
                self._reply(200, {
                    "model": body.get("model"),
                    "message": {"role": "assistant", "content": content},
                    "done": True,
                    "prompt_eval_count": 11,
                    "eval_count": 7,
                })
            elif self.path == "/v1/embeddings":
                inputs = body.get("input") or []
                data = [
                    {"index": i, "embedding": [float(len(t) % 7 + 1), 1.0, float(i), 0.5][: fake.dim]}
                    for i, t in enumerate(inputs)
                ]
                self._reply(200, {"data": data, "model": body.get("model")})
            else:
                self._reply(404, {"error": "nope"})

    return Handler


def _clear_env(monkeypatch) -> None:
    for name in list(os.environ):
        if name.startswith(("MATRIX_EGRESS_", "MATRIX_LOCAL_", "MATRIX_JUDGE_", "MATRIX_GATEWAY_")):
            monkeypatch.delenv(name)
    for name in ("MATRIX_OPENAI_BASE_URL", "MATRIX_EMBEDDING_MODEL"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def fake(monkeypatch):
    _clear_env(monkeypatch)
    state = FakeOllama()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _handler(state))
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    state.url = f"http://127.0.0.1:{srv.server_address[1]}"
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", state.url)
    monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", state.url)
    yield state
    srv.shutdown()
    srv.server_close()
    egress.set_resolver_for_tests(None)
    egress.set_dialer_for_tests(None)


@pytest.fixture
def no_local(monkeypatch):
    _clear_env(monkeypatch)


# --- registry ---------------------------------------------------------------------------------------


def test_registry_resolves_ollama_without_arguments(no_local):
    provider = get_provider("ollama")
    assert isinstance(provider, OllamaProvider)
    assert get_provider(" Ollama ").provider_name == "ollama"


def test_provider_does_not_accept_a_url(no_local):
    # The URL comes only from the operator's environment, never from a caller (API body, params).
    with pytest.raises(TypeError):
        get_provider("ollama", base_url="http://127.0.0.1:1")


def test_provider_without_local_endpoint_fails_closed(no_local):
    with pytest.raises(ProviderError) as exc:
        OllamaProvider().complete([{"role": "user", "content": "hi"}], DEFAULT_JUDGE_MODEL)
    assert exc.value.provider == "ollama" and "MATRIX_LOCAL_MODEL_ENDPOINTS" in exc.value.message


# --- provider ---------------------------------------------------------------------------------------


def test_provider_calls_native_chat_with_json_format(fake):
    fake.replies = ['{"ok": true}']
    comp = OllamaProvider().complete(
        [{"role": "system", "content": "be strict"}, {"role": "user", "content": "hi"}],
        DEFAULT_JUDGE_MODEL,
        {"temperature": 0, "format": "json", "max_tokens": 64, "logprobs": True, "base_url": "http://x"},
    )
    assert comp.text == '{"ok": true}' and comp.model == DEFAULT_JUDGE_MODEL
    assert comp.input_tokens == 11 and comp.output_tokens == 7 and comp.cost_usd == 0.0
    (body,) = fake.chats()
    assert body["model"] == DEFAULT_JUDGE_MODEL and body["stream"] is False and body["format"] == "json"
    assert body["options"] == {"temperature": 0.0, "num_predict": 64}
    assert body["messages"] == [{"role": "system", "content": "be strict"}, {"role": "user", "content": "hi"}]
    assert "base_url" not in body and "logprobs" not in body


def test_provider_ignores_a_non_json_format(fake):
    OllamaProvider().complete([{"role": "user", "content": "hi"}], DEFAULT_JUDGE_MODEL,
                              {"format": {"type": "object"}})
    assert "format" not in fake.chats()[0]


def test_provider_refuses_cloud_and_unlisted_models(fake):
    with pytest.raises(ProviderError, match="cloud"):
        OllamaProvider().complete([{"role": "user", "content": "x"}], "gpt-oss:120b-cloud")
    with pytest.raises(ProviderError, match="not allowed"):
        OllamaProvider().complete([{"role": "user", "content": "x"}], "llama3:70b")
    assert fake.chats() == []


def test_provider_accepts_the_operator_judge_model(fake, monkeypatch):
    monkeypatch.setenv("MATRIX_JUDGE_MODEL", "llama3:70b")
    OllamaProvider().complete([{"role": "user", "content": "x"}], "llama3:70b")
    assert fake.chats()[0]["model"] == "llama3:70b"


# --- egress -----------------------------------------------------------------------------------------


def test_llm_url_not_in_the_list_is_refused(fake, monkeypatch):
    monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", "http://127.0.0.1:1")  # private, but not listed
    with pytest.raises(ProviderError, match="MATRIX_LOCAL_MODEL_ENDPOINTS"):
        OllamaProvider().complete([{"role": "user", "content": "x"}], DEFAULT_JUDGE_MODEL)
    assert fake.requests == []


def test_redirect_off_the_list_is_refused(fake):
    fake.redirect_to = "http://127.0.0.1:1/api/chat"  # private address that is not listed
    with pytest.raises(ProviderError) as exc:
        OllamaProvider().complete([{"role": "user", "content": "x"}], DEFAULT_JUDGE_MODEL)
    assert "local_endpoint_not_allowed" in exc.value.message
    assert len(fake.requests) == 1


def test_redirect_to_an_admin_path_is_refused(fake):
    fake.redirect_to = f"{fake.url}/api/pull"
    with pytest.raises(ProviderError) as exc:
        OllamaProvider().complete([{"role": "user", "content": "x"}], DEFAULT_JUDGE_MODEL)
    assert "local_path_not_allowed" in exc.value.message


def test_listed_name_resolving_to_a_public_address_is_refused(fake, monkeypatch):
    port = fake.url.rsplit(":", 1)[1]
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", f"http://ollama.internal:{port}")
    monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", f"http://ollama.internal:{port}")
    egress.set_resolver_for_tests(lambda host, p: ["8.8.8.8"])
    with pytest.raises(ProviderError) as exc:
        OllamaProvider().complete([{"role": "user", "content": "x"}], DEFAULT_JUDGE_MODEL)
    assert "public_address" in exc.value.message
    assert fake.requests == []


def test_judge_uses_purpose_model_and_embedder_purpose_embedding(fake, monkeypatch):
    from matrix_server.vectors import embeddings as vec_embeddings

    seen: list[str] = []
    real = egress.local_model_client

    def spy(*, purpose: str, **kw: Any):
        seen.append(purpose)
        if purpose == "model":  # the judge never hands the client an endpoint list of its own
            assert "settings" not in kw
        return real(purpose=purpose, **kw)

    monkeypatch.setattr(eval_providers, "local_model_client", spy)
    monkeypatch.setattr(vec_embeddings, "local_model_client", spy)
    OllamaProvider().complete([{"role": "user", "content": "x"}], DEFAULT_JUDGE_MODEL)
    OllamaEmbedder().embed(["a"])
    assert seen == ["model", "embedding"]
    with pytest.raises(ValueError):
        real(purpose="webhook")


# --- embedder ---------------------------------------------------------------------------------------


def test_embedder_returns_one_vector_per_text(fake):
    vecs = OllamaEmbedder().embed(["alpha", "beta gamma", "delta"])
    assert len(vecs) == 3 and all(len(v) == fake.dim for v in vecs)
    assert all(isinstance(x, float) for v in vecs for x in v)
    (req,) = [r for r in fake.requests if r["path"] == "/v1/embeddings"]
    assert req["body"]["model"] == "all-minilm"
    assert OllamaEmbedder().embed([]) == []


def test_embedder_failure_is_a_provider_error(no_local):
    with pytest.raises(ProviderError) as exc:
        OllamaEmbedder().embed(["a"])
    assert exc.value.provider == "ollama"


# --- defaults (both call sites) ---------------------------------------------------------------------


def _both_call_sites():
    return [eval_runner.build_eval_deps(), online_handlers.build_deps(None)]


def test_default_with_local_endpoint_is_ollama(fake):
    for deps in _both_call_sites():
        assert isinstance(deps.judge, LLMJudge)
        assert isinstance(deps.judge.provider, OllamaProvider)
        assert deps.judge.model == DEFAULT_JUDGE_MODEL
        assert deps.judge.kind == "llm"
        assert isinstance(deps.embedder, OllamaEmbedder)
        assert eval_runner.judge_kind(deps) == "llm"


def test_default_judge_model_can_be_overridden(fake, monkeypatch):
    monkeypatch.setenv("MATRIX_JUDGE_MODEL", "qwen2.5:7b")
    for deps in _both_call_sites():
        assert deps.judge.model == "qwen2.5:7b"


def test_default_without_local_endpoint_is_heuristic(no_local):
    for deps in _both_call_sites():
        assert isinstance(deps.judge, HeuristicJudge) and deps.judge.kind == "heuristic"
        assert isinstance(deps.embedder, HashingEmbedder)


def test_listed_endpoints_without_a_listed_llm_url_stay_heuristic(no_local, monkeypatch):
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", "http://127.0.0.1:1")
    monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", "http://127.0.0.1:2")
    for deps in _both_call_sites():
        assert isinstance(deps.judge, HeuristicJudge)


def test_explicit_fake_is_heuristic_even_with_local_endpoint(fake, monkeypatch):
    monkeypatch.setenv("MATRIX_JUDGE_PROVIDER", "fake")
    for deps in _both_call_sites():
        assert isinstance(deps.judge, HeuristicJudge)
    assert isinstance(online_handlers.build_deps({"provider": "fake", "name": "f"}).judge, HeuristicJudge)


def test_explicit_ollama_provider_and_online_model(fake, monkeypatch):
    monkeypatch.setenv("MATRIX_JUDGE_PROVIDER", "ollama")
    for deps in _both_call_sites():
        assert isinstance(deps.judge.provider, OllamaProvider) and deps.judge.model == DEFAULT_JUDGE_MODEL
    monkeypatch.delenv("MATRIX_JUDGE_PROVIDER")
    deps = online_handlers.build_deps({"provider": "ollama", "name": "qwen2.5:0.5b"})
    assert isinstance(deps.judge.provider, OllamaProvider) and deps.judge.model == "qwen2.5:0.5b"
    assert isinstance(deps.embedder, OllamaEmbedder)


def test_ollama_judge_asks_json_and_retries_once(fake):
    deps = eval_runner.build_eval_deps()
    assert deps.judge.params.get("format") == "json"
    assert deps.judge.parse_retries == 1


def test_judge_deps_keep_working_for_openai(no_local, monkeypatch):
    monkeypatch.setenv("MATRIX_JUDGE_PROVIDER", "openai")
    monkeypatch.setenv("MATRIX_JUDGE_MODEL", "gpt-x")
    for deps in _both_call_sites():
        assert deps.judge.model == "gpt-x" and deps.judge.parse_retries == 0
        assert "format" not in deps.judge.params


# --- JSON retry and not_evaluated -------------------------------------------------------------------

CASE = EvalCase(
    input={"question": "What is the capital of France?"},
    output="Paris is the capital of France.",
    contexts=["Paris is the capital and largest city of France."],
)


def _faithfulness(deps):
    return evaluate_case([build_metric({"type": "faithfulness"})], CASE, deps)["faithfulness"]


def test_invalid_json_is_retried_once_then_scored(fake):
    fake.replies = [
        "not json at all",
        '{"statements": ["Paris is the capital of France."]}',
        '{"reason": "stated in context", "verdict": 1}',
    ]
    result = _faithfulness(eval_runner.build_eval_deps())
    assert result.value == 1.0 and result.passed is True
    assert len(fake.chats()) == 3
    assert all(c["format"] == "json" and c["options"]["temperature"] == 0 for c in fake.chats())


def test_invalid_json_twice_is_not_evaluated(fake):
    fake.replies = ["nope", '{"wrong_key": []}']
    result = _faithfulness(eval_runner.build_eval_deps())
    assert result.value is None and result.passed is None  # never an invented score
    assert result.reason.startswith("not evaluated:")
    assert result.details.get("not_evaluated") is True and not result.details.get("error")
    assert len(fake.chats()) == 2  # one try plus exactly one retry


def test_invalid_score_is_not_evaluated_for_g_eval(fake):
    fake.default_reply = '{"steps": [], "reasoning": "x", "score": 9}'
    metric = build_metric({"type": "g_eval", "params": {"criteria": "correct"}})
    result = evaluate_case([metric], CASE, eval_runner.build_eval_deps())[metric.name]
    assert result.value is None and result.details.get("not_evaluated") is True
    assert len(fake.chats()) == 2


@pytest.mark.parametrize("mtype", ["answer_relevancy", "context_precision"])
def test_other_judge_metrics_are_not_evaluated_on_bad_json(fake, mtype):
    fake.default_reply = "garbage"
    metric = build_metric({"type": mtype})
    result = evaluate_case([metric], CASE, eval_runner.build_eval_deps())[metric.name]
    assert result.value is None and result.passed is None and result.details.get("not_evaluated") is True


def test_llm_judge_without_retries_raises_once():
    class Bad:
        calls = 0

        def complete(self, messages, model, params=None):
            Bad.calls += 1
            return eval_providers.Completion("nope", 0, 0, 0.0, 0.0, model)

    judge = LLMJudge(Bad(), "m")
    with pytest.raises(JudgeParseError):
        judge.extract_statements("q", "a")
    assert Bad.calls == 1


def test_online_handler_records_no_score_when_not_evaluated(fake):
    deps = online_handlers.build_deps(None)
    fake.default_reply = "garbage"
    result = _faithfulness(deps)
    # The handler skips results without a value; a parse failure is no longer a job error.
    assert result.value is None and not result.details.get("error")


# --- security review (E1): caller generation options are bounded ------------------------------------


def test_every_call_has_a_bounded_num_predict(fake):
    from matrix_server.evals.providers import OLLAMA_MAX_PREDICT

    OllamaProvider().complete([{"role": "user", "content": "hi"}], DEFAULT_JUDGE_MODEL)
    OllamaProvider().complete([{"role": "user", "content": "hi"}], DEFAULT_JUDGE_MODEL, {"num_predict": -1})
    OllamaProvider().complete([{"role": "user", "content": "hi"}], DEFAULT_JUDGE_MODEL, {"max_tokens": 10**9})
    assert [c["options"]["num_predict"] for c in fake.chats()] == [OLLAMA_MAX_PREDICT, 1, OLLAMA_MAX_PREDICT]


@pytest.mark.parametrize(
    "params",
    [
        {"num_predict": "lots"},
        {"num_predict": True},
        {"top_k": 1.5},
        {"seed": "x"},
        {"temperature": "hot"},
        {"stop": ["a"] * 5},
        {"stop": ["x" * 65]},
        {"stop": {"a": 1}},
    ],
)
def test_invalid_generation_options_are_refused_before_any_request(fake, params):
    with pytest.raises(ProviderError, match="invalid generation option"):
        OllamaProvider().complete([{"role": "user", "content": "hi"}], DEFAULT_JUDGE_MODEL, params)
    assert fake.chats() == []


def test_refused_model_error_does_not_list_the_operator_models(fake):
    with pytest.raises(ProviderError) as exc:
        OllamaProvider().complete([{"role": "user", "content": "x"}], "llama3:70b")
    assert DEFAULT_JUDGE_MODEL not in str(exc.value) and "llama3:70b" not in str(exc.value)
