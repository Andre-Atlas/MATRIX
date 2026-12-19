"""Real text engine: EleutherAI `lm-evaluation-harness` on the local model server (ADR-016, L3).

The harness itself runs (task config, few-shot prompts, answer filters, metrics, stderr). Two things
are ours and keep it local:

- `MatrixLocalLM` is the harness `LM` that sends every request through the local egress client
  (`/v1/chat/completions` or `/v1/completions`), never through the harness' own `requests` calls;
- the datasets are small fixtures on disk (`fixtures/<name>/{train,test}.jsonl`) loaded with the
  `json` builder; the harness' built-in tasks (which download from the Hugging Face Hub) are not
  registered (`TaskManager(include_defaults=False)`) and the hub is switched to offline mode.

Fixtures (B1, Ciclo 9): `gsm8k_mini`, `ifeval_mini` (official IFEval format, scored by
`own_scoring`), `mcq_mini` (MMLU-Pro format) and `bbh_mini` (BBH format) run in the harness;
`code_mini` (HumanEval format) runs in the Docker sandbox (`code_engine`). All are our own small data
and every result says so (`catalog.OWN_FIXTURE_LABEL`). The official data sets are never downloaded:
an operator may point `MATRIX_BENCHMARK_DATA_DIR` at a directory that already holds files in the same
format (off by default; ADR-017, addendum B1).

The extra is optional: `uv sync --extra engines`. Without it `lm_eval_version()` is `None` and the
engine reports `EngineUnavailable` (the run falls back to the labelled simulation).

The local server returns no prompt log-probabilities (`echo`/`logprobs` are ignored by Ollama), so
`loglikelihood` tasks are not supported: only `generate_until`.
"""

from __future__ import annotations

import contextlib
import importlib.metadata
import importlib.util
import math
import os
import tempfile
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from matrix_server.benchmarks import own_scoring
from matrix_server.benchmarks.catalog import (
    OWN_FIXTURE_LABEL,
    REAL_ENGINE_FIXTURES,
    TASK_CATALOG,
    BenchmarkTaskDef,
)
from matrix_server.benchmarks.errors import EngineUnavailable, RealEngineError
from matrix_server.benchmarks.local_engine import (
    MAX_FEWSHOT,
    MAX_OUTPUT_TOKENS,
    LocalModelSession,
    RealRunConfig,
    RunControl,
    ensure_answered,
    percentile,
)
from matrix_server.storage.models import BenchmarkRun, BenchmarkTaskResult

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
# catalog task -> fixture directory (test.jsonl, train.jsonl when the task takes few-shot examples).
# Own, original problems. `humaneval` is listed here too but runs in the sandbox (`CODE_FIXTURES`).
TEXT_FIXTURES: dict[str, str] = {
    name: fixture
    for name, fixture in REAL_ENGINE_FIXTURES.items()
    if TASK_CATALOG[name].suite == "lm_eval"
}
CODE_FIXTURES: dict[str, str] = {name: f for name, f in TEXT_FIXTURES.items() if name == "humaneval"}
# Off by default: a directory where the operator placed data in the fixtures' format (`<fixture>/test.jsonl`).
# The server never downloads it (the official data sets wait for the owner's approval).
DATA_DIR_ENV = "MATRIX_BENCHMARK_DATA_DIR"
OPERATOR_DATA_LABEL = (
    "dados do operador em MATRIX_BENCHMARK_DATA_DIR, avaliados pelo protocolo reduzido do MATRIX: "
    "não comparável com números publicados"
)
MAX_EXAMPLES = 3
_EXAMPLE_CHARS = 200
_OFFLINE_ENV = {
    "HF_HUB_OFFLINE": "1",
    "HF_DATASETS_OFFLINE": "1",
    "TRANSFORMERS_OFFLINE": "1",
    "HF_HUB_DISABLE_TELEMETRY": "1",
    "TQDM_DISABLE": "1",
}


