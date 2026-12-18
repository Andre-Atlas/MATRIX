"""Z1a (pré-auditoria do ciclo 4): o juiz que falha não vira reprovação real, o prazo do juiz não
corta a geração da variante, e answer_relevancy com o HashingEmbedder não sai como nota real."""

from __future__ import annotations

import time

import httpx

from matrix_server.evals import providers, runner
from matrix_server.evals.budget import judge_budget
from matrix_server.evals.judge import HeuristicJudge, LLMJudge
from matrix_server.evals.metrics import EvalDeps, build_metric
from matrix_server.evals.providers import Completion, HashingEmbedder, ProviderError

ITEM = {"id": "i1", "input": {"question": "Capital of France?"}, "expected_output": "Paris",
        "context": ["Paris is the capital of France."]}
VARIANT = runner.ResolvedVariant("A", "text", "Q: {{question}}", "fake", "m")


class _Down:
    def complete(self, *a, **k):
        raise ProviderError(None, "ollama", "ollama unreachable")


class _Questions:
    def complete(self, messages, model, params=None):
        return Completion(text='{"questions": ["what is the capital of france"]}', input_tokens=0,
                          output_tokens=0, latency_ms=1, cost_usd=0, model=model, raw={})


class _Row:
    def __init__(self, item_id, scores):
        self.item_id, self.variant, self.scores, self.output, self.error = item_id, "A", scores, "x", None


def _metrics():
    return [build_metric({"type": "faithfulness"}), build_metric({"type": "g_eval", "params": {"criteria": "x"}})]


def test_a_judge_that_is_down_leaves_its_metrics_not_evaluated_not_failed():
    deps = EvalDeps(judge=LLMJudge(_Down(), "qwen2.5:1.5b"), embedder=HashingEmbedder())
    metrics = _metrics()
    cell = runner.run_cell(ITEM, VARIANT, metrics, deps)
    assert not cell.failed
    for m in metrics:
        score = cell.scores[m.name]
        assert score["value"] is None and score["passed"] is None
        assert score["not_evaluated"] is True
        assert score["judge_kind"] == "llm" and score["simulated"] is False
        assert "ollama unreachable" in score["reason"]

    rows = [_Row(str(i), cell.scores) for i in range(3)]
    summary = runner.summarize(rows, [m.name for m in metrics])["A"]
    for m in metrics:
        assert summary[m.name]["pass_rate"] is None  # not 0.0: nothing was judged
        assert summary[m.name]["not_evaluated"] == 3

    baseline = [_Row(str(i), {m.name: {"value": 1.0, "passed": True, "judge_kind": "llm",
                                       "judge_model": "qwen2.5:1.5b", "simulated": False}
                              for m in metrics}) for i in range(3)]
    regressions = runner.find_regressions(baseline, rows)
    assert regressions and all(r.get("not_evaluated") is True for r in regressions)


def test_the_judge_deadline_does_not_cut_the_variant_call(monkeypatch):
    seen: list[float] = []

    def fake_client(**kw):
        seen.append(kw["timeout"])

        class _C:
            def post(self, url, json):
                return httpx.Response(200, json={"message": {"content": "Paris"}, "prompt_eval_count": 1,
                                                 "eval_count": 1},
                                      request=httpx.Request("POST", url))
        return _C()

    monkeypatch.setattr(providers, "local_model_client", fake_client)
    monkeypatch.setattr(providers, "resolve_local_model_base_url", lambda: "http://127.0.0.1:11434/v1")
    monkeypatch.setattr(providers.OllamaProvider, "_check_model", staticmethod(lambda m: None))
    variant = runner.ResolvedVariant("A", "text", "Q: {{question}}", "ollama", "qwen2.5:0.5b")
    deps = EvalDeps(judge=HeuristicJudge(), embedder=HashingEmbedder())
    expired = lambda: judge_budget(300, deadline=time.monotonic() - 1)
    cell = runner.run_cell(ITEM, variant, [build_metric({"type": "faithfulness"})], deps, budget=expired)
    assert not cell.failed, cell.error
    assert cell.output == "Paris"
    assert seen and min(seen) > 1  # the variant kept its own timeout, not the judge's leftover
    assert cell.scores["faithfulness"].get("not_evaluated") is True  # the judge itself ran out


def test_answer_relevancy_with_the_hashing_embedder_is_marked_simulated():
    deps = EvalDeps(judge=LLMJudge(_Questions(), "claude-x"), embedder=HashingEmbedder())
    metrics = [build_metric({"type": "answer_relevancy"}), build_metric({"type": "faithfulness"})]
    cell = runner.run_cell(ITEM, VARIANT, metrics, deps)
    assert cell.scores["answer_relevancy"]["simulated"] is True
    assert cell.scores["answer_relevancy"]["judge_kind"] == "llm"
    assert cell.scores["faithfulness"]["simulated"] is False
    assert runner.judge_provenance(deps)["simulated"] is False
    assert runner.judge_provenance(deps, "answer_relevancy")["simulated"] is True


def test_resolved_anthropic_judge_uses_the_hashing_embedder_so_relevancy_is_simulated():
    deps = runner.resolve_judge_deps("anthropic", "claude-x")
    assert isinstance(deps.embedder, HashingEmbedder)
    assert runner.judge_provenance(deps, "answer_relevancy")["simulated"] is True
