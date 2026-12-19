"""Real text engine: EleutherAI `lm-evaluation-harness` on the local model server (ADR-016, L3).

The harness itself runs (task config, few-shot prompts, answer filters, metrics, stderr). Two things
are ours and keep it local:

- `MatrixLocalLM` is the harness `LM` that sends every request through the local egress client
  (`/v1/chat/completions` or `/v1/completions`), never through the harness' own `requests` calls;
- the datasets are small fixtures on disk (`fixtures/<name>/{train,test}.jsonl`) loaded with the
  `json` builder; the harness' built-in tasks (which download from the Hugging Face Hub) are not
  registered (`TaskManager(include_defaults=False)`) and the hub is switched to offline mode.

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
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from matrix_server.benchmarks.catalog import REAL_ENGINE_FIXTURES, TASK_CATALOG, BenchmarkTaskDef
from matrix_server.benchmarks.errors import EngineUnavailable, RealEngineError
from matrix_server.benchmarks.local_engine import (
    MAX_FEWSHOT,
    LocalModelSession,
    RealRunConfig,
    RunControl,
    ensure_answered,
    percentile,
)
from matrix_server.storage.models import BenchmarkRun, BenchmarkTaskResult

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
# catalog task -> fixture directory (train.jsonl + test.jsonl). Own, original problems.
TEXT_FIXTURES: dict[str, str] = {
    name: fixture
    for name, fixture in REAL_ENGINE_FIXTURES.items()
    if TASK_CATALOG[name].suite == "lm_eval"
}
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


def unsupported_reason(task: BenchmarkTaskDef, run: BenchmarkRun) -> str | None:
    """Why the real engine cannot run this task (a labelled simulation is used instead), or None."""
    if task.name not in TEXT_FIXTURES:
        return f"task '{task.name}' has no local fixture for the real engine (supported: {', '.join(sorted(TEXT_FIXTURES))})"
    if run.eval_mode != "generate_until":
        return (
            f"eval_mode '{run.eval_mode}' needs prompt log-probabilities, which the local model "
            "server does not return (only generate_until is supported)"
        )
    if run.num_fewshot > MAX_FEWSHOT:
        return f"num_fewshot {run.num_fewshot} is above the {MAX_FEWSHOT} the fixture supports"
    return None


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


def _task_config(name: str, fixture: str, num_fewshot: int, max_tokens: int, cache_dir: str) -> dict[str, Any]:
    directory = FIXTURES_DIR / fixture
    return {
        "task": f"matrix_{fixture}",
        "dataset_path": "json",  # the local builder: nothing is downloaded
        "dataset_kwargs": {
            "data_files": {"train": str(directory / "train.jsonl"), "test": str(directory / "test.jsonl")},
            "cache_dir": cache_dir,
        },
        "training_split": "train",
        "fewshot_split": "train",
        "test_split": "test",
        "output_type": "generate_until",
        "doc_to_text": "Question: {{question}}\nGive only the final number.\nAnswer:",
        "doc_to_target": "{{answer}}",
        "metric_list": [
            {
                "metric": "exact_match",
                "aggregation": "mean",
                "higher_is_better": True,
                "ignore_case": True,
                "ignore_punctuation": False,
                "regexes_to_ignore": [",", "\\$", "\\.$"],
            }
        ],
        "generation_kwargs": {
            "until": ["Question:", "<|im_end|>", "\n\n"],
            "do_sample": False,
            "temperature": 0.0,
            "max_gen_toks": max_tokens,
        },
        "filter_list": [
            {
                "name": "flexible-extract",
                "filter": [
                    {"function": "regex", "group_select": -1, "regex_pattern": "(-?[$0-9.,]{2,})|(-?[0-9]+)"},
                    {"function": "take_first"},
                ],
            }
        ],
        "num_fewshot": num_fewshot,
        "metadata": {"version": 1.0, "fixture": name},
    }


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
    version = lm_eval_version()
    if version is None:
        raise EngineUnavailable("lm-eval is not installed (uv sync --extra engines)")
    fixture = TEXT_FIXTURES[task.name]
    with _HARNESS_LOCK, _offline_environment(), tempfile.TemporaryDirectory(prefix="matrix-lm-eval-") as cache_dir:
        from lm_eval import evaluator
        from lm_eval.tasks import TaskManager

        lm = _build_lm(session, cfg, control)
        calls_before, empty_before = session.answers, session.empty_answers
        task_cfg = _task_config(task.name, fixture, run.num_fewshot, cfg.max_tokens, cache_dir)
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
    if task.primary_metric not in metrics:
        raise RealEngineError(f"lm-eval did not report the metric '{task.primary_metric}'")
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
                "prompt": str((sample.get("doc") or {}).get("question", ""))[:_EXAMPLE_CHARS],
                "target": str(sample.get("target", ""))[:_EXAMPLE_CHARS],
                "response": str(resp[0][0] if resp and resp[0] else "")[:_EXAMPLE_CHARS],
            }
        )
    details = {
        "engine": "lm-eval",
        "engine_version": version,
        "fixture": f"fixture:{fixture}",
        "fixture_note": "small original problems in the style of the benchmark; not comparable with the public leaderboard",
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
        primary_metric=task.primary_metric,
        primary_score=round(metrics[task.primary_metric], 4),
        simulated=False,
        metrics={k: round(v, 6) for k, v in metrics.items()},
        latency_ms_p50=percentile(session.latencies_ms, 50),
        latency_ms_p95=percentile(session.latencies_ms, 95),
    )
    return result, details
