"""Offline experiment runner: dataset items x variants -> provider call -> metrics (spec section 4).

Provider calls run in a bounded thread pool and touch no database state; the caller's session
persists the results. Security: provider/judge keys come only from the environment (see
`evals.providers`); per-cell errors keep only the sanitized `ProviderError` text or an exception
type name, never a traceback or request body.
"""

from __future__ import annotations

import json
import logging
import math
import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from matrix_server.domain.conversation import (
    Turn,
    answered_conversation,
    clean_conversation,
    clean_tool_calls,
)
from matrix_server.egress.local_models import resolve_local_model_base_url
from matrix_server.evals.agent_details import agent_details
from matrix_server.evals.budget import JudgeCancelled, judge_budget
from matrix_server.evals.budget import monotonic as budget_clock
from matrix_server.evals.code_sandbox import run_check
from matrix_server.evals.judge import HeuristicJudge, LLMJudge
from matrix_server.evals.judge_audit import record_judge_calls
from matrix_server.evals.metrics import EvalCase, EvalDeps, Metric, build_metric, evaluate_case
from matrix_server.evals.providers import (
    DEFAULT_LOCAL_JUDGE_MODEL,
    HashingEmbedder,
    OllamaEmbedder,
    OpenAIEmbedder,
    ProviderError,
    get_provider,
)
from matrix_server.prompts import VARIABLE_RE
from matrix_server.storage.db import utcnow
from matrix_server.storage.models import DatasetItem, Experiment, ExperimentResult, PromptVersion
from matrix_server.storage.text import storable_text
from matrix_server.workers.context import JobLost, lost_event

log = logging.getLogger(__name__)

REGRESSION_DELTA = 0.1
DEFAULT_CONCURRENCY = 4
MAX_CONCURRENCY = 32
MAX_CELL_ERROR_CHARS = 500
DEFAULT_MAX_CELLS = 5000
MAX_FAILURE_REASON_CHARS = 200
# Faithfulness `details.statements` kept in a cell score (E3 review): at most this many rows, each text
# field cut to this length; `details.statements_total` says how many there were when rows were dropped.
MAX_STORED_STATEMENTS = 50
MAX_STATEMENT_CHARS = 1000
# Metric types scored by the judge: their cell scores carry `details.judge` (heuristic|llm).
JUDGE_METRIC_TYPES = frozenset({
    "faithfulness", "answer_relevancy", "context_precision", "g_eval",
    # N1 (cycle 10): the judged RAG metrics of `evals.metrics_rag`.
    "context_recall", "noise_sensitivity", "factual_correctness",
    # N2 (cycle 10): the conversation metrics of `evals.metrics_agent`. `tool_call_accuracy` and `dag` use the
    # judge only with some params (`Metric.uses_judge`): ask `is_judged`, not this set.
    "agent_goal_accuracy", "knowledge_retention", "role_adherence", "conversation_completeness",
})
# Deterministic metrics whose structured `details` are still stored for the web (no judge provenance).
DETAIL_METRIC_TYPES = frozenset({"context_entities_recall"})
MAX_STORED_ENTITIES = 100
# Metrics whose `details` also have the N2 shapes (`evals.agent_details`), judged or not.
AGENT_METRIC_TYPES = frozenset({
    "tool_call_accuracy", "dag",
    "agent_goal_accuracy", "knowledge_retention", "role_adherence", "conversation_completeness",
})
# Extra per-statement fields the RAG metrics write (side of factual correctness, verdicts of noise
# sensitivity); stored as booleans/short strings only.
_STATEMENT_BOOL_FIELDS = ("in_relevant", "in_irrelevant", "counted")
_STATEMENT_SIDES = frozenset({"output", "reference"})
# Scalar summary fields of the RAG metrics kept next to the statements.
_SUMMARY_FIELDS = ("precision", "recall", "beta")
# Reserved summary key for experiment-level facts (cells_total, cells_failed, partial, judge);
# every other key is a variant label.
SUMMARY_META_KEY = "_meta"
HEURISTIC_JUDGE_WARNING = (
    "using the offline heuristic judge: scores are for tests/demo only; set MATRIX_JUDGE_PROVIDER"
    " or a local model endpoint (MATRIX_LOCAL_MODEL_ENDPOINTS)"
)
# One retry of an unparseable answer from the local judge (ADR-018); then the metric is not_evaluated.
OLLAMA_JUDGE_PARSE_RETRIES = 1
# Cap on the local judge's answer: small models in JSON mode can emit whitespace until the deadline.
# A truncated answer does not parse, so it is retried and then not_evaluated, never scored.
OLLAMA_JUDGE_MAX_TOKENS = 768
# Time budgets for judge work (seconds): per cell (or online-eval job) and per experiment run.
DEFAULT_JUDGE_CELL_TIMEOUT_S = 300.0
DEFAULT_JUDGE_JOB_TIMEOUT_S = 7200.0

_heuristic_warned = False
_heuristic_warned_lock = threading.Lock()


def warn_heuristic_judge_once() -> None:
    """Log, once per process, that the default (unconfigured) judge is the offline heuristic."""
    global _heuristic_warned
    with _heuristic_warned_lock:
        if _heuristic_warned:
            return
        _heuristic_warned = True
    log.warning(HEURISTIC_JUDGE_WARNING)


