"""Common plumbing of the real benchmark engines on the local model server (ADR-016, L3).

Every call to the model goes through `egress.local_model_client(purpose="model")`: only the operator's
`MATRIX_LOCAL_MODEL_ENDPOINTS`, only inference paths, only private addresses, one audit row per call.
`settings=` is never passed (C3 review, item 7): the endpoint list comes from the operator's
environment, not from the run.

This module owns what the two engines (lm-eval for text, a minimal adapter for vision) share:

- `RealRunConfig` and its validation: sample limit, per-request timeout, run budget, output size;
- `resolve_local_engine`: is the local server up, is `target_model` an operator-approved model that
  is pulled (never a `*-cloud` model, which Ollama forwards to a public service);
- `RunControl`: cancellation (the run turns `cancelled` through the API), the run deadline and the
  progress written to `summary_metrics["progress"]` while the run is going;
- `LocalModelSession`: bounded, audited calls to `/v1/chat/completions` and `/v1/completions`.

Nothing here reaches the public network: the fixtures are on disk and the model server is local.
"""

from __future__ import annotations

import math
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from matrix_server.benchmarks.errors import BenchmarkCancelled, EngineUnavailable, RealEngineError
from matrix_server.egress import (
    EgressError,
    get_local_model_settings,
    local_model_client,
    resolve_local_model_base_url,
)
from matrix_server.storage.models import BenchmarkRun

# --- limits -------------------------------------------------------------------------------------

MAX_SAMPLES = 50  # hard cap of `runner_config.limit` (samples per task)
DEFAULT_TEXT_LIMIT = 8
DEFAULT_VISION_LIMIT = 4  # images; each image yields two probes
MAX_OUTPUT_TOKENS = 256
DEFAULT_TEXT_TOKENS = 64
DEFAULT_VISION_TOKENS = 24
MAX_REQUEST_TIMEOUT = 300.0  # per call, seconds (a cold model load takes tens of seconds on CPU)
DEFAULT_REQUEST_TIMEOUT = 120.0
MAX_RUN_SECONDS = 3600.0  # whole run
DEFAULT_RUN_SECONDS = 900.0
MAX_OUTPUT_CHARS = 4_000  # an answer is cut here before it is scored or stored
MAX_RESPONSE_BYTES = 2_000_000  # JSON envelope of one call
MAX_STOP_SEQUENCES = 4
MAX_FEWSHOT = 3
PROBE_TIMEOUT_SECONDS = 5.0
API_MODES = ("chat", "completions")
BENCHMARK_MODELS_ENV = "MATRIX_LOCAL_BENCHMARK_MODELS"  # operator extras, comma separated

_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


# --- configuration ------------------------------------------------------------------------------


@dataclass(frozen=True)
class RealRunConfig:
    limit: int
    request_timeout: float
    max_seconds: float
    max_tokens: int
    api: str
    require_real: bool
    seed: int


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _positive_finite(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
        and float(value) > 0
    )


def validate_real_options(cfg: dict[str, Any]) -> None:
    """Reject malformed options of the real engines (`ValueError`, shown to the caller as 422)."""
    if cfg.get("limit") is not None and not (_is_int(cfg["limit"]) and 1 <= cfg["limit"] <= MAX_SAMPLES):
        raise ValueError(f"runner_config.limit must be an integer between 1 and {MAX_SAMPLES}")
    if cfg.get("max_tokens") is not None and not (
        _is_int(cfg["max_tokens"]) and 1 <= cfg["max_tokens"] <= MAX_OUTPUT_TOKENS
    ):
        raise ValueError(f"runner_config.max_tokens must be an integer between 1 and {MAX_OUTPUT_TOKENS}")
    if cfg.get("max_seconds") is not None and not (
        _positive_finite(cfg["max_seconds"]) and float(cfg["max_seconds"]) <= MAX_RUN_SECONDS
    ):
        raise ValueError(f"runner_config.max_seconds must be a positive number up to {MAX_RUN_SECONDS:g}")
    if cfg.get("api") is not None and cfg["api"] not in API_MODES:
        raise ValueError(f"runner_config.api must be one of {list(API_MODES)}")
    if cfg.get("require_real") is not None and not isinstance(cfg["require_real"], bool):
        raise ValueError("runner_config.require_real must be a boolean")
    if cfg.get("allow_simulation") is not None and not isinstance(cfg["allow_simulation"], bool):
        raise ValueError("runner_config.allow_simulation must be a boolean")
    if cfg.get("seed") is not None and not (_is_int(cfg["seed"]) and 0 <= cfg["seed"] < 2**31):
        raise ValueError("runner_config.seed must be an integer between 0 and 2147483647")


