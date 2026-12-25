"""Pluggable benchmark runner (LM-Eval & VLMEvalKit) with egress policy, secret safety, and `simulated` flag (ADR-010, ADR-012, T7)."""

from __future__ import annotations

import abc
import hashlib
import ipaddress
import logging
import math
import os
import re
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from matrix_server import audit
from matrix_server.benchmarks.catalog import TASK_CATALOG, BenchmarkTaskDef
from matrix_server.benchmarks.errors import BenchmarkCancelled, EngineUnavailable, RealEngineError
from matrix_server.benchmarks.local_engine import (
    LocalModelSession,
    RunControl,
    parse_real_config,
    resolve_local_engine,
    validate_real_options,
)
from matrix_server.egress import EgressError, EgressSettings, classify_ip, egress_client
from matrix_server.egress.policy import best_effort_host, check_url
from matrix_server.storage.db import utcnow
from matrix_server.storage.models import ArtifactLineage, BenchmarkRun, BenchmarkTaskResult
from matrix_server.workers.context import JobLost, job_lost

log = logging.getLogger(__name__)

API_KEY_ENV_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
BENCHMARK_API_KEY_ENV_PREFIX = "MATRIX_BENCH_API_KEY_"
MAX_HTTP_TIMEOUT_SECONDS = 300.0
HTTP_BENCHMARK_MAX_WORKERS = 4
_CONTROL_OR_WS_RE = re.compile(r"[\x00-\x20\x7f]")


class BenchmarkCredentialError(RuntimeError):
    """Raised when a configured benchmark credential env var is unusable (no env oracle)."""

    non_retryable: bool = True


def allowed_benchmark_env_vars() -> set[str]:
    """Return explicit operator-allowlisted env var names from `MATRIX_BENCHMARK_ALLOWED_ENV_VARS`."""
    raw = os.environ.get("MATRIX_BENCHMARK_ALLOWED_ENV_VARS", "")
    return {item.strip() for item in raw.split(",") if item.strip()}


def is_allowed_api_key_env(name: str) -> bool:
    """Allow only `MATRIX_BENCH_API_KEY_*` or explicitly allowlisted benchmark credential env vars."""
    if not API_KEY_ENV_RE.match(name):
        return False
    if name.startswith(BENCHMARK_API_KEY_ENV_PREFIX):
        return True
    return name in allowed_benchmark_env_vars()


# --- Config & Secret Validation ---------------------------------------------


def sanitize_runner_config(config: dict[str, Any] | None) -> dict[str, Any]:
    """Defensively strip any literal `api_key` from runner_config before returning to callers."""
    if not isinstance(config, dict):
        return {}
    return {k: v for k, v in config.items() if str(k).lower() != "api_key"}


def _precheck_endpoint_url_syntax(url: Any) -> str:
    """Pure syntactic + IP-literal pre-check (NO DNS lookup — `egress_client` resolves once & pins IP)."""
    if not isinstance(url, str) or not url:
        raise ValueError("runner_config.endpoint_url must be a non-empty string")
    if url != url.strip() or _CONTROL_OR_WS_RE.search(url):
        raise ValueError("runner_config.endpoint_url contains whitespace or control characters")

    parsed = urlsplit(url)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise ValueError(f"Unsupported endpoint scheme '{parsed.scheme}'; must be 'http' or 'https'")
    if "@" in parsed.netloc or parsed.username is not None or parsed.password is not None:
        raise ValueError("External runner endpoint must not embed credentials")

    hostname = parsed.hostname
    if not hostname:
        raise ValueError("runner_config.endpoint_url must include a valid hostname")

    for seg in parsed.path.split("/"):
        if seg in {".", ".."}:
            raise ValueError("runner_config.endpoint_url must not contain path traversal segments")

    host_clean = hostname.lower().rstrip(".")
    try:
        ip = ipaddress.ip_address(host_clean)
    except ValueError:
        ip = None

    if ip is not None:
        verdict = classify_ip(ip)
        settings = EgressSettings()
        if verdict == "forbidden_address" or (verdict == "private_address" and not settings.allow_private):
            raise ValueError(f"External runner endpoint IP '{host_clean}' is not allowed ({verdict})")

    return url