def is_judged(metric: Metric) -> bool:
    """The metric's value depends on the judge, by its type or by its params."""
    return metric.type in JUDGE_METRIC_TYPES or metric.uses_judge


def judge_kind(deps: EvalDeps | None) -> str | None:
    """`heuristic` for the offline judge, `llm` for an LLM judge, None without a judge."""
    judge = deps.judge if deps is not None else None
    if judge is None:
        return None
    return "heuristic" if isinstance(judge, HeuristicJudge) else "llm"


def judge_model(deps: EvalDeps | None) -> str | None:
    """The LLM judge's model; None for the heuristic or without a judge."""
    if judge_kind(deps) != "llm":
        return None
    return getattr(deps.judge, "model", None)


# Metrics whose value also depends on the embedder (not only on the judge).
EMBEDDER_METRIC_TYPES = frozenset({"answer_relevancy"})


def judge_provenance(deps: EvalDeps | None, metric_type: str | None = None) -> dict[str, Any]:
    """`{judge_kind, judge_model, simulated}`: who judged, on every judged result.

    With `metric_type`, a metric that also needs the embedder is `simulated` when the embedder is
    the lexical `HashingEmbedder`, even under an LLM judge (ADR-018 §3: a value that is partly
    simulated is never shown as real)."""
    kind = judge_kind(deps)
    simulated = kind == "heuristic"
    if (kind == "llm" and metric_type in EMBEDDER_METRIC_TYPES
            and isinstance(getattr(deps, "embedder", None), HashingEmbedder)):
        simulated = True
    return {"judge_kind": kind, "judge_model": judge_model(deps), "simulated": simulated}


def with_provenance(scores: dict[str, Any] | None) -> dict[str, Any]:
    """Stored cell scores with the provenance fields; cells written before E2 only carry
    `details.judge`, from which they are derived (their model was never stored)."""
    out: dict[str, Any] = {}
    for name, score in (scores or {}).items():
        kind = (score.get("details") or {}).get("judge") if "judge_kind" not in score else None
        if kind:
            score = {**score, "judge_kind": kind, "judge_model": None, "simulated": kind == "heuristic"}
        out[name] = score
    return out


def _env_seconds(name: str, default: float) -> float:
    try:
        value = float((os.environ.get(name) or "").strip() or default)
    except ValueError:
        return default
    return value if math.isfinite(value) and value > 0 else default


def judge_cell_timeout() -> float:
    """`MATRIX_JUDGE_CELL_TIMEOUT_S`: judge time per experiment cell or online-eval job."""
    return _env_seconds("MATRIX_JUDGE_CELL_TIMEOUT_S", DEFAULT_JUDGE_CELL_TIMEOUT_S)


def judge_job_timeout() -> float:
    """`MATRIX_JUDGE_JOB_TIMEOUT_S`: after this long in one experiment run, no more judge calls."""
    return _env_seconds("MATRIX_JUDGE_JOB_TIMEOUT_S", DEFAULT_JUDGE_JOB_TIMEOUT_S)


class ExperimentConfigError(ValueError):
    """Systemic, user-facing problem (message is safe to store on the experiment)."""


# --- configuration --------------------------------------------------------------


def concurrency() -> int:
    raw = os.environ.get("MATRIX_EXPERIMENT_CONCURRENCY", "")
    try:
        value = int(raw) if raw.strip() else DEFAULT_CONCURRENCY
    except ValueError:
        value = DEFAULT_CONCURRENCY
    return max(1, min(value, MAX_CONCURRENCY))


def max_cells() -> int:
    """Upper bound on items x variants per experiment (`MATRIX_MAX_EXPERIMENT_CELLS`, default 5000)."""
    raw = os.environ.get("MATRIX_MAX_EXPERIMENT_CELLS", "")
    try:
        value = int(raw) if raw.strip() else DEFAULT_MAX_CELLS
    except ValueError:
        value = DEFAULT_MAX_CELLS
    return max(1, value)


def default_judge_provider() -> str:
    """Judge provider when none is configured (ADR-018): `ollama` when the operator's local model
    server is usable (`MATRIX_LOCAL_LLM_URL` listed in `MATRIX_LOCAL_MODEL_ENDPOINTS`), else `fake`
    (offline heuristic). The server is not probed here: if it is down, the judge's calls fail
    visibly instead of silently falling back to the heuristic."""
    return "ollama" if resolve_local_model_base_url() is not None else "fake"