def parse_real_config(cfg: dict[str, Any] | None, *, vision: bool) -> RealRunConfig:
    cfg = cfg if isinstance(cfg, dict) else {}
    validate_real_options(cfg)
    raw_timeout = cfg.get("timeout_seconds")
    timeout = DEFAULT_REQUEST_TIMEOUT if raw_timeout is None else float(raw_timeout)
    return RealRunConfig(
        limit=int(cfg.get("limit") or (DEFAULT_VISION_LIMIT if vision else DEFAULT_TEXT_LIMIT)),
        request_timeout=max(1.0, min(timeout, MAX_REQUEST_TIMEOUT)),
        max_seconds=float(cfg.get("max_seconds") or DEFAULT_RUN_SECONDS),
        max_tokens=int(cfg.get("max_tokens") or (DEFAULT_VISION_TOKENS if vision else DEFAULT_TEXT_TOKENS)),
        api="chat" if vision else str(cfg.get("api") or "chat"),
        # AND-134: real or an error. A labelled simulation of a task the real engine cannot run is only
        # produced when the caller asks for it (`allow_simulation: true`).
        require_real=bool(cfg["require_real"]) if cfg.get("require_real") is not None
        else not bool(cfg.get("allow_simulation", False)),
        seed=int(cfg.get("seed", 42)),
    )


# --- availability -------------------------------------------------------------------------------


def _norm_model(name: str) -> str:
    n = name.strip().lower()
    return n.removesuffix(":latest")


def _is_cloud_model(name: str) -> bool:
    n = name.strip().lower()
    return n.endswith(("-cloud", ":cloud")) or ":cloud" in n or "-cloud:" in n


def allowed_models(*, vision: bool) -> list[str]:
    """Models a benchmark may target: the operator's chat (or vision) model plus
    `MATRIX_LOCAL_BENCHMARK_MODELS`. Names come from the operator's environment only."""
    settings = get_local_model_settings()
    names = [settings.local_vision_model if vision else settings.local_chat_model]
    names += [part.strip() for part in os.environ.get(BENCHMARK_MODELS_ENV, "").split(",") if part.strip()]
    out: list[str] = []
    for name in names:
        if _MODEL_NAME_RE.match(name) and not _is_cloud_model(name) and name not in out:
            out.append(name)
    return out


def _clean(text: str, limit: int = 120) -> str:
    return _CONTROL_RE.sub(" ", text)[:limit]


def _model_listing(
    base: str, *, project_id: str | None, factory: Callable[[], Session] | None
) -> set[str]:
    """Normalized names the server lists (`/api/tags`, else OpenAI `/v1/models`)."""
    client = local_model_client(
        purpose="model",
        project_id=project_id,
        session_factory=factory,
        timeout=PROBE_TIMEOUT_SECONDS,
        max_response_bytes=MAX_RESPONSE_BYTES,
    )
    last_status: int | None = None
    for path in ("/api/tags", "/v1/models"):
        try:
            resp = client.get(base + path)
        except EgressError as exc:
            raise EngineUnavailable(f"local model server unreachable ({exc.reason})") from exc
        if not resp.is_success:
            last_status = resp.status_code
            continue
        try:
            data = resp.json()
            rows = data.get("models") if path == "/api/tags" else data.get("data")
            key = "name" if path == "/api/tags" else "id"
            return {_norm_model(str(r[key])) for r in rows if isinstance(r, dict) and key in r}
        except (ValueError, AttributeError, TypeError) as exc:
            raise EngineUnavailable("local model server returned an unexpected model list") from exc
    raise EngineUnavailable(f"local model server answered HTTP {last_status} to the model listing")