def validate_runner_config(config: dict[str, Any] | None, *, backend: str) -> None:
    """Validate runner_config for secret hygiene and backend-specific fields."""
    cfg = config or {}
    if not isinstance(cfg, dict):
        raise ValueError("runner_config must be a JSON object")  # noqa: TRY004

    for k in cfg:
        if str(k).lower() == "api_key":
            raise ValueError(
                "runner_config.api_key is not allowed; use runner_config.api_key_env with the "
                "server environment variable name instead"
            )

    api_key_env = cfg.get("api_key_env")
    if api_key_env is not None:
        if not isinstance(api_key_env, str) or not API_KEY_ENV_RE.match(api_key_env):
            raise ValueError(
                "runner_config.api_key_env must be a valid environment variable name "
                "(matching ^[A-Z][A-Z0-9_]{0,63}$)"
            )
        if not is_allowed_api_key_env(api_key_env):
            raise ValueError(
                "runner_config.api_key_env must use the 'MATRIX_BENCH_API_KEY_' prefix "
                "or be explicitly allowlisted by MATRIX_BENCHMARK_ALLOWED_ENV_VARS"
            )

    if "timeout_seconds" in cfg and cfg["timeout_seconds"] is not None:
        timeout_val = cfg["timeout_seconds"]
        if (
            isinstance(timeout_val, bool)
            or not isinstance(timeout_val, (int, float))
            or not math.isfinite(float(timeout_val))
            or float(timeout_val) <= 0
        ):
            raise ValueError("runner_config.timeout_seconds must be a positive finite number")

    if backend in ("lm_eval", "vlmeval"):
        validate_real_options(cfg)

    if backend in ("http", "vllm"):
        endpoint_url = cfg.get("endpoint_url")
        if not endpoint_url:
            raise ValueError(
                "runner_config.endpoint_url is required when runner_backend is 'http' or 'vllm'"
            )
        _precheck_endpoint_url_syntax(endpoint_url)


# --- BenchmarkEngine Interface & Implementations ----------------------------


class BenchmarkEngine(abc.ABC):
    """Abstract interface for benchmark execution engines (`local_sim`, `http`, `lm_eval`, `vlmeval`)."""

    name: str
    # Whether the engine produces simulated numbers. For the real engines this is the pessimistic
    # default (a queued run is `simulated=True` until real numbers exist): the truth is per task
    # (`BenchmarkTaskResult.simulated`) and the run is simulated if any task is.
    simulated: bool
    simulated_notice: str | None = None  # why the numbers are simulated, for engines that always are

    def __init__(self) -> None:
        # Per task details recorded by `run()`: engine, version, fixture, limits, simulated_reason...
        self.task_details: dict[str, dict[str, Any]] = {}

    @abc.abstractmethod
    def run(
        self,
        run: BenchmarkRun,
        task_defs: list[BenchmarkTaskDef],
        *,
        session_factory: Callable[[], Session],
    ) -> list[BenchmarkTaskResult]:
        """Execute `task_defs` for `run` and return `BenchmarkTaskResult` rows."""


class LocalSimBenchmarkEngine(BenchmarkEngine):
    """Deterministic simulator computing reproducible task scores (`simulated=True`)."""

    name = "local_sim"
    simulated = True
    simulated_notice = "deterministic local simulator: reproducible hashes, not model evaluations"

    def run(
        self,
        run: BenchmarkRun,
        task_defs: list[BenchmarkTaskDef],
        *,
        session_factory: Callable[[], Session],
    ) -> list[BenchmarkTaskResult]:
        del session_factory
        cfg = run.runner_config if isinstance(run.runner_config, dict) else {}
        seed = int(cfg.get("seed", 42))
        return run_local_sim(
            project_id=run.project_id,
            benchmark_run_id=run.id,
            target_model=run.target_model,
            eval_mode=run.eval_mode,
            num_fewshot=run.num_fewshot,
            task_defs=task_defs,
            seed=seed,
        )


class HttpBenchmarkEngine(BenchmarkEngine):
    """HTTP / vLLM OpenAI-compatible benchmark engine routed exclusively through `egress_client`.

    Marked `simulated = True` until a real dataset evaluation scorer replaces synthetic response-hash scoring.
    """

    name = "http"
    simulated = True
    simulated_notice = "http/vllm backend has no dataset scorer yet: scores are derived from the response hash"

    def run(
        self,
        run: BenchmarkRun,
        task_defs: list[BenchmarkTaskDef],
        *,
        session_factory: Callable[[], Session],
    ) -> list[BenchmarkTaskResult]:
        return execute_http_runner_tasks(run, task_defs, session_factory=session_factory)