def resolve_judge_deps(
    provider: str | None,
    model: str | None,
    *,
    provider_factory: Callable[..., Any] = get_provider,
    openai_embedder: Callable[..., Any] = OpenAIEmbedder,
) -> EvalDeps:
    """Judge + embedder for offline experiments and online evals (the one shared resolution).

    `provider` empty means the default (`default_judge_provider()`); `fake` is the offline
    heuristic. `ollama` asks for `format: "json"`, retries one unparseable answer and defaults the
    model to `DEFAULT_LOCAL_JUDGE_MODEL`; its embedder is the local `OllamaEmbedder`. Endpoints come
    only from the operator's environment (`judge_base_url()`, `MATRIX_LOCAL_*`), never from callers.
    The factories are parameters so each call site keeps its own patchable names.
    """
    configured = (provider or "").strip().lower()
    name = configured or default_judge_provider()
    if name == "fake":
        if not configured:
            warn_heuristic_judge_once()
        return EvalDeps(judge=HeuristicJudge(), embedder=HashingEmbedder(), run_code=run_check)
    model_name = (model or "").strip()
    if not model_name and name == "ollama":
        model_name = DEFAULT_LOCAL_JUDGE_MODEL
    if not model_name:
        raise ExperimentConfigError("MATRIX_JUDGE_MODEL must be set when MATRIX_JUDGE_PROVIDER is not 'fake'")
    try:
        llm = provider_factory(name, **_provider_opts(name, judge_base_url()))
    except ValueError as exc:
        raise ExperimentConfigError(f"invalid judge provider: {name!r}") from exc
    embedder: Any
    if name == "openai":
        embed_model = (os.environ.get("MATRIX_EMBEDDING_MODEL") or "").strip()
        kw: dict[str, Any] = {"base_url": judge_base_url()}
        if embed_model:
            kw["model"] = embed_model
        embedder = openai_embedder(**kw)
    elif name == "ollama":
        embedder = OllamaEmbedder()
    else:
        embedder = HashingEmbedder()
    if name == "ollama":
        judge = LLMJudge(
            llm,
            model_name,
            params={"format": "json", "max_tokens": OLLAMA_JUDGE_MAX_TOKENS},
            parse_retries=OLLAMA_JUDGE_PARSE_RETRIES,
        )
    else:
        judge = LLMJudge(llm, model_name)
    return EvalDeps(judge=judge, embedder=embedder, run_code=run_check)


def build_eval_deps() -> EvalDeps:
    """Judge/embedder from `MATRIX_JUDGE_PROVIDER` / `MATRIX_JUDGE_MODEL` (see `resolve_judge_deps`)."""
    return resolve_judge_deps(
        os.environ.get("MATRIX_JUDGE_PROVIDER"),
        os.environ.get("MATRIX_JUDGE_MODEL"),
        provider_factory=get_provider,
        openai_embedder=OpenAIEmbedder,
    )


def _env_url(name: str) -> str | None:
    value = (os.environ.get(name) or "").strip()
    return value or None


def _openai_base_url() -> str | None:
    """`MATRIX_OPENAI_BASE_URL`: OpenAI-compatible endpoint for experiment cells and judges."""
    return _env_url("MATRIX_OPENAI_BASE_URL")


def judge_base_url() -> str | None:
    """Judge/embedder endpoint (offline experiments and online evals): `MATRIX_JUDGE_BASE_URL` when
    set (judge-specific override), else `MATRIX_OPENAI_BASE_URL`."""
    return _env_url("MATRIX_JUDGE_BASE_URL") or _openai_base_url()


def _provider_opts(provider: str, base_url: str | None = None) -> dict[str, Any]:
    # base_url is operator configuration (env), never request input: avoids SSRF via the API.
    base_url = base_url if base_url is not None else _openai_base_url()
    if provider == "openai" and base_url:
        return {"base_url": base_url}
    return {}


# --- prompt rendering -------------------------------------------------------------


def _var_value(value: Any) -> str:
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return str(value)


def _render(text: str, variables: dict[str, Any], missing: list[str]) -> str:
    def sub(match: Any) -> str:
        key = match.group(1)
        if key not in variables:
            if key not in missing:
                missing.append(key)
            return ""
        return _var_value(variables[key])

    return VARIABLE_RE.sub(sub, text)


def input_text(item_input: dict[str, Any]) -> str:
    for key in ("question", "query", "input"):
        if isinstance(item_input.get(key), str):
            return item_input[key]
    return _var_value(item_input)


def render_messages(prompt_type: str, template: Any, item_input: dict[str, Any]) -> tuple[list[dict], list[str]]:
    """Messages for the provider plus the variables that were missing from the item input.

    Templates without any `{{var}}` get the item input appended as the user message (a text
    template then acts as the system instruction)."""
    missing: list[str] = []
    variables = item_input if isinstance(item_input, dict) else {"input": item_input}
    if prompt_type == "text":
        has_vars = bool(VARIABLE_RE.search(template))
        rendered = _render(template, variables, missing)
        if has_vars:
            return [{"role": "user", "content": rendered}], missing
        return [{"role": "system", "content": rendered}, {"role": "user", "content": input_text(variables)}], []
    has_vars = any(VARIABLE_RE.search(m["content"]) for m in template)
    messages = [{"role": m["role"], "content": _render(m["content"], variables, missing)} for m in template]
    if not has_vars:
        messages.append({"role": "user", "content": input_text(variables)})
    return messages, missing


def _as_text(turn: Turn) -> dict[str, str]:
    """A recorded turn as a chat message every provider takes: tool calls and results go as marked text (the
    native forms need call ids, which differ by provider and are not recorded)."""
    if turn["role"] == "tool":
        return {"role": "user", "content": f"[tool result]\n{turn['content']}"}
    calls = [f"[tool call] {c['name']}({_var_value(c['arguments'])})" for c in turn.get("tool_calls") or []]
    return {"role": turn["role"], "content": "\n".join([*([turn["content"]] if turn["content"] else []), *calls])}


