"""Evaluation engine (ADR-005): providers, judges and metrics. Pure library, no DB."""

# Registers the RAG (N1, cycle 10) and the agent, conversation and `dag` metrics (N2) of the G9 contract in
# METRIC_TYPES.
from matrix_server.evals import metrics_agent as metrics_agent
from matrix_server.evals import metrics_rag as metrics_rag

# Registers `redteam_defended` (R3, cycle 11).
from matrix_server.evals import metrics_safety as metrics_safety
from matrix_server.evals.judge import (
    HeuristicJudge,
    Judge,
    JudgeParseError,
    LLMJudge,
    extract_json,
    logprob_weighted_score,
)
from matrix_server.evals.metrics import (
    METRIC_TYPES,
    EvalCase,
    EvalDeps,
    Metric,
    MetricResult,
    build_metric,
    case_question,
    evaluate_case,
    register_metric,
)
from matrix_server.evals.providers import (
    AnthropicProvider,
    Completion,
    Embedder,
    FakeProvider,
    HashingEmbedder,
    LLMProvider,
    OpenAICompatibleProvider,
    OpenAIEmbedder,
    ProviderError,
    get_provider,
    register_provider,
)

__all__ = [
    "METRIC_TYPES",
    "AnthropicProvider",
    "Completion",
    "Embedder",
    "EvalCase",
    "EvalDeps",
    "FakeProvider",
    "HashingEmbedder",
    "HeuristicJudge",
    "Judge",
    "JudgeParseError",
    "LLMJudge",
    "LLMProvider",
    "Metric",
    "MetricResult",
    "OpenAICompatibleProvider",
    "OpenAIEmbedder",
    "ProviderError",
    "build_metric",
    "case_question",
    "evaluate_case",
    "extract_json",
    "get_provider",
    "logprob_weighted_score",
    "register_metric",
    "register_provider",
]