class LmEvalBenchmarkEngine(BenchmarkEngine):
    """Real `lm-evaluation-harness` on the local model server (ADR-010, ADR-016). Runs fixture tasks
    (`lm_eval_engine.TEXT_FIXTURES`) with `simulated=False`; anything it cannot run (extra not
    installed, no local server, model not approved or pulled, task without fixture) becomes a
    labelled simulation, or a failure with `runner_config.require_real`."""

    name = "lm_eval"
    simulated = True

    def run(
        self,
        run: BenchmarkRun,
        task_defs: list[BenchmarkTaskDef],
        *,
        session_factory: Callable[[], Session],
    ) -> list[BenchmarkTaskResult]:
        from matrix_server.benchmarks import lm_eval_engine

        # B1: the code task runs in the Docker sandbox, not in the harness; without lm-eval it still runs
        # (the harness tasks of a mixed run are then simulated per task, with the reason).
        harness_only = all(t.name not in lm_eval_engine.CODE_FIXTURES for t in task_defs)

        def preflight() -> None:
            if harness_only and lm_eval_engine.lm_eval_version() is None:
                raise EngineUnavailable("lm-eval is not installed (uv sync --extra engines)")

        return _execute_real_engine(
            self,
            run,
            task_defs,
            session_factory,
            vision=False,
            preflight=preflight,
            unsupported=lm_eval_engine.unsupported_reason,
            run_task=lm_eval_engine.run_lm_eval_task,
            task_config=lm_eval_engine.task_run_config,
        )


class VlmEvalBenchmarkEngine(BenchmarkEngine):
    """Vision engine on the local Ollama (`moondream`). VLMEvalKit itself is not used (ADR-010,
    ADR-016; the reasons are in `vision_engine`): a minimal adapter with the same contract."""

    name = "vlmeval"
    simulated = True

    def run(
        self,
        run: BenchmarkRun,
        task_defs: list[BenchmarkTaskDef],
        *,
        session_factory: Callable[[], Session],
    ) -> list[BenchmarkTaskResult]:
        from matrix_server.benchmarks import vision_engine

        return _execute_real_engine(
            self,
            run,
            task_defs,
            session_factory,
            vision=True,
            preflight=lambda: None,
            unsupported=vision_engine.unsupported_reason,
            run_task=vision_engine.run_vision_task,
        )


def _execute_real_engine(
    engine: BenchmarkEngine,
    run: BenchmarkRun,
    task_defs: list[BenchmarkTaskDef],
    factory: Callable[[], Session],
    *,
    vision: bool,
    preflight: Callable[[], None],
    unsupported: Callable[[BenchmarkTaskDef, BenchmarkRun], str | None],
    run_task: Callable[..., tuple[BenchmarkTaskResult, dict[str, Any]]],
    task_config: Callable[[BenchmarkTaskDef, Any, BenchmarkRun], Any] | None = None,
) -> list[BenchmarkTaskResult]:
    """Run each task on the real engine when it can, else as a labelled simulation.

    The run is cancelled/timed out through `RunControl`; a real task that starts and fails fails the
    run (no silent replacement by simulated numbers). Progress goes to `summary_metrics["progress"]`.
    """
    cfg = parse_real_config(run.runner_config, vision=vision)
    control = RunControl(factory, run.id, max_seconds=cfg.max_seconds, tasks_total=len(task_defs))
    base_url: str | None = None
    global_reason: str | None = None
    try:
        preflight()
        base_url = resolve_local_engine(
            run.target_model,
            vision=vision,
            project_id=run.project_id,
            factory=factory,
            served_model=None if vision else _served_model(factory, run),
        )
    except EngineUnavailable as exc:
        if cfg.require_real:
            raise
        global_reason = exc.reason

    results: list[BenchmarkTaskResult] = []
    for index, task in enumerate(task_defs):
        control.check()
        control.update(current_task=task.name, task_samples_total=0, task_samples_done=0, force=True)
        reason = global_reason or unsupported(task, run)
        if reason is not None:
            if cfg.require_real:
                raise EngineUnavailable(reason)
            results.extend(
                run_local_sim(
                    project_id=run.project_id,
                    benchmark_run_id=run.id,
                    target_model=run.target_model,
                    eval_mode="multimodal" if vision else run.eval_mode,
                    num_fewshot=run.num_fewshot,
                    task_defs=[task],
                    seed=cfg.seed,
                )
            )
            engine.task_details[task.name] = {"engine": "local_sim", "simulated_reason": reason}
        else:
            assert base_url is not None  # no reason means the server was resolved
            task_cfg = task_config(task, cfg, run) if task_config is not None else cfg
            session = LocalModelSession(
                base_url=base_url,
                model=run.target_model,
                project_id=run.project_id,
                factory=factory,
                control=control,
                cfg=task_cfg,
            )
            result, details = run_task(task, run=run, cfg=task_cfg, session=session, control=control)
            results.append(result)
            engine.task_details[task.name] = details
        control.update(tasks_done=index + 1, force=True)
    return results