def with_history(messages: list[dict], conversation: list[Turn] | None) -> list[dict]:
    """The rendered prompt inside the item's recorded conversation (N2, cycle 10).

    The prompt's last user message is the turn being answered. When the conversation ends with the user (or with
    tool results), that message takes the place of the conversation's last user turn; when it ends with the
    assistant, the message is the next turn. The conversation's own system turns are left out: the variant's
    prompt decides the instructions."""
    turns = [t for t in conversation or [] if t["role"] != "system"]
    if not turns:
        return messages
    before, after = turns, []
    if turns[-1]["role"] != "assistant":
        last_user = max((i for i, t in enumerate(turns) if t["role"] == "user"), default=None)
        if last_user is not None:
            before, after = turns[:last_user], turns[last_user + 1 :]
    at = max((i for i, m in enumerate(messages) if m["role"] == "user"), default=len(messages))
    return [*messages[:at], *map(_as_text, before), *messages[at:], *map(_as_text, after)]


# --- execution -------------------------------------------------------------------


@dataclass
class ResolvedVariant:
    label: str
    prompt_type: str
    template: Any
    provider: str
    model: str
    params: dict[str, Any] = field(default_factory=dict)
    # A1: the variant calls the tag that serves a registry version (bound in this project, checked again when
    # the run starts), which the provider then accepts beside the operator-approved models.
    served: bool = False


@dataclass
class CellResult:
    item_id: str
    variant: str
    output: str | None = None
    latency_ms: float | None = None
    cost_usd: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    tool_calls: list[dict[str, Any]] | None = None  # what the variant asked to call; None when not known
    error: str | None = None
    scores: dict[str, Any] = field(default_factory=dict)
    failed: bool = False  # the provider call failed: no output, scores n/a


def _na_scores(metrics: list[Metric], reason: str) -> dict[str, Any]:
    reason = storable_text(reason) or ""
    return {m.name: {"value": None, "passed": None, "reason": reason} for m in metrics}


def _clean_number(value: float | None) -> float | None:
    return value if value is None or math.isfinite(value) else None


def _score_dict(result: Any) -> dict[str, Any]:
    return {"value": _clean_number(result.value), "passed": result.passed, "reason": storable_text(result.reason)}


def _stored_details(kind: str | None, details: dict[str, Any]) -> dict[str, Any]:
    """`{"judge": kind}` plus the metric's `statements` (faithfulness), capped for storage."""
    out: dict[str, Any] = {"judge": kind}
    statements = details.get("statements")
    if not isinstance(statements, list):
        return out
    rows = []
    for row in statements[:MAX_STORED_STATEMENTS]:
        if not isinstance(row, dict):
            continue
        rows.append({
            "statement": (storable_text(str(row.get("statement") or "")) or "")[:MAX_STATEMENT_CHARS],
            "supported": bool(row.get("supported")),
            "reason": (storable_text(str(row.get("reason") or "")) or "")[:MAX_STATEMENT_CHARS],
        })
    out["statements"] = rows
    total = details.get("statements_total")
    total = total if isinstance(total, int) and not isinstance(total, bool) else 0
    if max(total, len(statements)) > len(rows):
        out["statements_total"] = max(total, len(statements))
    _store_rag_fields(details, out)
    return out


def _store_rag_fields(details: dict[str, Any], out: dict[str, Any]) -> None:
    """The structured fields of the RAG metrics (N1, cycle 10), each with a fixed shape, for the web."""
    mode = details.get("mode")
    if mode in ("relevant", "irrelevant", "f1", "precision", "recall"):
        out["mode"] = mode
    for key in _SUMMARY_FIELDS:
        value = details.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            out[key] = float(value)
    relevance = details.get("relevance")
    if isinstance(relevance, list):
        out["relevance"] = [1 if v else 0 for v in relevance[:MAX_STORED_STATEMENTS]]
    if details.get("lower_is_better") is True:
        out["lower_is_better"] = True
    if details.get("truncated") is True:
        out["truncated"] = True
    raw = details.get("statements")
    for row, src in zip(out.get("statements") or [], [r for r in raw if isinstance(r, dict)] if isinstance(raw, list)
                        else [], strict=False):
        if src.get("side") in _STATEMENT_SIDES:
            row["side"] = src["side"]
        for key in _STATEMENT_BOOL_FIELDS:
            if key in src:
                row[key] = None if src[key] is None else bool(src[key])


def _stored_entities(details: dict[str, Any]) -> dict[str, Any]:
    """`details.entities` of context entities recall, capped for storage."""
    raw = details.get("entities")
    if not isinstance(raw, list):
        return {}
    rows = [{
        "entity": (storable_text(str(e.get("entity") or "")) or "")[:200],
        "kind": str(e.get("kind") or "")[:16],
        "found": bool(e.get("found")),
    } for e in raw[:MAX_STORED_ENTITIES] if isinstance(e, dict)]
    out: dict[str, Any] = {"entities": rows}
    if len(raw) > MAX_STORED_ENTITIES:
        out["entities_total"] = len(raw)
    return out