def lm_eval_version() -> str | None:
    """Installed `lm-eval` version, or None when the optional `engines` extra is not installed."""
    if importlib.util.find_spec("lm_eval") is None:
        return None
    try:
        return importlib.metadata.version("lm-eval")
    except importlib.metadata.PackageNotFoundError:
        return None


def data_directory(fixture: str) -> tuple[Path, str]:
    """Where a fixture's files are read from: the operator's `MATRIX_BENCHMARK_DATA_DIR/<fixture>` when
    that directory holds a `test.jsonl`, else the bundled fixture. Returns (directory, source)."""
    raw = os.environ.get(DATA_DIR_ENV, "").strip()
    if raw:
        candidate = (Path(raw).expanduser() / fixture).resolve()
        if (candidate / "test.jsonl").is_file():
            return candidate, "operator"
    return FIXTURES_DIR / fixture, "bundled"


def fixture_label(source: str) -> str:
    return OPERATOR_DATA_LABEL if source == "operator" else OWN_FIXTURE_LABEL


def unsupported_reason(task: BenchmarkTaskDef, run: BenchmarkRun) -> str | None:
    """Why the real engine cannot run this task (a labelled simulation is used instead), or None."""
    if task.name not in TEXT_FIXTURES:
        return f"task '{task.name}' has no local fixture for the real engine (supported: {', '.join(sorted(TEXT_FIXTURES))})"
    if run.eval_mode != "generate_until":
        return (
            f"eval_mode '{run.eval_mode}' needs prompt log-probabilities, which the local model "
            "server does not return (only generate_until is supported)"
        )
    if task.name in CODE_FIXTURES:
        from matrix_server.benchmarks import code_engine

        return code_engine.unsupported_reason(task, run)
    max_fewshot = HARNESS_FIXTURES[task.name].max_fewshot
    if run.num_fewshot > max_fewshot:
        return f"num_fewshot {run.num_fewshot} is above the {max_fewshot} the fixture supports"
    if lm_eval_version() is None:
        return "lm-eval is not installed (uv sync --extra engines)"
    return None


def task_run_config(task: BenchmarkTaskDef, cfg: RealRunConfig, run: BenchmarkRun) -> RealRunConfig:
    """The run options for one task: without an explicit `runner_config.max_tokens` each fixture uses
    its own default (a short answer needs few tokens, an IFEval answer or a function needs more)."""
    explicit = isinstance(run.runner_config, dict) and run.runner_config.get("max_tokens") is not None
    if explicit:
        return cfg
    if task.name in CODE_FIXTURES:
        from matrix_server.benchmarks import code_engine

        return replace(cfg, max_tokens=code_engine.DEFAULT_CODE_TOKENS)
    spec = HARNESS_FIXTURES.get(task.name)
    return cfg if spec is None or spec.default_max_tokens is None else replace(cfg, max_tokens=spec.default_max_tokens)


# `simple_evaluate` seeds the process-wide `random`, numpy and torch generators: with several worker
# slots (P-7) two harness runs would reseed each other mid-run, so they run one at a time.
_HARNESS_LOCK = threading.Lock()
_offline_lock = threading.Lock()
_offline_users = 0
_offline_saved: dict[str, str | None] = {}


@contextlib.contextmanager
def _offline_environment() -> Iterator[None]:
    """No call to the Hugging Face Hub while the harness runs; the previous environment comes back.

    The worker runs several jobs at once (P-7): the variables are set by the first harness run and
    restored by the last one, so one run ending never takes them away from another."""
    global _offline_users, _offline_saved
    with _offline_lock:
        if _offline_users == 0:
            _offline_saved = {k: os.environ.get(k) for k in _OFFLINE_ENV}
            os.environ.update(_OFFLINE_ENV)
        _offline_users += 1
    try:
        yield
    finally:
        with _offline_lock:
            _offline_users -= 1
            if _offline_users == 0:
                for key, old in _offline_saved.items():
                    if old is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = old