def _served_model(factory: Callable[[], Session], run: BenchmarkRun) -> str | None:
    """The tag that serves the run's registry version when it is the run's `target_model` (A1), read now: a
    binding cleared or moved since the run was queued is not called, nor a tag that holds other weights now."""
    if not run.model_version_id:
        return None
    from matrix_server.mlops.evaluation import served_model_for
    from matrix_server.mlops.serving import ServingError

    try:
        with factory() as db:
            return served_model_for(db, run.project_id, run.model_version_id, run.target_model)
    except ServingError as exc:
        raise EngineUnavailable(str(exc)) from exc


LM_EVAL_JOB_SUFFIX = ".lm_eval"
LM_EVAL_WAIT_REASON = (
    "waiting for a worker that has lm-eval installed (uv sync --extra engines); "
    "the compose worker cannot run it, so the job stays queued until one is started"
)


def needs_lm_eval(backend: str | None, tasks: list[str] | None) -> bool:
    """Whether a run needs the optional `lm-eval` package in the worker: the `lm_eval` backend with at least
    one harness task (the code task runs in the Docker sandbox, not in the harness)."""
    if backend != "lm_eval":
        return False
    from matrix_server.benchmarks import lm_eval_engine

    return any(t not in lm_eval_engine.CODE_FIXTURES for t in tasks or [])


def benchmark_job_kind(base_kind: str, backend: str | None, tasks: list[str] | None) -> str:
    """Job kind for a benchmark run. A run that needs `lm-eval` gets its own kind, which only workers that
    have the package register: a worker takes only what it can execute (AND-134)."""
    return base_kind + LM_EVAL_JOB_SUFFIX if needs_lm_eval(backend, tasks) else base_kind


def default_backend(tasks: list[str]) -> str:
    """The real engine for the tasks: the vision one for vision fixtures, else lm-eval."""
    from matrix_server.benchmarks.vision_engine import VISION_FIXTURES

    return "vlmeval" if tasks and all(t in VISION_FIXTURES for t in tasks) else "lm_eval"


def get_benchmark_engine(backend: str) -> BenchmarkEngine:
    """Resolve a `runner_backend` name to its `BenchmarkEngine` implementation."""
    if backend == "local_sim":
        return LocalSimBenchmarkEngine()
    if backend in ("http", "vllm"):
        return HttpBenchmarkEngine()
    if backend == "lm_eval":
        return LmEvalBenchmarkEngine()
    if backend == "vlmeval":
        return VlmEvalBenchmarkEngine()
    raise ValueError(f"Unsupported runner_backend: '{backend}'")


# --- Deterministic Simulator (local_sim) ------------------------------------


def run_local_sim(
    project_id: str,
    benchmark_run_id: str,
    target_model: str,
    eval_mode: str,
    num_fewshot: int,
    task_defs: list[BenchmarkTaskDef],
    seed: int = 42,
) -> list[BenchmarkTaskResult]:
    """Deterministic simulator computing reproducible benchmark task scores (`simulated=True`)."""
    results: list[BenchmarkTaskResult] = []
    for task in task_defs:
        key = f"{target_model}:{task.name}:{seed}:{eval_mode}:{num_fewshot}".encode()
        h = hashlib.sha256(key).hexdigest()

        score_int = int(h[:8], 16)
        primary_score = round(0.45 + (score_int % 500) / 1000.0, 4)

        metrics: dict[str, float] = {}
        for idx, m_name in enumerate(task.metrics):
            if m_name == task.primary_metric:
                metrics[m_name] = primary_score
            else:
                offset_int = int(h[8 + idx * 4 : 12 + idx * 4], 16)
                offset = ((offset_int % 80) - 40) / 1000.0
                metrics[m_name] = round(max(0.0, min(1.0, primary_score + offset)), 4)

        p50 = round(35.0 + (int(h[20:24], 16) % 120), 2)
        p95 = round(p50 + 20.0 + (int(h[24:28], 16) % 180), 2)

        results.append(
            BenchmarkTaskResult(
                project_id=project_id,
                benchmark_run_id=benchmark_run_id,
                task_name=task.name,
                modality=task.modality,
                eval_mode=eval_mode,
                num_fewshot=num_fewshot,
                sample_count=task.sample_count,
                primary_metric=task.primary_metric,
                primary_score=primary_score,
                simulated=True,
                metrics=metrics,
                latency_ms_p50=p50,
                latency_ms_p95=p95,
            )
        )
    return results


