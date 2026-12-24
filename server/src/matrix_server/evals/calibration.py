"""Judge calibration (ADR-019): how far a judge agrees with human labels on a versioned set.

Pure library, no database. A calibration case is a dataset commit item whose `metadata.calibration`
holds the answer that was judged and the human label of each judge metric:

    {"calibration": {"output": "<answer being judged>",
                     "labels": {"faithfulness": 0.5, "answer_relevancy": 1.0,
                                "context_precision": 1.0, "g_eval": 0.75},
                     "criteria": "<optional G-Eval criteria for this case>",
                     "persona": "<the role of role_adherence, needed by its label>",
                     "draft": false}}

The question is the item's `input`, the reference its `expected_output` and the retrieved contexts its
`context`. The conversation metrics (N2, cycle 10) also read the item's `conversation`, to which the judged answer is
added as the last turn. Labels are on the metric scale (0..1). `calibrate` runs the judge metric on every labeled
(case, metric) and `summarize_metric` turns the pairs into Spearman, weighted kappa over bands, mean
absolute error, the `not_evaluated` rate and the time per case. Nothing here invents a number: a pair
without a judge value is counted (not evaluated, error or not applicable), never imputed.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from collections.abc import Callable, Iterable, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from typing import Any

from matrix_server.domain.conversation import answered_conversation
from matrix_server.evals import judge as judge_module
from matrix_server.evals.budget import JudgeCancelled
from matrix_server.evals.metrics import EvalCase, EvalDeps, Metric, build_metric, case_question, evaluate_case

__all__ = [
    "BANDS",
    "CALIBRATION_METRICS",
    "DEFAULT_G_EVAL_CRITERIA",
    "CalibrationCase",
    "CaseRow",
    "band",
    "calibrate",
    "embedder_identity",
    "judge_prompt_hash",
    "mean_absolute_error",
    "parse_case",
    "spearman",
    "summarize",
    "summarize_metric",
    "weighted_kappa",
]

# The judge metrics a calibration can measure (the LLM-as-judge metrics of ADR-005).
CALIBRATION_METRICS = (
    "faithfulness", "answer_relevancy", "context_precision", "g_eval",
    # N1 (cycle 10): the judged RAG metrics of `evals.metrics_rag` (default params; noise sensitivity in
    # `relevant` mode, where lower is better: the agreement statistics do not depend on the direction).
    "context_recall", "factual_correctness", "noise_sensitivity",
    # N2 (cycle 10): the conversation metrics of `evals.metrics_agent` (the goal is the reference).
    "agent_goal_accuracy", "knowledge_retention", "role_adherence", "conversation_completeness",
)
CONVERSATION_METRICS = frozenset(CALIBRATION_METRICS[-4:])
# Kappa compares bands of the 0..1 scale: [0, .2), [.2, .4), [.4, .6), [.6, .8), [.8, 1].
BANDS = 5
DEFAULT_G_EVAL_CRITERIA = (
    "Correctness and helpfulness: the output answers the input accurately, consistently with the "
    "expected output when one is given, without inventing facts."
)
MAX_CRITERIA_CHARS = 2_000
MAX_REASON_CHARS = 200
# A rank correlation over fewer pairs than this is noise; it is reported as None.
MIN_PAIRS = 3
# Metrics whose value also depends on the embedder (same set as `evals.runner.EMBEDDER_METRIC_TYPES`; not
# imported from there because this module stays free of the database layer).
EMBEDDER_METRICS = frozenset({"answer_relevancy"})


# --------------------------------------------------------------------------- cases


@dataclass
class CalibrationCase:
    item_key: str
    input: dict[str, Any]
    output: str
    expected: str | None
    contexts: list[str]
    labels: dict[str, float]
    criteria: str | None = None
    persona: str | None = None
    conversation: Any = None  # the item's recorded turns, without the judged answer
    draft: bool = False
    invalid_labels: list[str] = field(default_factory=list)


def _label(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    if not math.isfinite(value) or not 0.0 <= value <= 1.0:
        return None
    return value


def parse_case(item: dict[str, Any]) -> CalibrationCase | None:
    """The calibration case of a commit item (`item_key`, `input`, `expected_output`, `context`,
    `metadata`), or None when the item carries no `metadata.calibration` block.

    A label that is not a finite number in 0..1, or names an unknown metric, is left out and listed
    in `invalid_labels` (so the set's owner can see it), never coerced."""
    meta = item.get("metadata") or {}
    block = meta.get("calibration") if isinstance(meta, dict) else None
    if not isinstance(block, dict):
        return None
    output = block.get("output")
    if not isinstance(output, str):
        return None
    labels: dict[str, float] = {}
    invalid: list[str] = []
    raw_labels = block.get("labels")
    for name, raw in (raw_labels.items() if isinstance(raw_labels, dict) else ()):
        value = _label(raw)
        if name in CALIBRATION_METRICS and value is not None:
            labels[name] = value
        else:
            invalid.append(str(name)[:64])
    criteria = block.get("criteria")
    if not isinstance(criteria, str) or not criteria.strip():
        criteria = None
    else:
        criteria = criteria.strip()[:MAX_CRITERIA_CHARS]
    persona = block.get("persona")
    persona = persona.strip()[:MAX_CRITERIA_CHARS] if isinstance(persona, str) and persona.strip() else None
    if persona is None and labels.pop("role_adherence", None) is not None:
        invalid.append("role_adherence")  # nothing to adhere to
    raw_input = item.get("input")
    contexts = item.get("context")
    return CalibrationCase(
        item_key=str(item.get("item_key") or ""),
        input=raw_input if isinstance(raw_input, dict) else {"input": str(raw_input or "")},
        output=output,
        expected=item.get("expected_output") if isinstance(item.get("expected_output"), str) else None,
        contexts=[c for c in contexts if isinstance(c, str)] if isinstance(contexts, list) else [],
        labels=labels,
        criteria=criteria,
        persona=persona,
        conversation=item.get("conversation"),
        draft=block.get("draft") is True,
        invalid_labels=sorted(invalid),
    )


# --------------------------------------------------------------------------- statistics


def band(value: float, bands: int = BANDS) -> int:
    """Band index of a 0..1 value (the top edge belongs to the last band)."""
    return min(int(value * bands), bands - 1)


def _ranks(values: Sequence[float]) -> list[float]:
    """Ranks starting at 1, ties get the mean of the ranks they span."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        mean_rank = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = mean_rank
        i = j + 1
    return ranks


def _pearson(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx == 0 or syy == 0:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
    return sxy / math.sqrt(sxx * syy)


def spearman(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    """Spearman's rho (Pearson over tie-averaged ranks). None with fewer than `MIN_PAIRS` pairs or
    when either side is constant (the correlation is undefined, not zero)."""
    if len(xs) != len(ys):
        raise ValueError("spearman needs paired values")
    if len(xs) < MIN_PAIRS:
        return None
    rho = _pearson(_ranks(xs), _ranks(ys))
    return None if rho is None else max(min(rho, 1.0), -1.0)


def weighted_kappa(xs: Sequence[float], ys: Sequence[float], bands: int = BANDS) -> float | None:
    """Cohen's kappa with quadratic weights over the bands of two 0..1 raters. None with fewer than
    `MIN_PAIRS` pairs or when the expected disagreement is zero (both raters use a single band)."""
    if len(xs) != len(ys):
        raise ValueError("weighted_kappa needs paired values")
    n = len(xs)
    if n < MIN_PAIRS:
        return None
    a = [band(x, bands) for x in xs]
    b = [band(y, bands) for y in ys]
    observed = [[0.0] * bands for _ in range(bands)]
    for i, j in zip(a, b, strict=True):
        observed[i][j] += 1
    row = [sum(r) for r in observed]
    col = [sum(observed[i][j] for i in range(bands)) for j in range(bands)]
    denom = (bands - 1) ** 2
    num_o = num_e = 0.0
    for i in range(bands):
        for j in range(bands):
            w = (i - j) ** 2 / denom
            num_o += w * observed[i][j]
            num_e += w * row[i] * col[j] / n
    if num_e == 0:
        return None
    return 1.0 - num_o / num_e


def mean_absolute_error(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    if len(xs) != len(ys):
        raise ValueError("mean_absolute_error needs paired values")
    if not xs:
        return None
    return sum(abs(x - y) for x, y in zip(xs, ys, strict=True)) / len(xs)


# --------------------------------------------------------------------------- provenance


def _prompt_material(judge: Any) -> dict[str, Any]:
    if isinstance(judge, judge_module.HeuristicJudge):
        return {
            "kind": "heuristic",
            "support_threshold": judge.support_threshold,
            "relevance_threshold": judge.relevance_threshold,
        }
    return {
        "kind": getattr(judge, "kind", type(judge).__name__),
        "system": judge_module._SYSTEM,
        "prompts": [
            judge_module._STATEMENTS_PROMPT,
            judge_module._VERIFY_PROMPT,
            judge_module._QUESTIONS_PROMPT,
            judge_module._CHUNK_PROMPT,
            judge_module._RATE_PROMPT,
        ],
        "params": getattr(judge, "params", {}),
        "parse_retries": getattr(judge, "parse_retries", 0),
        "logprobs": getattr(judge, "logprobs", False),
    }


def embedder_identity(embedder: Any) -> dict[str, Any] | None:
    """What decides the embedder's vectors: its type, the model it really asks for (for `OllamaEmbedder`
    with `model=None`, the operator's `MATRIX_LOCAL_EMBED_MODEL`, via `resolved_model()`) and, for the
    hashing embedder, its dimension. None without an embedder."""
    if embedder is None:
        return None
    resolve = getattr(embedder, "resolved_model", None)
    model = resolve() if callable(resolve) else getattr(embedder, "model", None)
    out: dict[str, Any] = {"type": type(embedder).__name__, "model": model or None}
    dim = getattr(embedder, "dim", None)
    if isinstance(dim, int):
        out["dim"] = dim
    return out


def judge_prompt_hash(judge: Any, embedder: Any = None, metric_types: Iterable[str] = ()) -> str | None:
    """SHA-256 of what the judge is asked (system message, step prompts, request parameters, retries)
    plus the default G-Eval criteria; for the heuristic, of its thresholds. When `metric_types` holds a
    metric that also depends on the embedder (`answer_relevancy`), the embedder's identity is part of it
    too (`embedder_identity`): the same prompts with another embedding model give other numbers. The prompts of
    the conversation metrics are part of it only when one of them is measured, so older hashes still compare. The
    judge's model name is not part of it (`judge_model` is stored next to it). None without a judge."""
    if judge is None:
        return None
    material: dict[str, Any] = {"judge": _prompt_material(judge), "default_g_eval_criteria": DEFAULT_G_EVAL_CRITERIA}
    if EMBEDDER_METRICS.intersection(metric_types):
        material["embedder"] = embedder_identity(embedder)
    if CONVERSATION_METRICS.intersection(metric_types):
        material["conversation"] = [judge_module.CONVERSATION_POINTS, judge_module.CONVERSATION_CHECKS,
                                    judge_module._POINTS_PROMPT, judge_module._CONVERSATION_PROMPT]
    blob = json.dumps(material, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


# --------------------------------------------------------------------------- run


@dataclass
class CaseRow:
    """One labeled (case, metric): the human label next to what the judge said."""

    item_key: str
    metric: str
    human: float
    judge: float | None
    not_evaluated: bool
    error: bool
    ms: float
    reason: str
    # The judge's own words (G-Eval justification), sanitized: never in `reason` (Z1 of cycle 5).
    judge_text: str | None = None

    @property
    def scored(self) -> bool:
        return self.judge is not None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "item_key": self.item_key,
            "metric": self.metric,
            "human": self.human,
            "judge": self.judge,
            "not_evaluated": self.not_evaluated,
            "error": self.error,
            "ms": round(self.ms, 3),
            "reason": self.reason,
        }
        if self.judge_text:
            out["judge_text"] = self.judge_text
        if self.judge is not None:
            out["abs_error"] = round(abs(self.judge - self.human), 6)
            out["human_band"] = band(self.human)
            out["judge_band"] = band(self.judge)
        return out


def _metric_for(metric_type: str, case: CalibrationCase) -> Metric:
    if metric_type == "g_eval":
        return build_metric({"type": "g_eval", "params": {"criteria": case.criteria or DEFAULT_G_EVAL_CRITERIA}})
    if metric_type == "role_adherence":
        return build_metric({"type": metric_type, "params": {"persona": case.persona}})
    return build_metric({"type": metric_type})


def _clean(value: float | None) -> float | None:
    if value is None:
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def calibrate(
    cases: Iterable[CalibrationCase],
    metric_types: Sequence[str],
    deps: EvalDeps,
    *,
    budget: Callable[[], AbstractContextManager[Any]] | None = None,
    lost: Callable[[], bool] | None = None,
    clock: Callable[[], float] = time.perf_counter,
) -> list[CaseRow]:
    """Run the judge on every (case, metric) the case has a human label for, in order.

    `budget()` opens the time budget of one (case, metric) (`evals.budget.judge_budget`); `lost()`
    says the job lease is gone, which stops the run with `JudgeCancelled` (nothing is recorded).
    Sequential on purpose: the time per case is the judge's own time, not a share of a thread pool,
    and with a deterministic judge the rows come out the same on every run."""
    unknown = [m for m in metric_types if m not in CALIBRATION_METRICS]
    if unknown:
        raise ValueError(f"not a judge metric: {unknown}")
    rows: list[CaseRow] = []
    for case in cases:
        for metric_type in metric_types:
            if metric_type not in case.labels:
                continue
            if lost is not None and lost():
                raise JudgeCancelled("job lease lost")
            metric = _metric_for(metric_type, case)
            eval_case = EvalCase(input=case.input, output=case.output, expected=case.expected,
                                 contexts=list(case.contexts))
            eval_case.conversation = answered_conversation(
                case.conversation, case_question(eval_case) or "", case.output
            )
            started = clock()
            with budget() if budget is not None else nullcontext():
                result = evaluate_case([metric], eval_case, deps)[metric.name]
            elapsed_ms = (clock() - started) * 1000.0
            details = result.details or {}
            rows.append(CaseRow(
                item_key=case.item_key,
                metric=metric_type,
                human=case.labels[metric_type],
                judge=_clean(result.value),
                not_evaluated=bool(details.get("not_evaluated")),
                error=bool(details.get("error")),
                ms=max(elapsed_ms, 0.0),
                reason=(result.reason or "")[:MAX_REASON_CHARS],
                judge_text=details.get("judge_text") or None,
            ))
    return rows


def summarize_metric(rows: Sequence[CaseRow]) -> dict[str, Any]:
    """Agreement of one metric: pairs where the judge gave a value; the others are counted apart."""
    pairs = [r for r in rows if r.judge is not None]
    human = [r.human for r in pairs]
    judged = [float(r.judge) for r in pairs if r.judge is not None]
    labeled = len(rows)
    not_evaluated = sum(r.not_evaluated for r in rows)
    errors = sum(r.error for r in rows)
    not_applicable = sum(1 for r in rows if r.judge is None and not r.not_evaluated and not r.error)

    def rounded(value: float | None) -> float | None:
        return None if value is None else round(value, 6)

    return {
        "labeled": labeled,
        "pairs": len(pairs),
        "not_evaluated": not_evaluated,
        "not_evaluated_rate": rounded(not_evaluated / labeled) if labeled else None,
        "errors": errors,
        "not_applicable": not_applicable,
        "spearman": rounded(spearman(human, judged)),
        "weighted_kappa": rounded(weighted_kappa(human, judged)),
        "mae": rounded(mean_absolute_error(human, judged)),
        "mean_ms_per_case": rounded(sum(r.ms for r in rows) / labeled) if labeled else None,
    }


def summarize(rows: Sequence[CaseRow], metric_types: Sequence[str]) -> dict[str, dict[str, Any]]:
    return {m: summarize_metric([r for r in rows if r.metric == m]) for m in metric_types}