def _build_lm(session: LocalModelSession, cfg: RealRunConfig, control: RunControl) -> Any:
    from lm_eval.api.model import LM  # imported late: the extra is optional

    class MatrixLocalLM(LM):
        """Harness language model backed by the local OpenAI-compatible API (generation only)."""

        def __init__(self) -> None:
            super().__init__()
            self.done = 0

        def generate_until(self, requests: list[Any], disable_tqdm: bool = False) -> list[str]:
            del disable_tqdm
            out: list[str] = []
            control.update(task_samples_total=len(requests), task_samples_done=0, force=True)
            for req in requests:
                context, gen = req.args
                gen = gen if isinstance(gen, dict) else {}
                until = gen.get("until") or []
                until = [until] if isinstance(until, str) else [str(u) for u in until]
                max_tokens = int(gen.get("max_gen_toks") or cfg.max_tokens)
                if cfg.api == "completions":
                    text = session.complete(str(context), max_tokens=max_tokens, stop=until)
                else:
                    text = session.chat(str(context), max_tokens=max_tokens, stop=until)
                out.append(text)
                self.done += 1
                control.update(task_samples_done=self.done)
            return out

        def loglikelihood(self, requests: list[Any]) -> list[tuple[float, bool]]:
            raise NotImplementedError("the local model server returns no prompt log-probabilities")

        def loglikelihood_rolling(self, requests: list[Any]) -> list[float]:
            raise NotImplementedError("the local model server returns no prompt log-probabilities")

    return MatrixLocalLM()


@dataclass(frozen=True)
class HarnessFixture:
    """How one fixture runs in the harness: prompt, stops, scoring and the reported primary metric."""

    fixture: str
    primary_metric: str
    doc_to_text: str
    doc_to_target: str
    until: tuple[str, ...]
    metric_list: tuple[dict[str, Any], ...]
    prompt_field: str
    scoring: str
    description: str = ""
    process_results: Callable[[dict[str, Any], list[str]], dict[str, Any]] | None = None
    filter_list: tuple[dict[str, Any], ...] | None = None
    default_max_tokens: int | None = None  # None: the run's `max_tokens` (default 64)
    max_fewshot: int = MAX_FEWSHOT


def _mean(metric: str) -> dict[str, Any]:
    return {"metric": metric, "aggregation": "mean", "higher_is_better": True}


_MCQ_TEXT = (
    "Question: {{question}}\nOptions:\n"
    "{% for option in options %}{{ 'ABCDEFGHIJ'[loop.index0] }}. {{ option }}\n{% endfor %}Answer:"
)

HARNESS_FIXTURES: dict[str, HarnessFixture] = {
    "gsm8k": HarnessFixture(
        fixture="gsm8k_mini",
        primary_metric="exact_match",
        doc_to_text="Question: {{question}}\nGive only the final number.\nAnswer:",
        doc_to_target="{{answer}}",
        until=("Question:", "<|im_end|>", "\n\n"),
        metric_list=(
            {
                "metric": "exact_match",
                "aggregation": "mean",
                "higher_is_better": True,
                "ignore_case": True,
                "ignore_punctuation": False,
                "regexes_to_ignore": [",", "\\$", "\\.$"],
            },
        ),
        filter_list=(
            {
                "name": "flexible-extract",
                "filter": [
                    {"function": "regex", "group_select": -1, "regex_pattern": "(-?[$0-9.,]{2,})|(-?[0-9]+)"},
                    {"function": "take_first"},
                ],
            },
        ),
        prompt_field="question",
        scoring="exact match of the last number in the answer",
    ),
    "ifeval": HarnessFixture(
        fixture="ifeval_mini",
        primary_metric="strict_acc",
        doc_to_text="{{prompt}}",
        doc_to_target="",
        until=(),
        metric_list=(
            _mean("strict_acc"),
            _mean("loose_acc"),
            {"metric": "inst_strict_acc", "aggregation": own_scoring.instruction_level_mean, "higher_is_better": True},
            {"metric": "inst_loose_acc", "aggregation": own_scoring.instruction_level_mean, "higher_is_better": True},
        ),
        process_results=own_scoring.ifeval_process_results,
        prompt_field="prompt",
        scoring="IFEval rules (official instruction ids, strict and loose), prompt level",
        default_max_tokens=MAX_OUTPUT_TOKENS,
        max_fewshot=0,  # IFEval is zero-shot
    ),
    "mmlu_pro": HarnessFixture(
        fixture="mcq_mini",
        primary_metric="acc",
        description="The following are multiple choice questions. Answer with the letter of the correct option.\n\n",
        doc_to_text=_MCQ_TEXT,
        doc_to_target="{{answer}}",
        until=("Question:", "<|im_end|>", "\n\n"),
        metric_list=(_mean("acc"),),
        process_results=own_scoring.mcq_process_results,
        prompt_field="question",
        scoring="accuracy of the chosen letter (direct answer, no chain of thought)",
        default_max_tokens=16,
    ),
    "bbh": HarnessFixture(
        fixture="bbh_mini",
        primary_metric="exact_match",
        description="Answer each question with the final answer only.\n\n",
        doc_to_text="Q: {{input}}\nA:",
        doc_to_target="{{target}}",
        until=("Q:", "<|im_end|>", "\n\n"),
        metric_list=(_mean("exact_match"),),
        process_results=own_scoring.bbh_process_results,
        prompt_field="input",
        scoring="exact match of the final answer (generation: no length-normalised log-likelihood)",
        default_max_tokens=32,
    ),
}