def resolve_local_engine(
    model: str,
    *,
    vision: bool,
    project_id: str | None = None,
    factory: Callable[[], Session] | None = None,
    served_model: str | None = None,
) -> str:
    """Base URL of the local model server if `model` can be benchmarked, else `EngineUnavailable`.

    `served_model` (A1): the tag that serves the run's registry version, checked by the caller against the
    binding; it is accepted beside the operator-approved models (never a cloud model)."""
    base = resolve_local_model_base_url()
    if base is None:
        raise EngineUnavailable(
            "no local model server configured (MATRIX_LOCAL_MODEL_ENDPOINTS and MATRIX_LOCAL_LLM_URL)"
        )
    kind = "vision" if vision else "text"
    allowed = allowed_models(vision=vision)
    if served_model and _MODEL_NAME_RE.match(served_model) and not _is_cloud_model(served_model):
        allowed = [*allowed, served_model]
    if not _MODEL_NAME_RE.match(model) or _is_cloud_model(model) or _norm_model(model) not in {
        _norm_model(a) for a in allowed
    }:
        raise EngineUnavailable(
            f"target_model '{_clean(model, 60)}' is not an approved local {kind} model "
            f"(approved: {', '.join(allowed) or 'none'})"
        )
    if _norm_model(model) not in _model_listing(base, project_id=project_id, factory=factory):
        raise EngineUnavailable(f"model '{_clean(model, 60)}' is not pulled on the local model server")
    return base


# --- run control --------------------------------------------------------------------------------


def _now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


class RunControl:
    """Cancellation, deadline and progress of one run. Each check reads the run status in a short
    session, so a cancel from the API is seen at the next sample."""

    def __init__(
        self,
        factory: Callable[[], Session],
        run_id: str,
        *,
        max_seconds: float,
        tasks_total: int,
        flush_every: float = 1.0,
    ) -> None:
        self._factory = factory
        self._run_id = run_id
        self._max_seconds = max_seconds
        self._deadline = time.monotonic() + max_seconds
        self._flush_every = flush_every
        self._last_flush = 0.0
        self.progress: dict[str, Any] = {
            "tasks_total": tasks_total,
            "tasks_done": 0,
            "current_task": None,
            "task_samples_total": 0,
            "task_samples_done": 0,
        }

    def remaining(self) -> float:
        return self._deadline - time.monotonic()

    def check(self) -> None:
        if self.remaining() <= 0:
            raise RealEngineError(f"the run exceeded its time limit ({self._max_seconds:g}s)")
        with self._factory() as db:
            status = db.scalar(select(BenchmarkRun.status).where(BenchmarkRun.id == self._run_id))
        if status == "cancelled":
            raise BenchmarkCancelled

    def update(self, *, force: bool = False, **fields: Any) -> None:
        self.progress.update(fields)
        now = time.monotonic()
        if not force and now - self._last_flush < self._flush_every:
            return
        self._last_flush = now
        snapshot = {**self.progress, "updated_at": _now_iso()}
        with self._factory() as db, db.begin():
            run = db.get(BenchmarkRun, self._run_id)
            if run is not None and run.status != "cancelled":
                run.summary_metrics = {**(run.summary_metrics or {}), "progress": snapshot}


# --- calls to the model -------------------------------------------------------------------------


def percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil(pct / 100.0 * len(ordered)) - 1))
    return round(ordered[idx], 2)