def run_cell(
    item: dict[str, Any],
    variant: ResolvedVariant,
    metrics: list[Metric],
    deps: EvalDeps,
    budget: Callable[[], AbstractContextManager[Any]] | None = None,
) -> CellResult:
    """One item x variant: the variant's call, then the metrics.

    `budget` (the judge's time budget) wraps only the metrics: the variant's own call keeps its
    timeout, so a judge deadline never turns a generation into a provider error. A judge or
    embedder that errors (down, 5xx, refused model) leaves its metric `not_evaluated`: it is not a
    failed verdict and must not count in pass_rate or regressions (ADR-018)."""
    cell = CellResult(item_id=item["id"], variant=variant.label)
    messages, missing = render_messages(variant.prompt_type, variant.template, item["input"])
    messages = with_history(messages, clean_conversation(item.get("conversation")))
    notes = [f"missing variables: {', '.join(missing)}"] if missing else []
    try:
        opts = _provider_opts(variant.provider)
        if variant.served:
            opts["served_models"] = (variant.model,)
        provider = get_provider(variant.provider, **opts)
        t0 = time.perf_counter()
        completion = provider.complete(messages, variant.model, dict(variant.params) or None)
        measured = (time.perf_counter() - t0) * 1000
    except ProviderError as exc:
        cell.error = "; ".join([*notes, str(exc)])[:MAX_CELL_ERROR_CHARS]
        cell.scores = _na_scores(metrics, "skipped: provider error")
        cell.failed = True
        return cell
    except Exception as exc:  # noqa: BLE001 - one cell must never sink the experiment
        log.warning("experiment cell failed: %s", type(exc).__name__)
        cell.error = "; ".join([*notes, f"provider call failed: {type(exc).__name__}"])[:MAX_CELL_ERROR_CHARS]
        cell.scores = _na_scores(metrics, "skipped: provider error")
        cell.failed = True
        return cell
    cell.output = storable_text(completion.text)
    cell.latency_ms = _clean_number(float(completion.latency_ms or measured))
    cell.cost_usd = _clean_number(float(completion.cost_usd or 0.0))
    cell.input_tokens = int(completion.input_tokens or 0)
    cell.output_tokens = int(completion.output_tokens or 0)
    cell.tool_calls = clean_tool_calls(completion.tool_calls)
    cell.error = "; ".join(notes) or None
    _score_cell(cell, item, metrics, deps, budget)
    return cell


def rescore_cell(
    item: dict[str, Any],
    source: Any,
    metrics: list[Metric],
    deps: EvalDeps,
    budget: Callable[[], AbstractContextManager[Any]] | None = None,
) -> CellResult:
    """One cell of a rejudged experiment: the stored output of `source` (an `ExperimentResult` of the
    experiment being rejudged) scored again with the current judge. The variant is not called again,
    so output, latency, cost and tokens are the source's; a source cell whose call failed stays failed."""
    cell = CellResult(
        item_id=source.item_id,
        variant=source.variant,
        output=source.output,
        latency_ms=source.latency_ms,
        cost_usd=source.cost_usd,
        input_tokens=source.input_tokens,
        output_tokens=source.output_tokens,
        tool_calls=clean_tool_calls(source.tool_calls),
        error=source.error,
    )
    if cell_errored(source):
        cell.scores = _na_scores(metrics, "skipped: provider error")
        cell.failed = True
        return cell
    _score_cell(cell, item, metrics, deps, budget)
    return cell


def _score_cell(
    cell: CellResult,
    item: dict[str, Any],
    metrics: list[Metric],
    deps: EvalDeps,
    budget: Callable[[], AbstractContextManager[Any]] | None,
) -> None:
    """The metrics of a cell that has an output, with the judge's provenance on judged metrics.

    `budget` (the judge's time budget) wraps only the metrics. A judge or embedder that errors (down,
    5xx, refused model) leaves its metric `not_evaluated`: it is not a failed verdict and must not count
    in pass_rate or regressions (ADR-018)."""
    case = EvalCase(
        input=item["input"],
        output=cell.output or "",
        expected=item["expected_output"],
        contexts=list(item["context"] or []),
        metadata=item.get("metadata") or {},
        latency_ms=cell.latency_ms,
        cost_usd=cell.cost_usd,
        conversation=answered_conversation(
            item.get("conversation"), input_text(item["input"]), cell.output or "", cell.tool_calls
        ),
        expected_tool_calls=clean_tool_calls(item.get("expected_tool_calls")),
        actual_tool_calls=cell.tool_calls,
    )
    with budget() if budget is not None else nullcontext():
        results = evaluate_case(metrics, case, deps)
    cell.scores = {name: _score_dict(r) for name, r in results.items()}
    redteam = [m.name for m in metrics if m.type == "redteam_defended"]
    for name in redteam:  # no judge, but an answer nobody could judge must show up against a baseline that passed
        if name in results and (results[name].details or {}).get("not_evaluated"):
            cell.scores[name]["not_evaluated"] = True
    for m in metrics:
        if m.name not in cell.scores:
            continue
        if getattr(m, "lower_is_better", False):
            cell.scores[m.name]["lower_is_better"] = True  # read by `find_regressions`
        if m.type in DETAIL_METRIC_TYPES:
            stored = _stored_entities(results[m.name].details or {})
            if stored:
                cell.scores[m.name]["details"] = stored
        if m.type in AGENT_METRIC_TYPES and not is_judged(m):
            details = results[m.name].details or {}
            if stored := agent_details(details):
                cell.scores[m.name]["details"] = stored
            if details.get("not_evaluated"):
                cell.scores[m.name]["not_evaluated"] = True
    if judge_kind(deps) is not None:
        for m in metrics:
            if is_judged(m) and m.name in cell.scores:
                provenance = judge_provenance(deps, m.type)
                details = results[m.name].details
                if details.get("error"):
                    reason = storable_text(f"not evaluated: judge {results[m.name].reason}") or ""
                    cell.scores[m.name] = {"value": None, "passed": None, "reason": reason}
                stored = {"judge": provenance["judge_kind"]} if details.get("error") else _stored_details(
                    provenance["judge_kind"], details
                )
                if m.type in AGENT_METRIC_TYPES and not details.get("error"):
                    stored.update(agent_details(details, stored.get("statements")))
                cell.scores[m.name].update(provenance, details=stored)
                if details.get("not_evaluated") or details.get("error"):
                    cell.scores[m.name]["not_evaluated"] = True