def _task_config(name: str, num_fewshot: int, max_tokens: int, cache_dir: str, directory: Path) -> dict[str, Any]:
    spec = HARNESS_FIXTURES[name]
    data_files = {"test": str(directory / "test.jsonl")}
    train = directory / "train.jsonl"
    if train.is_file():
        data_files["train"] = str(train)
    config: dict[str, Any] = {
        "task": f"matrix_{spec.fixture}",
        "dataset_path": "json",  # the local builder: nothing is downloaded
        "dataset_kwargs": {"data_files": data_files, "cache_dir": cache_dir},
        "test_split": "test",
        "output_type": "generate_until",
        "doc_to_text": spec.doc_to_text,
        "doc_to_target": spec.doc_to_target,
        "metric_list": [dict(m) for m in spec.metric_list],
        "generation_kwargs": {
            "until": list(spec.until),
            "do_sample": False,
            "temperature": 0.0,
            "max_gen_toks": max_tokens,
        },
        "num_fewshot": num_fewshot,
        "metadata": {"version": 1.0, "fixture": name},
    }
    if "train" in data_files:
        config["training_split"] = "train"
        config["fewshot_split"] = "train"
    if spec.description:
        config["description"] = spec.description
    if spec.process_results is not None:
        config["process_results"] = spec.process_results
    if spec.filter_list is not None:
        config["filter_list"] = [dict(f) for f in spec.filter_list]
    return config