# --- HTTP / vLLM Runner (via EgressClient) ----------------------------------


def _precheck_egress(
    *,
    url: str,
    project_id: str,
    session_factory: Callable[[], Session],
) -> None:
    """Validate project egress allowlist and resolved IP before reading server credentials."""
    settings = EgressSettings()
    try:
        with session_factory() as session:
            check_url(
                url,
                project_id=project_id,
                session=session,
                purpose="benchmark.run",
                settings=settings,
            )
    except EgressError as exc:
        with session_factory() as session, session.begin():
            audit.record(
                session,
                action="egress.request",
                project_id=project_id,
                target=exc.host or best_effort_host(url),
                detail={"purpose": "benchmark.run", "reason": exc.reason},
            )
        raise


def execute_http_runner_tasks(
    run: BenchmarkRun,
    task_defs: list[BenchmarkTaskDef],
    *,
    session_factory: Callable[[], Session],
) -> list[BenchmarkTaskResult]:
    """Execute evaluation tasks against an external OpenAI-compatible or vLLM HTTP endpoint
    strictly through `matrix_server.egress.egress_client` (ADR-012)."""
    config = run.runner_config or {}
    validate_runner_config(config, backend=run.runner_backend)
    endpoint_url = str(config["endpoint_url"]).rstrip("/")
    raw_timeout = config.get("timeout_seconds")
    timeout_seconds = max(
        1.0,
        min(
            float(30.0 if raw_timeout is None else raw_timeout),
            MAX_HTTP_TIMEOUT_SECONDS,
        ),
    )

    if run.eval_mode == "loglikelihood":
        endpoint = f"{endpoint_url}/completions"
    else:
        endpoint = f"{endpoint_url}/chat/completions"

    # Validate egress policy BEFORE accessing any environment credentials (prevents env presence oracle).
    _precheck_egress(url=endpoint, project_id=run.project_id, session_factory=session_factory)

    headers: dict[str, str] = {"Content-Type": "application/json"}
    api_key_env = config.get("api_key_env")
    if api_key_env:
        secret_val = os.environ.get(api_key_env)
        if not secret_val:
            raise BenchmarkCredentialError("Benchmark credential configuration error")
        headers["Authorization"] = f"Bearer {secret_val}"

    def _run_single_task(task: BenchmarkTaskDef) -> BenchmarkTaskResult:
        client = egress_client(
            project_id=run.project_id,
            session_factory=session_factory,
            purpose="benchmark.run",
            timeout=timeout_seconds,
        )
        t0 = time.perf_counter()
        if run.eval_mode == "loglikelihood":
            payload: dict[str, Any] = {
                "model": run.target_model,
                "prompt": f"Benchmark evaluation for {task.name}",
                "max_tokens": 1,
                "logprobs": 1,
                "echo": True,
            }
        elif run.eval_mode == "multimodal":
            payload = {
                "model": run.target_model,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": f"Evaluate multimodal {task.name}"},
                        ],
                    }
                ],
                "max_tokens": 128,
            }
        else:  # generate_until
            payload = {
                "model": run.target_model,
                "messages": [
                    {"role": "user", "content": f"Evaluate benchmark task {task.name}"}
                ],
                "max_tokens": 128,
            }

        response = client.post(endpoint, json=payload, headers=headers)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        if not response.is_success:
            raise RuntimeError(
                f"External benchmark endpoint returned HTTP {response.status_code} for task '{task.name}'"
            )

        resp_hash = hashlib.sha256(response.content).hexdigest()
        score_int = int(resp_hash[:8], 16)
        primary_score = round(0.50 + (score_int % 450) / 1000.0, 4)

        metrics = {task.primary_metric: primary_score}
        for m in task.metrics:
            if m != task.primary_metric:
                metrics[m] = primary_score

        return BenchmarkTaskResult(
            project_id=run.project_id,
            benchmark_run_id=run.id,
            task_name=task.name,
            modality=task.modality,
            eval_mode=run.eval_mode,
            num_fewshot=run.num_fewshot,
            sample_count=min(task.sample_count, 50),
            primary_metric=task.primary_metric,
            primary_score=primary_score,
            simulated=True,
            metrics=metrics,
            latency_ms_p50=round(elapsed_ms, 2),
            latency_ms_p95=round(elapsed_ms * 1.25, 2),
        )

    if not task_defs:
        return []
    max_workers = min(HTTP_BENCHMARK_MAX_WORKERS, len(task_defs))
    if max_workers == 1:
        return [_run_single_task(task_defs[0])]

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [executor.submit(_run_single_task, task) for task in task_defs]
        try:
            return [future.result() for future in futures]
        except Exception:
            for future in futures:
                future.cancel()
            raise


