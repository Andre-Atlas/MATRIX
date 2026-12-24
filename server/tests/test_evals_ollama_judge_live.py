"""The local LLM judge against the real Ollama (ADR-018, E1). Marker `engines`.

Skips with "Ollama not available" when the local model server does not answer, and with
"Ollama model not available" when the judge model (`MATRIX_JUDGE_MODEL`, default `qwen2.5:7b`,
pulled by `make llm-pull`) or the embedding model is missing. A small model may still fail to follow
JSON: the result is then `not_evaluated`, never an invented score.
"""

from __future__ import annotations

import os

import pytest
from ollama_helpers import require_ollama

from matrix_server.evals import EvalCase, build_metric, evaluate_case
from matrix_server.evals import runner as eval_runner
from matrix_server.evals.providers import DEFAULT_LOCAL_JUDGE_MODEL, OllamaEmbedder, OllamaProvider

pytestmark = pytest.mark.engines


@pytest.fixture
def judge_env(monkeypatch):
    monkeypatch.delenv("MATRIX_JUDGE_PROVIDER", raising=False)
    model = (os.environ.get("MATRIX_JUDGE_MODEL") or "").strip() or DEFAULT_LOCAL_JUDGE_MODEL
    embed = (os.environ.get("MATRIX_LOCAL_EMBED_MODEL") or "").strip() or "all-minilm"
    require_ollama(monkeypatch, (model, embed))
    return model


def test_real_local_judge_measures_an_easy_case(judge_env):
    deps = eval_runner.build_eval_deps()
    assert isinstance(deps.judge.provider, OllamaProvider) and deps.judge.model == judge_env
    assert isinstance(deps.embedder, OllamaEmbedder)
    case = EvalCase(
        input={"question": "What is the capital of France?"},
        output="Paris is the capital of France.",
        contexts=["Paris is the capital and largest city of France."],
    )
    metrics = [build_metric({"type": "faithfulness"}), build_metric({"type": "answer_relevancy", "params": {"n": 2}})]
    results = evaluate_case(metrics, case, deps)
    # An easy, fully supported case must be measured: `None` (not evaluated) here means the real judge did
    # not work, and the test must say so instead of passing (pré-auditoria, ciclo 4).
    assert set(results) == {"faithfulness", "answer_relevancy"}
    for name, result in results.items():
        assert not result.details.get("error"), (name, result.reason)
        assert not result.details.get("not_evaluated"), (name, result.reason)
        assert result.value is not None and 0.0 <= result.value <= 1.0, (name, result.value, result.reason)


def test_real_local_judge_measures_the_rag_metrics(judge_env):
    """N1 (cycle 10): the RAG metrics with the real local judge on an easy, fully supported case. A value
    must come back for each (None here means the real judge did not work); the exact numbers are the V1's
    business on the Mac, not this test's."""
    deps = eval_runner.build_eval_deps()
    case = EvalCase(
        input={"question": "What is the capital of France?"},
        output="Paris is the capital of France.",
        expected="Paris is the capital of France.",
        contexts=["Paris is the capital and largest city of France.", "Lyon is a city in France."],
    )
    types = ("context_recall", "context_entities_recall", "noise_sensitivity", "factual_correctness")
    results = evaluate_case([build_metric({"type": t}) for t in types], case, deps)
    for name, result in results.items():
        assert not result.details.get("error"), (name, result.reason)
        assert not result.details.get("not_evaluated"), (name, result.reason)
        assert result.value is not None and 0.0 <= result.value <= 1.0, (name, result.value, result.reason)
    assert results["context_entities_recall"].value == 1.0  # regex, no model: exact
    assert eval_runner.judge_provenance(deps, "context_recall")["judge_model"] == judge_env


def test_real_local_judge_measures_the_conversation_metrics(judge_env):
    """N2 (cycle 10): the conversation metrics with the real local judge, on a short and complete conversation.
    As above, a value must come back for each; how good it is is the calibration's business."""
    deps = eval_runner.build_eval_deps()
    case = EvalCase(
        input={"question": "The large one, please."},
        output="Done, Ana: your order 42 now has the large shirt.",
        expected="Order 42 now has the large shirt.",
        conversation=[
            {"role": "user", "content": "Hi, I am Ana. The shirt of my order 42 is too small."},
            {"role": "assistant", "content": "Hi Ana! I can exchange the shirt of order 42. Which size do you want?"},
            {"role": "user", "content": "The large one, please."},
            {"role": "assistant", "content": "Done, Ana: your order 42 now has the large shirt."},
        ],
    )
    persona = {"persona": "A kind clerk of an online shop who talks only about orders."}
    types = ("agent_goal_accuracy", "knowledge_retention", "role_adherence", "conversation_completeness")
    specs = [{"type": t, "params": persona if t == "role_adherence" else {}} for t in types]
    for name, result in evaluate_case([build_metric(s) for s in specs], case, deps).items():
        assert not result.details.get("error"), (name, result.reason)
        assert not result.details.get("not_evaluated"), (name, result.reason)
        assert result.value is not None and 0.0 <= result.value <= 1.0, (name, result.value, result.reason)


def test_real_local_embedder_shape(judge_env):
    vecs = OllamaEmbedder().embed(["alpha", "beta"])
    assert len(vecs) == 2 and len(vecs[0]) == len(vecs[1]) > 0