def resolve_variants(session: Session, exp: Experiment) -> list[ResolvedVariant]:
    out = []
    for v in exp.variants:
        prompt, model = v["prompt"], v["model"]
        if "template" in prompt:
            prompt_type, template = prompt.get("type", "text"), prompt["template"]
        else:
            pv = session.scalars(
                select(PromptVersion).where(
                    PromptVersion.project_id == exp.project_id,
                    PromptVersion.name == prompt["name"],
                    PromptVersion.version == prompt["version"],
                )
            ).first()
            if pv is None:
                raise ExperimentConfigError(f"prompt {prompt['name']!r} version {prompt['version']} not found")
            prompt_type, template = pv.type, pv.template
        served = False
        if model.get("served_version_id") is not None:
            served = _served_binding_holds(session, exp.project_id, model)
        out.append(
            ResolvedVariant(
                label=v["label"],
                prompt_type=prompt_type,
                template=template,
                provider=model["provider"],
                model=model["name"],
                params=dict(model.get("params") or {}),
                served=served,
            )
        )
    return out


def _served_binding_holds(session: Session, project_id: str, model: dict[str, Any]) -> bool:
    """A version evaluation's variant (A1): its tag is still what the version serves, else the run stops."""
    from matrix_server.mlops.evaluation import served_model_for
    from matrix_server.mlops.serving import ServingError

    try:
        tag = served_model_for(session, project_id, str(model["served_version_id"]), str(model.get("name") or ""))
    except ServingError as exc:  # the tag was recreated with other weights, or is gone (Z1, ciclo 9)
        raise ExperimentConfigError(str(exc)) from exc
    if model.get("provider") != "ollama" or tag is None:
        raise ExperimentConfigError(
            "the model version this evaluation targets is no longer served by that model; bind it again and "
            "evaluate again"
        )
    return True


def _is_simulated(score: dict[str, Any]) -> bool:
    if "simulated" in score:
        return bool(score["simulated"])
    return (score.get("details") or {}).get("judge") == "heuristic"


def _aggregate(scores: list[dict[str, Any]]) -> dict[str, Any]:
    """One metric of one variant. Real and simulated values are never averaged together: with both
    present, mean and pass_rate cover the real ones and `simulated_excluded` counts the rest."""
    judged = [with_provenance({"s": s})["s"] for s in scores]
    judged = [s for s in judged if s.get("judge_kind")]
    pool, excluded = scores, 0
    real = [s for s in scores if not _is_simulated(s)]
    fake = [s for s in scores if _is_simulated(s)]
    if fake and any(s.get("value") is not None or s.get("passed") is not None for s in real):
        pool, excluded = real, len(fake)
    values = [float(s["value"]) for s in pool if s.get("value") is not None]
    passes = [bool(s["passed"]) for s in pool if s.get("passed") is not None]
    out: dict[str, Any] = {
        "mean": sum(values) / len(values) if values else None,
        "pass_rate": sum(passes) / len(passes) if passes else None,
    }
    if judged:
        used = [s for s in judged if excluded == 0 or not _is_simulated(s)]
        kinds = {s["judge_kind"] for s in used}
        models = {s.get("judge_model") for s in used}
        out["judge_kind"] = kinds.pop() if len(kinds) == 1 else None
        out["judge_model"] = models.pop() if len(models) == 1 else None
        out["simulated"] = all(_is_simulated(s) for s in used)
        out["not_evaluated"] = sum(bool(s.get("not_evaluated")) for s in scores)
        if excluded:
            out["simulated_excluded"] = excluded
    elif skipped := sum(bool(s.get("not_evaluated")) for s in scores):
        out["not_evaluated"] = skipped  # a `dag` without a judge can also be left undecided (N2)
    return out


def summarize(results: list[Any], metric_names: list[str]) -> dict[str, dict[str, dict[str, Any]]]:
    """`{variant: {metric: {mean, pass_rate}}}`; mean over non-null values, pass_rate over non-null
    passed (a `not_evaluated` cell has neither). Judged metrics add their provenance and a
    `not_evaluated` count (see `_aggregate`).

    `run_experiment` adds the reserved `_meta` key (see `SUMMARY_META_KEY`)."""
    acc: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for r in results:
        per = acc.setdefault(r.variant, {name: [] for name in metric_names})
        for name, score in (r.scores or {}).items():
            per.setdefault(name, []).append(score)
    return {variant: {name: _aggregate(scores) for name, scores in per.items()} for variant, per in acc.items()}