def _number(value: Any) -> float | None:
    """A finite metric value, else None. Z1-L9: NaN/inf (and ints too big for a float) count as absent."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def _split_metrics(raw: dict[str, Any]) -> tuple[dict[str, float], dict[str, float]]:
    """`{"exact_match,flexible-extract": 0.5, "exact_match_stderr,flexible-extract": 0.1}` ->
    (`{"exact_match": 0.5}`, `{"exact_match": 0.1}`)."""
    values: dict[str, float] = {}
    errors: dict[str, float] = {}
    for key, val in raw.items():
        num = _number(val)
        if num is None or "," not in key:
            continue
        metric = key.split(",", 1)[0]
        if metric.endswith("_stderr"):
            errors[metric.removesuffix("_stderr")] = num
        else:
            values[metric] = num
    return values, errors


def run_lm_eval_task(
    task: BenchmarkTaskDef,
    *,
    run: BenchmarkRun,
    cfg: RealRunConfig,
    session: LocalModelSession,
    control: RunControl,
) -> tuple[BenchmarkTaskResult, dict[str, Any]]:
    """Run one catalog task on the fixture with lm-eval. Returns the result row and its details."""
    if task.name in CODE_FIXTURES:
        from matrix_server.benchmarks import code_engine

        return code_engine.run_code_task(task, run=run, cfg=cfg, session=session, control=control)
    version = lm_eval_version()
    if version is None:
        raise EngineUnavailable("lm-eval is not installed (uv sync --extra engines)")
    spec = HARNESS_FIXTURES[task.name]
    directory, source = data_directory(spec.fixture)
    with _HARNESS_LOCK, _offline_environment(), tempfile.TemporaryDirectory(prefix="matrix-lm-eval-") as cache_dir:
        from lm_eval import evaluator
        from lm_eval.tasks import TaskManager

        lm = _build_lm(session, cfg, control)
        calls_before, empty_before = session.answers, session.empty_answers
        task_cfg = _task_config(task.name, run.num_fewshot, cfg.max_tokens, cache_dir, directory)
        results = evaluator.simple_evaluate(
            model=lm,
            tasks=[task_cfg],
            num_fewshot=run.num_fewshot,
            limit=cfg.limit,
            bootstrap_iters=1000,
            log_samples=True,
            task_manager=TaskManager(include_defaults=False),
            random_seed=cfg.seed,
            numpy_random_seed=cfg.seed,
            torch_random_seed=cfg.seed,
            fewshot_random_seed=cfg.seed,
        )
    empty = ensure_answered(session, calls_before=calls_before, empty_before=empty_before)
    if not isinstance(results, dict):
        raise RealEngineError("lm-eval returned no results")
    harness_name = task_cfg["task"]
    raw = results.get("results", {}).get(harness_name)
    if not isinstance(raw, dict):
        raise RealEngineError("lm-eval returned no result for the task")
    metrics, stderrs = _split_metrics(raw)
    if spec.primary_metric not in metrics:
        raise RealEngineError(f"lm-eval did not report the metric '{spec.primary_metric}'")
    for name, err in stderrs.items():
        metrics[f"{name}_stderr"] = err
    effective = int(results.get("n-samples", {}).get(harness_name, {}).get("effective") or 0)
    if effective <= 0:
        raise RealEngineError("lm-eval evaluated no sample")

    examples: list[dict[str, Any]] = []
    for sample in (results.get("samples") or {}).get(harness_name, [])[:MAX_EXAMPLES]:
        resp = sample.get("resps") or [[""]]
        examples.append(
            {
                "prompt": str((sample.get("doc") or {}).get(spec.prompt_field, ""))[:_EXAMPLE_CHARS],
                "target": str(sample.get("target", ""))[:_EXAMPLE_CHARS],
                "response": str(resp[0][0] if resp and resp[0] else "")[:_EXAMPLE_CHARS],
            }
        )
    details = {
        "engine": "lm-eval",
        "engine_version": version,
        "fixture": f"fixture:{spec.fixture}",
        "fixture_note": "small original problems in the style of the benchmark; not comparable with the public leaderboard",
        "fixture_label": fixture_label(source),
        "comparable_with_published": False,
        "data_source": source,
        "scoring": spec.scoring,
        "model": session.model,
        "api": cfg.api,
        "limit": cfg.limit,
        "samples": effective,
        "empty_answers": empty,
        "num_fewshot": run.num_fewshot,
        "max_tokens": cfg.max_tokens,
        "seed": cfg.seed,
        "examples": examples,
    }
    result = BenchmarkTaskResult(
        project_id=run.project_id,
        benchmark_run_id=run.id,
        task_name=task.name,
        modality=task.modality,
        eval_mode="generate_until",
        num_fewshot=run.num_fewshot,
        sample_count=effective,
        primary_metric=spec.primary_metric,
        primary_score=round(metrics[spec.primary_metric], 4),
        simulated=False,
        metrics={k: round(v, 6) for k, v in metrics.items()},
        latency_ms_p50=percentile(session.latencies_ms, 50),
        latency_ms_p95=percentile(session.latencies_ms, 95),
    )
    return result, details