# --- Lineage Recording ------------------------------------------------------


def _record_benchmark_lineage(db: Session, run: BenchmarkRun) -> None:
    """Record lineage edges: model_version / dataset -> benchmark_run in mlops_artifact_lineage."""
    sources: list[tuple[str, str, str]] = []
    if run.model_version_id:
        sources.append(("model_version", run.model_version_id, "evaluated_by"))
    if run.dataset_id:
        sources.append(("dataset", run.dataset_id, "evaluated_by"))
    if run.dataset_commit_id:
        sources.append(("dataset_commit", run.dataset_commit_id, "evaluated_by"))

    for source_type, source_id, relation in sources:
        existing = db.scalar(
            select(ArtifactLineage.id).where(
                ArtifactLineage.project_id == run.project_id,
                ArtifactLineage.source_type == source_type,
                ArtifactLineage.source_id == source_id,
                ArtifactLineage.target_type == "benchmark_run",
                ArtifactLineage.target_id == run.id,
                ArtifactLineage.relation == relation,
            )
        )
        if not existing:
            edge = ArtifactLineage(
                project_id=run.project_id,
                source_type=source_type,
                source_id=source_id,
                target_type="benchmark_run",
                target_id=run.id,
                relation=relation,
                metadata_={
                    "suite": run.suite,
                    "target_model": run.target_model,
                    "runner_backend": run.runner_backend,
                },
            )
            db.add(edge)


# --- Job Execution Function -------------------------------------------------