class LocalModelSession:
    """Bounded, audited calls to the local OpenAI-compatible API for one run."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        project_id: str,
        factory: Callable[[], Session],
        control: RunControl,
        cfg: RealRunConfig,
    ) -> None:
        self.base_url = base_url
        self.model = model
        self._project_id = project_id
        self._factory = factory
        self._control = control
        self._cfg = cfg
        self.latencies_ms: list[float] = []
        self.answers = 0
        self.empty_answers = 0

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        self._control.check()
        timeout = min(self._cfg.request_timeout, max(1.0, self._control.remaining()))
        client = local_model_client(
            purpose="model",
            project_id=self._project_id,
            session_factory=self._factory,
            timeout=timeout,
            max_response_bytes=MAX_RESPONSE_BYTES,
        )
        started = time.perf_counter()
        resp = client.post(self.base_url + path, json=body)
        self.latencies_ms.append((time.perf_counter() - started) * 1000.0)
        if not resp.is_success:
            detail = ""
            try:
                err = resp.json().get("error")
                detail = err.get("message", "") if isinstance(err, dict) else str(err or "")
            except (ValueError, AttributeError):
                pass
            suffix = f": {_clean(detail)}" if detail else ""
            raise RealEngineError(f"local model server answered HTTP {resp.status_code}{suffix}")
        try:
            data = resp.json()
        except ValueError as exc:
            raise RealEngineError("local model server returned invalid JSON") from exc
        if not isinstance(data, dict):
            raise RealEngineError("local model server returned an unexpected response")
        return data

    def _body(self, max_tokens: int, stop: list[str] | None) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max(1, min(int(max_tokens), self._cfg.max_tokens, MAX_OUTPUT_TOKENS)),
            "temperature": 0,
            "seed": self._cfg.seed,
            "stream": False,
        }
        clean_stop = [s for s in (stop or []) if isinstance(s, str) and s][:MAX_STOP_SEQUENCES]
        if clean_stop:
            body["stop"] = [s[:64] for s in clean_stop]
        return body

    @staticmethod
    def _truncate_at_stop(text: str, stop: list[str] | None) -> str:
        for s in stop or []:
            if isinstance(s, str) and s:
                idx = text.find(s)
                if idx >= 0:
                    text = text[:idx]
        return text[:MAX_OUTPUT_CHARS]

    def chat(self, content: Any, *, max_tokens: int, stop: list[str] | None = None) -> str:
        """`POST /v1/chat/completions` with one user message (`content` is text or content parts)."""
        body = {**self._body(max_tokens, stop), "messages": [{"role": "user", "content": content}]}
        data = self._post("/v1/chat/completions", body)
        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise RealEngineError("local model server returned an unexpected chat response") from exc
        if not isinstance(text, str):
            raise RealEngineError("local model server returned an unexpected chat response")
        return self._answer(text, stop)

    def complete(self, prompt: str, *, max_tokens: int, stop: list[str] | None = None) -> str:
        """`POST /v1/completions`."""
        body = {**self._body(max_tokens, stop), "prompt": prompt}
        data = self._post("/v1/completions", body)
        try:
            text = data["choices"][0]["text"]
        except (KeyError, IndexError, TypeError) as exc:
            raise RealEngineError("local model server returned an unexpected completion response") from exc
        if not isinstance(text, str):
            raise RealEngineError("local model server returned an unexpected completion response")
        return self._answer(text, stop)

    def _answer(self, text: str, stop: list[str] | None) -> str:
        """Truncate at the stop strings and count what is left empty (audit F-1)."""
        text = self._truncate_at_stop(text, stop)
        self.answers += 1
        self.empty_answers += not text.strip()
        return text


# More than this share of empty answers fails the task (F-1, residual: at 50% a score was still published
# over a task whose answers were half missing). Fewer are scored and reported in `empty_answers`.
MAX_EMPTY_ANSWER_FRACTION = 0.2


def ensure_answered(session: LocalModelSession, *, calls_before: int, empty_before: int) -> int:
    """Fail a task whose answers were mostly empty: scoring them would publish a number that
    measures the fixture, not the model (audit F-1). Returns the task's empty answer count."""
    calls = session.answers - calls_before
    empty = session.empty_answers - empty_before
    if calls and empty > calls * MAX_EMPTY_ANSWER_FRACTION:
        raise RealEngineError(f"the model returned an empty answer for {empty} of {calls} requests")
    return empty


def engine_status(*, vision: bool, probe: bool = True) -> dict[str, Any]:
    """Operator-facing availability of one real engine (no run, no project): what the UI shows on
    the engine badge. `reason` is null when the engine can run."""
    models = allowed_models(vision=vision)
    status: dict[str, Any] = {"available": False, "reason": None, "approved_models": models}
    base = resolve_local_model_base_url()
    if base is None:
        status["reason"] = "no local model server configured (MATRIX_LOCAL_MODEL_ENDPOINTS and MATRIX_LOCAL_LLM_URL)"
        return status
    if not models:
        status["reason"] = "no approved local model configured"
        return status
    if not probe:
        status["available"] = True
        return status
    try:
        listed = _model_listing(base, project_id=None, factory=None)
    except EngineUnavailable as exc:
        status["reason"] = exc.reason
        return status
    missing = [m for m in models if _norm_model(m) not in listed]
    if len(missing) == len(models):
        status["reason"] = f"model '{_clean(models[0], 60)}' is not pulled on the local model server"
        return status
    status["available"] = True
    status["pulled_models"] = [m for m in models if m not in missing]
    return status