def cell_errored(r: Any) -> bool:
    """The cell's provider call failed (no output, error recorded): its scores are n/a, not ok."""
    return bool(getattr(r, "error", None)) and getattr(r, "output", None) is None


def _incomparable_reason(prev: dict[str, Any], now: dict[str, Any]) -> str | None:
    """Why two judged values of one cell do not compare, or None when they do.

    `simulated`: one side came from the heuristic (or a lexical embedder) and the other from a model.
    `judge_model`: both from an LLM judge, but from different models (a baseline judged by
    qwen2.5:1.5b against a run judged by qwen2.5:7b after ADR-020; Z1 do ciclo 6, J-M4). A side
    without a recorded model (cells written before E2) is not assumed to differ."""
    if _is_simulated(prev) != _is_simulated(now):
        return "simulated"
    p, n = with_provenance({"s": prev})["s"], with_provenance({"s": now})["s"]
    if p.get("judge_kind") == "llm" and n.get("judge_kind") == "llm":
        pm, nm = p.get("judge_model"), n.get("judge_model")
        if pm and nm and pm != nm:
            return "judge_model"
    return None


def find_regressions(baseline: list[Any], current: list[Any]) -> list[dict[str, Any]]:
    """Cells (same item and variant label) where a metric went passed -> failed, dropped > 0.1, or
    had a baseline result and now errored (`errored: true`; an error is never "no regression")."""
    base = {(r.item_id, r.variant): r.scores or {} for r in baseline}
    out = []
    for r in current:
        before = base.get((r.item_id, r.variant))
        if before is None:
            continue
        errored = cell_errored(r)
        for metric, now in sorted((r.scores or {}).items()):
            prev = before.get(metric)
            if prev is None:
                continue
            pv, cv = prev.get("value"), now.get("value")
            reason = None if errored else _incomparable_reason(prev, now)
            if reason == "simulated":
                continue  # real vs simulated values do not compare (see `find_incomparable`)
            if not errored and now.get("not_evaluated") and pv is not None:
                out.append({"item_id": r.item_id, "variant": r.variant, "metric": metric,
                            "baseline": pv, "current": None, "errored": False, "not_evaluated": True})
                continue
            if reason == "judge_model":
                continue  # two judge models: the values do not compare (see `find_incomparable`)
            if errored:
                if prev.get("passed") is True or pv is not None:
                    out.append({"item_id": r.item_id, "variant": r.variant, "metric": metric,
                                "baseline": pv, "current": cv, "errored": True})
                continue
            failed = prev.get("passed") is True and now.get("passed") is False
            # A lower-is-better metric (noise sensitivity) regresses when its value goes up.
            lower = bool(now.get("lower_is_better") or prev.get("lower_is_better"))
            dropped = pv is not None and cv is not None and ((cv - pv) if lower else (pv - cv)) > REGRESSION_DELTA
            if failed or dropped:
                out.append({"item_id": r.item_id, "variant": r.variant, "metric": metric,
                            "baseline": pv, "current": cv, "errored": False})
    return out


def find_incomparable(baseline: list[Any], current: list[Any]) -> list[dict[str, Any]]:
    """Cells where the two sides were judged differently (heuristic against a model, or two different
    judge models): no regression is computed for them, and they are listed, with the `reason`, so that
    is not read as "no regression"."""
    base = {(r.item_id, r.variant): r.scores or {} for r in baseline}
    out = []
    for r in current:
        if cell_errored(r):
            continue
        before = base.get((r.item_id, r.variant)) or {}
        for metric, now in sorted((r.scores or {}).items()):
            prev = before.get(metric)
            reason = _incomparable_reason(prev, now) if prev is not None else None
            if reason == "judge_model" and now.get("not_evaluated"):
                reason = None  # reported by `find_regressions` as not evaluated, whoever judged before
            if reason is not None:
                out.append({"item_id": r.item_id, "variant": r.variant, "metric": metric, "reason": reason})
    return out


def _failure_reason(error: str | None) -> str:
    text = " ".join((error or "unknown error").split())
    if len(text) > MAX_FAILURE_REASON_CHARS:
        text = text[: MAX_FAILURE_REASON_CHARS - 3] + "..."
    return text


def _rejudge_tasks(session: Session, exp: Experiment, snapshots: list[dict[str, Any]]) -> list[tuple[dict[str, Any], Any]]:
    """The cells of a rejudged experiment: each stored result of the experiment it rejudges whose
    dataset item still exists (a deleted item has nothing to score against), with that item as it is now."""
    sources = session.scalars(
        select(ExperimentResult)
        .where(
            ExperimentResult.experiment_id == exp.rejudged_from_experiment_id,
            ExperimentResult.project_id == exp.project_id,
        )
        .order_by(ExperimentResult.variant, ExperimentResult.created_at, ExperimentResult.item_id)
    ).all()
    by_id = {item["id"]: item for item in snapshots}
    labels = {v.get("label") for v in exp.variants}
    tasks = [(by_id[r.item_id], r) for r in sources if r.item_id in by_id and r.variant in labels]
    if not tasks:
        raise ExperimentConfigError("the experiment being rejudged has no results left to score")
    if len(tasks) > max_cells():
        raise ExperimentConfigError(f"experiment has {len(tasks)} cells; the limit is {max_cells()}")
    return tasks