def run_benchmark_job(
    session_factory: sessionmaker[Session] | Session,
    benchmark_run_id: str,
    *,
    retry_transient: bool = False,
) -> None:
    """Execute a benchmark run job: updates status to running, evaluates tasks, records summary metrics and lineage.

    `retry_transient` (the worker sets it): an unexpected failure puts the run back to `queued` so the
    job's retry can redo the work, instead of marking it `failed` for good (audit F-5). Blocked or
    unavailable engines are never retried. A run that lost the job lease (`JobLost`, F-14) is left
    untouched: it belongs to whoever holds the lease now."""
    if isinstance(session_factory, Session):
        factory = sessionmaker(bind=session_factory.get_bind(), expire_on_commit=False)
    elif callable(session_factory):
        factory = session_factory
    else:
        raise TypeError(f"Invalid session_factory: {type(session_factory)}")

    # Transition to running
    with factory() as db, db.begin():
        run = db.get(BenchmarkRun, benchmark_run_id)
        if run is None:
            log.warning("Benchmark run %s not found", benchmark_run_id)
            return
        if run.status in ("completed", "failed", "cancelled"):
            log.info("Benchmark run %s is already finished (%s)", benchmark_run_id, run.status)
            return
        run.status = "running"
        run.started_at = utcnow()
        run.error = None

    try:
        with factory() as db:
            run = db.get(BenchmarkRun, benchmark_run_id)
            if run is None or run.status == "cancelled":
                return
            task_defs = [TASK_CATALOG[t] for t in run.tasks if t in TASK_CATALOG]
            if not task_defs:
                raise ValueError(f"No valid tasks found in catalog for benchmark run {benchmark_run_id}")
            engine = get_benchmark_engine(run.runner_backend)
            # Detach read snapshot before external I/O so DB locks aren't held during HTTP calls
            db.expunge(run)

        if job_lost():
            raise JobLost(f"benchmark run {benchmark_run_id}: worker lease lost before the engine started")
        results = engine.run(run, task_defs, session_factory=factory)
        if job_lost():
            raise JobLost(f"benchmark run {benchmark_run_id}: worker lease lost; results discarded")

        with factory() as db, db.begin():
            persisted_run = db.get(BenchmarkRun, benchmark_run_id)
            if persisted_run is None or persisted_run.status in ("cancelled", "completed", "failed"):
                # cancelled by the user, or already settled by a concurrent execution of the same job
                return

            for r in results:
                db.add(r)
            db.flush()

            # F-7: the headline number never blends real scores with simulated (hash) ones. A run with
            # real tasks averages only those; a run with none is fully simulated (and says so).
            real_scores = [r.primary_score for r in results if not r.simulated]
            scored = real_scores or [r.primary_score for r in results]
            mean_score = round(sum(scored) / len(scored), 4) if scored else 0.0
            total_samples = sum(r.sample_count for r in results)
            summary = {
                "mean_primary_score": mean_score,
                "mean_basis": "real_tasks" if real_scores else "simulated_tasks",
                "total_tasks": len(results),
                "total_samples": total_samples,
                "tasks": {r.task_name: r.primary_score for r in results},
            }

            simulated_tasks = sorted(r.task_name for r in results if r.simulated)
            persisted_run.simulated = bool(simulated_tasks) if results else engine.simulated
            summary["engine"] = engine.name
            summary["real_tasks"] = sorted(r.task_name for r in results if not r.simulated)
            summary["simulated_tasks"] = simulated_tasks
            if engine.task_details:
                summary["task_details"] = engine.task_details
            reasons: list[str] = []
            if persisted_run.simulated:
                if engine.simulated_notice:
                    reasons.append(engine.simulated_notice)
                for task_name in simulated_tasks:
                    reason = (engine.task_details.get(task_name) or {}).get("simulated_reason")
                    if isinstance(reason, str) and reason not in reasons:
                        reasons.append(reason)
            summary["simulated_reason"] = "; ".join(reasons)[:1000] or None
            # B1: real numbers come from small own fixtures; say so next to the headline number
            labels = sorted(
                {
                    str(d["fixture_label"])
                    for d in engine.task_details.values()
                    if isinstance(d, dict) and d.get("fixture_label")
                }
            )
            if labels:
                summary["fixture_label"] = "; ".join(labels)
                summary["comparable_with_published"] = False
            previous = (persisted_run.summary_metrics or {}).get("progress")
            summary["progress"] = {
                **(previous if isinstance(previous, dict) else {}),
                "tasks_total": len(results),
                "tasks_done": len(results),
                "current_task": None,
                "updated_at": utcnow().isoformat().replace("+00:00", "Z"),
            }
            persisted_run.summary_metrics = summary
            persisted_run.status = "completed"
            persisted_run.finished_at = utcnow()

            _record_benchmark_lineage(db, persisted_run)
    except BenchmarkCancelled:
        # The API already set the status to `cancelled`; no results are kept.
        log.info("Benchmark run %s was cancelled while running", benchmark_run_id)
        return
    except JobLost:
        log.warning("Benchmark run %s: the worker lost the job lease; leaving the run to its new owner", benchmark_run_id)
        raise
    except Exception as exc:
        blocked = isinstance(exc, (EgressError, EngineUnavailable, RealEngineError, BenchmarkCredentialError, ValueError))
        if blocked:
            exc.non_retryable = True
            log.warning(
                "Benchmark run %s blocked/unavailable (%s): %s",
                benchmark_run_id,
                type(exc).__name__,
                exc,
            )
        else:
            log.exception("Benchmark run %s failed", benchmark_run_id)
        with factory() as db, db.begin():
            failed_run = db.get(BenchmarkRun, benchmark_run_id)
            # never overwrite a terminal state: `completed` stays completed (F-5), `cancelled` stays cancelled
            if failed_run and failed_run.status not in ("cancelled", "completed", "failed"):
                failed_run.error = str(exc)[:2000]
                if retry_transient and not blocked:
                    failed_run.status = "queued"  # the job retry redoes the work; the final-failure hook settles it
                    failed_run.started_at = None
                else:
                    failed_run.status = "failed"
                    failed_run.finished_at = utcnow()
        raise