def run_experiment(session: Session, exp: Experiment, on_deps: Callable[[EvalDeps], None] | None = None) -> None:
    """Compute every (item, variant) cell and upsert results + summary in `session` (no commit).

    A rejudged experiment (`rejudged_from_experiment_id`) calls no variant: it scores the stored outputs of
    the experiment it rejudges with the current judge (`rescore_cell`).

    `on_deps` gets the judge deps as soon as they are built, so a caller can audit the judge's calls
    when the run fails afterwards (its transaction, and the audit row in it, is rolled back)."""
    items = session.scalars(
        select(DatasetItem)
        .where(DatasetItem.dataset_id == exp.dataset_id, DatasetItem.project_id == exp.project_id)
        .order_by(DatasetItem.created_at, DatasetItem.id)
    ).all()
    if not items:
        raise ExperimentConfigError("dataset has no items")
    try:
        metrics = [build_metric(spec) for spec in exp.metrics]
    except ValueError as exc:
        raise ExperimentConfigError(f"invalid metric: {exc}") from exc
    snapshots = [
        {"id": i.id, "input": i.input or {}, "expected_output": i.expected_output, "context": i.context or [],
         "conversation": i.conversation, "expected_tool_calls": i.expected_tool_calls,
         "metadata": i.metadata_ or {}}
        for i in items
    ]
    tasks: list[tuple[dict[str, Any], Any]]
    if exp.rejudged_from_experiment_id is None:
        variants = resolve_variants(session, exp)
        if len(items) * len(variants) > max_cells():
            raise ExperimentConfigError(
                f"experiment has {len(items) * len(variants)} cells (items x variants); the limit is {max_cells()}"
            )
        tasks = [(item, variant) for item in snapshots for variant in variants]
    else:
        tasks = _rejudge_tasks(session, exp, snapshots)
    deps = build_eval_deps()
    if on_deps is not None:
        on_deps(deps)
    # Inside a worker: once the job lease is lost, pending cells are skipped and the run stops.
    lost = lost_event()
    job_deadline = budget_clock() + judge_job_timeout()
    cell_timeout = judge_cell_timeout()

    def run(task: tuple[dict[str, Any], Any]) -> CellResult | None:
        if lost is not None and lost.is_set():
            return None
        item, target = task
        # The budget is opened inside the cell (pool threads do not inherit the caller's context),
        # around the metrics only.
        def budget() -> AbstractContextManager[Any]:
            return judge_budget(cell_timeout, deadline=job_deadline, cancel=lost)

        try:
            if isinstance(target, ResolvedVariant):
                return run_cell(item, target, metrics, deps, budget=budget)
            return rescore_cell(item, target, metrics, deps, budget=budget)
        except JudgeCancelled:
            return None

    with ThreadPoolExecutor(max_workers=min(concurrency(), len(tasks))) as pool:
        maybe_cells = list(pool.map(run, tasks))
    if lost is not None and lost.is_set():
        raise JobLost
    cells = [c for c in maybe_cells if c is not None]

    existing = {
        (r.item_id, r.variant): r
        for r in session.scalars(select(ExperimentResult).where(ExperimentResult.experiment_id == exp.id))
    }
    rows = []
    for cell in cells:
        row = existing.get((cell.item_id, cell.variant))
        if row is None:
            row = ExperimentResult(experiment_id=exp.id, project_id=exp.project_id,
                                   item_id=cell.item_id, variant=cell.variant)
            session.add(row)
        row.output = cell.output
        row.latency_ms = cell.latency_ms
        row.cost_usd = cell.cost_usd
        row.input_tokens = cell.input_tokens
        row.output_tokens = cell.output_tokens
        row.tool_calls = cell.tool_calls
        row.error = cell.error
        row.scores = cell.scores
        rows.append(row)
    computed = {(c.item_id, c.variant) for c in cells}
    for key, stale in existing.items():  # items deleted since a previous attempt
        if key not in computed:
            session.delete(stale)
    summary: dict[str, Any] = summarize(rows, [m.name for m in metrics])
    judged = any(is_judged(m) for m in metrics)
    provenance = judge_provenance(deps if judged else None)
    failed = [c for c in cells if c.failed]
    total = len(cells)
    summary[SUMMARY_META_KEY] = {
        "cells_total": total,
        "cells_failed": len(failed),
        "partial": 0 < len(failed) < total,
        "judge": judge_kind(deps),
        **provenance,
        "not_evaluated": sum(bool(s.get("not_evaluated")) for c in cells for s in c.scores.values()),
    }
    exp.summary = summary
    record_judge_calls(session, exp.project_id, deps, job_kind="experiment.run", target=f"experiment:{exp.id}")
    if total and len(failed) == total:
        # Every provider call failed (bad key, unknown model, provider down): not a finished run.
        # Recorded as a normal outcome (the job succeeds; no retry loop). Cell errors are sanitized.
        exp.status = "failed"
        exp.error = f"all {total} cells failed: {_failure_reason(failed[0].error)}"
    else:
        exp.status = "done"
        exp.error = None
    exp.finished_at = utcnow()
    session.flush()
