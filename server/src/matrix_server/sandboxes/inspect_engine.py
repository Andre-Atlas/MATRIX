"""Inspect AI sandbox engine (ADR-010, ADR-016, L4).

One sandbox run = one Inspect AI evaluation inside ONE hardened container:

- the container gets the shared containment flags (`hardened_container_flags`: `--network none`,
  `--read-only`, uid 65534, `--cap-drop ALL`, `no-new-privileges`, pids/memory/cpus limits,
  bounded tmpfs, `--pull never`), an image from the operator allowlist (`MATRIX_SANDBOX_IMAGES`)
  and NO mounts at all;
- the evaluation code is `inspect_entry.py`, passed with `python -I -c`; the job spec goes in on
  stdin and results come back as JSON Lines on stdout (see that module for the protocol);
- the container has no network: every model call is relayed over stdio and forwarded here through
  `egress.local_model_client(purpose="model")` (ADR-016: operator-listed endpoint, inference paths
  only, audited), and only to the operator's chat model (`MATRIX_LOCAL_CHAT_MODEL`);
- wall-clock timeout, cancellation and lost worker lease kill the container; it is always removed
  (`docker rm -f`) in a `finally`, whatever happened;
- stdout frames, transcripts and stderr are read with hard size caps.

Results are `simulated=false` only because they come from Inspect itself: transcripts are created
only from `sample` frames emitted by the in-container Inspect run. Without Docker (or without the
image) the run ends as `sandbox_unavailable`; nothing is ever executed on the host and no result
is fabricated.
"""

from __future__ import annotations

import json
import logging
import math
import os
import queue
import re
import secrets
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any, Protocol
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from matrix_server.egress import (
    EgressError,
    get_local_model_settings,
    local_model_client,
    resolve_local_model_base_url,
)
from matrix_server.sandboxes import runner as _runner
from matrix_server.sandboxes.runner import (
    DEFAULT_MAX_STEPS,
    DEFAULT_TIMEOUT_SECONDS,
    REGEX_TIMEOUT_SECONDS,
    SandboxPolicyError,
    SandboxTask,
    SandboxUnavailableError,
    _docker_cli_env,
    _force_cleanup_container,
    _safe_name,
    hardened_container_flags,
    policy_value,
    validate_sandbox_policy,
    validate_scorer_config,
)
from matrix_server.sandboxes.tracing import record_sample_trace
from matrix_server.storage.db import utcnow
from matrix_server.storage.models import SandboxRun, SandboxTaskTranscript
from matrix_server.workers.context import JobLost, job_lost

log = logging.getLogger(__name__)

INSPECT_IMAGE_ENV = "MATRIX_SANDBOX_INSPECT_IMAGE"
DEFAULT_INSPECT_IMAGE = "matrix-sandbox-inspect:0.3.293"
# Inspect imports a lot (pydantic, rich, textual, numpy...): 1g leaves headroom over the 512m default.
DEFAULT_INSPECT_MEMORY = "1g"
DEFAULT_INSPECT_TIMEOUT_SECONDS = 600.0
MODEL_CALL_TIMEOUT_SECONDS = 120.0
MAX_SAMPLES = 200
MAX_MODEL_CALLS = 2000
MAX_FRAME_BYTES = 2 * 1024 * 1024
MAX_TRANSCRIPT_BYTES = 8 * 1024 * 1024
MAX_STDERR_BYTES = 64 * 1024
MAX_RELAY_BODY_BYTES = 1024 * 1024
MAX_MODEL_RESPONSE_BYTES = 5_000_000
MAX_GENERATE_TOKENS = 2048
CANCEL_POLL_SECONDS = 1.0
MAX_SPEC_BYTES = 3 * 1024 * 1024  # the container reads at most 4 MiB of spec (inspect_entry.MAX_SPEC_BYTES)
MAX_PENDING_FRAMES = 32  # frames buffered between the stdout reader and the main loop (backpressure)
MAX_INFLIGHT_RELAY = 8  # model calls waiting for the relay thread; more are refused with 429
MAX_METRICS = 64
MAX_REQUEST_ID_CHARS = 64
CONTAINER_GRACE_SECONDS = 30.0  # the in-container watchdog fires this long after the server deadline
RELAY_PAYLOAD_KEYS = frozenset({
    "model", "messages", "max_tokens", "max_completion_tokens", "temperature", "top_p", "seed", "stop",
    "n", "stream", "presence_penalty", "frequency_penalty", "response_format",
})
_CLOUD_MODEL_RE = re.compile(r"(?:^|[:\-_/.])cloud$", re.IGNORECASE)
RELAY_ROUTES = frozenset({("POST", "/v1/chat/completions"), ("GET", "/v1/models")})
ENTRY_SOURCE_PATH = Path(__file__).with_name("inspect_entry.py")


def inspect_image() -> str:
    """The Inspect sandbox image (`MATRIX_SANDBOX_INSPECT_IMAGE`); it must also be allowlisted."""
    return os.environ.get(INSPECT_IMAGE_ENV, "").strip() or DEFAULT_INSPECT_IMAGE


# --- Docker client (CLI; a fake one is injected in unit tests) -------------------------------------


class DockerProcess(Protocol):
    stdin: IO[bytes] | None
    stdout: IO[bytes] | None
    stderr: IO[bytes] | None

    def poll(self) -> int | None: ...

    def wait(self, timeout: float | None = None) -> int: ...

    def kill(self) -> None: ...


class DockerClient(Protocol):
    def available(self) -> bool: ...

    def image_id(self, image: str) -> str | None: ...

    def start(self, argv: list[str]) -> DockerProcess: ...

    def remove(self, name: str) -> None: ...


class CliDockerClient:
    """`docker` CLI with the minimal environment of `runner._docker_cli_env` (no server secrets)."""

    def available(self) -> bool:
        return _runner.is_docker_available()

    def image_id(self, image: str) -> str | None:
        try:
            proc = subprocess.run(
                ["docker", "image", "inspect", "--format", "{{.Id}}", image],
                check=False,
                capture_output=True,
                timeout=10.0,
                env=_docker_cli_env(),
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if proc.returncode != 0:
            return None
        return proc.stdout.decode("utf-8", "replace").strip() or None

    def start(self, argv: list[str]) -> DockerProcess:
        return subprocess.Popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=_docker_cli_env(),
            start_new_session=True,
        )

    def remove(self, name: str) -> None:
        _force_cleanup_container(name)


# --- Configuration validation (API and worker) ------------------------------------------------------


def _bounded_number(cfg: dict[str, Any], key: str, lo: float, hi: float, *, integer: bool) -> Any:
    if key not in cfg:
        return None
    value = cfg[key]
    if value is None:
        raise SandboxPolicyError(f"solver_config.{key} must not be null (omit it to use the default)")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or (integer and not isinstance(value, int)):
        raise SandboxPolicyError(f"solver_config.{key} must be {'an integer' if integer else 'a number'}")
    if (isinstance(value, float) and not math.isfinite(value)) or not (lo <= value <= hi):  # ints may exceed a float
        raise SandboxPolicyError(f"solver_config.{key} must be between {lo:g} and {hi:g}")
    return value


def validate_inspect_config(
    solver_config: dict[str, Any] | None, scorer_config: dict[str, Any] | None
) -> dict[str, Any]:
    """Validate the user parts of an Inspect run; return the normalized generate/scorer settings.

    The model is the operator's (`MATRIX_LOCAL_CHAT_MODEL`): a different `solver_config.model` is
    refused rather than silently replaced.
    """
    solver = dict(solver_config or {})
    scorer_name = validate_scorer_config(scorer_config, backend="inspect")
    scorer = dict(scorer_config or {})
    model = get_local_model_settings().local_chat_model
    if _CLOUD_MODEL_RE.search(model):
        # Ollama `*-cloud` models forward every prompt to a third party (ADR-016, C3 item 8).
        raise SandboxPolicyError("the operator's chat model is a cloud model; the sandbox only runs local models")
    requested = solver.get("model")
    if requested is not None and requested != model:
        raise SandboxPolicyError(
            f"solver_config.model must be the operator's local chat model ('{model}') or omitted"
        )
    system_message = solver.get("system_message")
    if system_message is not None and (not isinstance(system_message, str) or len(system_message) > 8000):
        raise SandboxPolicyError("solver_config.system_message must be a string of at most 8000 characters")
    rubric = scorer.get("rubric")
    if rubric is not None and (not isinstance(rubric, str) or len(rubric) > 8000):
        raise SandboxPolicyError("scorer_config.rubric must be a string of at most 8000 characters")
    max_tokens = _bounded_number(solver, "max_tokens", 1, MAX_GENERATE_TOKENS, integer=True)
    temperature = _bounded_number(solver, "temperature", 0, 2, integer=False)
    seed = _bounded_number(solver, "seed", 0, 2**31 - 1, integer=True)
    return {
        "model": model,
        "scorer": {
            "name": scorer_name,
            "pattern": scorer.get("pattern"),
            "rubric": rubric,
            "timeout_seconds": REGEX_TIMEOUT_SECONDS,
        },
        "system_message": system_message,
        "generate": {
            "max_tokens": max_tokens if max_tokens is not None else 256,
            "temperature": temperature if temperature is not None else 0.0,
            "seed": seed,
        },
    }


def resolve_inspect_policy(sandbox_policy: dict[str, Any] | None) -> dict[str, Any]:
    """`validate_sandbox_policy` for the Inspect image, with the engine's memory default."""
    policy = dict(sandbox_policy or {})
    image = policy.get("image") or inspect_image()
    if policy.get("memory") is None and policy.get("memory_mb") is None:
        policy["memory"] = DEFAULT_INSPECT_MEMORY
    policy.pop("image", None)
    try:
        return validate_sandbox_policy(policy, image=image)
    except SandboxPolicyError as exc:
        if "allowlist" in str(exc):
            raise SandboxPolicyError(f"{exc}; list it in MATRIX_SANDBOX_IMAGES (the Inspect image is {inspect_image()})") from exc
        raise


def build_inspect_run_args(resolved: dict[str, Any], container_name: str, run_id: str) -> list[str]:
    """`docker run` argv of an Inspect container: hardened flags, no mounts, stdin attached."""
    return [
        "docker",
        "run",
        "-i",
        "--rm",
        "--name",
        container_name,
        "--label",
        f"matrix.sandbox_run={_safe_name(run_id, max_len=32)}",
        *hardened_container_flags(resolved),
        "-e",
        "HOME=/tmp",
        "-e",
        "XDG_DATA_HOME=/tmp/.local/share",
        "-e",
        "XDG_CACHE_HOME=/tmp/.cache",
        "-e",
        "XDG_CONFIG_HOME=/tmp/.config",
        "-e",
        "PYTHONDONTWRITEBYTECODE=1",
        "-w",
        "/tmp",
        resolved["image"],
        "python",
        "-I",
        "-c",
        ENTRY_SOURCE_PATH.read_text(encoding="utf-8"),
    ]


# --- Model relay ----------------------------------------------------------------------------------


class ModelRelay:
    """Answers the container's model calls through the ADR-016 local model client.

    Only the OpenAI-compatible chat route (and the model list) is relayed, only for the operator's
    chat model, never streamed, with bounded body size, `max_tokens` and number of calls.
    """

    def __init__(
        self,
        *,
        model: str,
        base_url: str,
        project_id: str,
        session_factory: Callable[[], Session] | None,
        max_calls: int,
        client: Any = None,
    ) -> None:
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.max_calls = max_calls
        self.calls = 0
        self.refused = 0
        self._client = client or local_model_client(
            purpose="model",
            project_id=project_id,
            session_factory=session_factory,
            timeout=MODEL_CALL_TIMEOUT_SECONDS,
            max_response_bytes=MAX_MODEL_RESPONSE_BYTES,
        )

    def _refuse(self, status: int, message: str) -> tuple[int, str]:
        self.refused += 1
        return status, json.dumps({"error": {"message": message, "type": "matrix_relay"}})

    def handle(self, method: Any, path: Any, body: Any) -> tuple[int, str]:
        if not isinstance(method, str) or not isinstance(path, str) or not isinstance(body, str):
            return self._refuse(400, "malformed relay request")
        parts = urlsplit(path)
        if parts.query or parts.fragment or parts.netloc or (method, parts.path) not in RELAY_ROUTES:
            return self._refuse(403, "route not allowed by the sandbox model relay")
        if len(body.encode("utf-8")) > MAX_RELAY_BODY_BYTES:
            return self._refuse(413, "request body too large")
        if self.calls >= self.max_calls:
            return self._refuse(429, f"model call budget exhausted ({self.max_calls} calls)")
        content: bytes | None = None
        if method == "POST":
            try:
                payload = json.loads(body)
            except (ValueError, RecursionError):
                return self._refuse(400, "request body must be JSON")
            if not isinstance(payload, dict):
                return self._refuse(400, "request body must be a JSON object")
            extra = sorted(str(k) for k in payload if k not in RELAY_PAYLOAD_KEYS)
            if extra:
                return self._refuse(400, f"field not allowed by the sandbox model relay: {extra[0][:40]}")
            if payload.get("model") != self.model:
                return self._refuse(403, "only the operator's local chat model may be used")
            if payload.get("stream"):
                return self._refuse(400, "streaming is not supported by the sandbox relay")
            n = payload.get("n")
            if n is not None and (isinstance(n, bool) or n != 1 or not isinstance(n, int)):
                return self._refuse(400, "n must be 1")
            for key in ("max_tokens", "max_completion_tokens"):
                value = payload.get(key)
                if value is not None and (
                    isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_GENERATE_TOKENS
                ):
                    return self._refuse(400, f"{key} must be between 1 and {MAX_GENERATE_TOKENS}")
            if payload.get("max_tokens") is None and payload.get("max_completion_tokens") is None:
                payload["max_tokens"] = MAX_GENERATE_TOKENS  # never an open-ended generation
            content = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.calls += 1
        try:
            resp = self._client.request(
                method,
                self.base_url + parts.path,
                content=content,
                headers={"content-type": "application/json"} if content is not None else None,
            )
        except EgressError as exc:
            return 502, json.dumps({"error": {"message": f"model endpoint refused: {exc.reason}"}})
        return resp.status_code, resp.content.decode("utf-8", "replace")


# --- Container session ------------------------------------------------------------------------------


@dataclass
class InspectOutcome:
    samples: list[dict[str, Any]] = field(default_factory=list)
    done: dict[str, Any] | None = None
    exit_code: int | None = None
    timed_out: bool = False
    cancelled: bool = False
    lost: bool = False
    flooded: bool = False  # more `req` frames than the call budget can explain: the container is hostile
    truncated: bool = False
    protocol_errors: int = 0
    stderr_tail: str = ""
    started: bool = False


def _put(out: queue.Queue, item: Any, stop: threading.Event) -> bool:
    """Blocking put that gives up once the run is over (the reader must never leak a stuck thread)."""
    while not stop.is_set():
        try:
            out.put(item, timeout=0.25)
            return True
        except queue.Full:
            continue
    return False


def _read_frames(stream: IO[bytes], out: queue.Queue, limit: int, stop: threading.Event) -> None:
    """Split stdout into lines of at most `limit` bytes. The queue is bounded: a container that
    writes faster than the server consumes is slowed by the pipe instead of growing our memory."""
    try:
        while not stop.is_set():
            line = stream.readline(limit + 1)
            if not line:
                break
            if len(line) > limit and not line.endswith(b"\n"):
                while True:  # drain the rest of an oversized line
                    rest = stream.readline(limit)
                    if not rest or rest.endswith(b"\n"):
                        break
                if not _put(out, ("oversized", None), stop):
                    return
                continue
            if not _put(out, ("line", line), stop):
                return
    except (OSError, ValueError):
        pass
    finally:
        _put(out, ("eof", None), stop)


class _TailBuffer:
    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.data = bytearray()
        self.lock = threading.Lock()

    def drain(self, stream: IO[bytes]) -> None:
        try:
            while True:
                chunk = stream.read1(4096) if hasattr(stream, "read1") else stream.read(4096)
                if not chunk:
                    return
                with self.lock:
                    self.data += chunk
                    if len(self.data) > self.limit:
                        del self.data[: len(self.data) - self.limit]
        except (OSError, ValueError):
            return

    def text(self) -> str:
        with self.lock:
            return clean_text(self.data.decode("utf-8", "replace"))


def clean_text(value: str) -> str:
    """Text safe to store: no NUL (Postgres `text`/`jsonb` refuse it) and no lone surrogates (they
    cannot be encoded as UTF-8). Container and model output are untrusted bytes."""
    return value.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")


def _write_frames(stream: IO[bytes], out: queue.Queue) -> None:
    """Single writer to the container's stdin, so the main loop never blocks on a full pipe (a
    container that stopped reading would otherwise freeze the timeout, cancel and lease checks)."""
    try:
        while True:
            data = out.get()
            if data is None:
                return
            stream.write(data)
            stream.flush()
    except (OSError, ValueError):
        return  # the container is gone; the exit code and stderr tell why


def _frame_bytes(frame: dict[str, Any]) -> bytes:
    return json.dumps(frame, separators=(",", ":")).encode("utf-8") + b"\n"


def run_inspect_container(
    *,
    docker: DockerClient,
    argv: list[str],
    container_name: str,
    spec: dict[str, Any],
    relay: Callable[[Any, Any, Any], tuple[int, str]],
    timeout_seconds: float,
    is_cancelled: Callable[[], bool] = lambda: False,
    clock: Callable[[], float] = time.monotonic,
    expected_ids: set[str] | None = None,
    max_requests: int = 4 * MAX_MODEL_CALLS,
) -> InspectOutcome:
    """Run one Inspect container to completion, timeout or cancellation; always remove it.

    The main loop only reads frames and watches the deadline, the cancel flag and the worker lease:
    model calls run on one relay thread and answers are written by one writer thread, so neither a
    slow model nor a container that stopped reading can postpone a timeout or a cancellation.
    """
    outcome = InspectOutcome()
    frames: queue.Queue = queue.Queue(maxsize=MAX_PENDING_FRAMES)
    stop = threading.Event()
    stderr_buf = _TailBuffer(MAX_STDERR_BYTES)
    threads: list[threading.Thread] = []
    out_q: queue.Queue = queue.Queue()
    relay_q: queue.Queue = queue.Queue()
    relay_error: list[BaseException] = []
    inflight = [0]
    inflight_lock = threading.Lock()
    proc: DockerProcess | None = None
    writer: threading.Thread | None = None
    relay_thread: threading.Thread | None = None
    deadline = clock() + timeout_seconds
    transcript_bytes = 0
    requests = 0
    seen: set[str] = set()

    def relay_worker() -> None:
        while not stop.is_set():
            try:
                job = relay_q.get(timeout=0.25)
            except queue.Empty:
                continue
            try:
                status, body = relay(job["method"], job["path"], job["body"])
            except BaseException as exc:  # noqa: BLE001 - re-raised by the main loop after cleanup
                relay_error.append(exc)
                return
            finally:
                with inflight_lock:
                    inflight[0] -= 1
            out_q.put(_frame_bytes({"t": "res", "id": job["id"], "status": status, "body": body}))

    try:
        _runner.track_container(container_name)
        proc = docker.start(argv)
        outcome.started = True
        assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
        writer = threading.Thread(target=_write_frames, args=(proc.stdin, out_q), daemon=True)
        relay_thread = threading.Thread(target=relay_worker, daemon=True)
        threads = [
            threading.Thread(target=_read_frames, args=(proc.stdout, frames, MAX_FRAME_BYTES, stop), daemon=True),
            threading.Thread(target=stderr_buf.drain, args=(proc.stderr,), daemon=True),
            relay_thread,
            writer,
        ]
        for t in threads:
            t.start()
        out_q.put(_frame_bytes(spec))

        next_cancel_check = clock()
        while True:
            now = clock()
            if now >= deadline:
                outcome.timed_out = True
                break
            if relay_error:
                break
            if now >= next_cancel_check:
                next_cancel_check = now + CANCEL_POLL_SECONDS
                if job_lost():
                    outcome.lost = True
                    break
                if is_cancelled():
                    outcome.cancelled = True
                    break
            try:
                kind, line = frames.get(timeout=min(0.25, max(0.01, deadline - now)))
            except queue.Empty:
                continue
            if kind == "eof":
                break
            if kind == "oversized":
                outcome.truncated = True
                outcome.protocol_errors += 1
                continue
            try:
                frame = json.loads(line)
            except (ValueError, RecursionError):
                outcome.protocol_errors += 1
                continue
            if not isinstance(frame, dict):
                outcome.protocol_errors += 1
                continue
            ftype = frame.get("t")
            if ftype == "req":
                requests += 1
                if requests > max_requests:
                    outcome.flooded = True  # answers pile up in memory for a container that may not read them
                    break
                rid = frame.get("id")
                if isinstance(rid, bool) or not (
                    isinstance(rid, int) or (isinstance(rid, str) and len(rid) <= MAX_REQUEST_ID_CHARS)
                ):
                    outcome.protocol_errors += 1  # the id is echoed back: it must stay a small scalar
                    continue
                with inflight_lock:
                    busy = inflight[0] >= MAX_INFLIGHT_RELAY
                    if not busy:
                        inflight[0] += 1
                if busy:
                    body = json.dumps({"error": {"message": "too many pending model calls", "type": "matrix_relay"}})
                    out_q.put(_frame_bytes({"t": "res", "id": rid, "status": 429, "body": body}))
                else:
                    relay_q.put({
                        "id": rid, "method": frame.get("method"),
                        "path": frame.get("path"), "body": frame.get("body"),
                    })
            elif ftype == "sample":
                sid = frame.get("id")
                sid = str(sid) if isinstance(sid, (str, int)) else None
                if sid is None or sid in seen or (expected_ids is not None and sid not in expected_ids):
                    outcome.protocol_errors += 1
                    continue
                size = len(line)
                if transcript_bytes + size > MAX_TRANSCRIPT_BYTES:
                    outcome.truncated = True
                    continue
                transcript_bytes += size
                seen.add(sid)
                frame["id"] = sid
                outcome.samples.append(frame)
            elif ftype == "done":
                outcome.done = frame
            else:
                outcome.protocol_errors += 1

        if not (outcome.timed_out or outcome.cancelled or outcome.lost or outcome.flooded or relay_error):
            try:
                outcome.exit_code = proc.wait(timeout=max(1.0, min(10.0, deadline - clock())))
            except subprocess.TimeoutExpired:
                outcome.timed_out = True
    finally:
        stop.set()
        if proc is not None:
            # Kill first: it closes the pipes, which wakes a writer blocked on a container that stopped
            # reading. Closing stdin before that could deadlock on the buffered writer's lock.
            if proc.poll() is None:
                try:
                    proc.kill()
                except OSError:
                    pass
            out_q.put(None)
            if writer is not None:
                writer.join(timeout=2.0)
            try:
                if proc.stdin is not None and (writer is None or not writer.is_alive()):
                    proc.stdin.close()
            except (OSError, ValueError):
                pass
        # Always: the CLI client dying does not stop the container, so remove it by name.
        docker.remove(container_name)
        _runner.untrack_container(container_name)
        if proc is not None and outcome.exit_code is None:
            try:
                outcome.exit_code = proc.wait(timeout=5.0)
            except (subprocess.TimeoutExpired, OSError):
                pass
        for t in threads:
            if t is not writer and t is not relay_thread:  # either may be inside a blocked call
                t.join(timeout=2.0)
        outcome.stderr_tail = stderr_buf.text()
    if relay_error:
        raise relay_error[0]
    return outcome


# --- Orchestration --------------------------------------------------------------------------------


def _cut(value: Any, limit: int) -> str | None:
    if value is None:
        return None
    text = value if isinstance(value, str) else str(value)
    return clean_text(text[:limit])


def _finite_number(value: Any) -> float | None:
    """A JSON number as a finite float, else None (NaN, Infinity, bool, and ints too big for a float)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def _clean_metrics(raw: Any) -> dict[str, float]:
    if not isinstance(raw, dict):
        return {}
    metrics: dict[str, float] = {}
    for key, value in raw.items():
        number = _finite_number(value)
        if number is not None:
            metrics[clean_text(str(key)[:64])] = number
        if len(metrics) >= MAX_METRICS:
            break
    return metrics


def _transcript_from_frame(
    frame: dict[str, Any], *, project_id: str, run_id: str, scorer: str
) -> tuple[SandboxTaskTranscript, int]:
    score_frame = frame.get("score") if isinstance(frame.get("score"), dict) else {}
    raw_score = _finite_number(score_frame.get("value"))
    sample_error = _cut(frame.get("error"), 2000)
    # Z1-L7: on a sample that ran without error, a missing, non-finite or out-of-range score says
    # nothing about the model's answer. It is an `error` of the scorer, not a reprovação, and stays out
    # of the pass-rate denominator. A sample with `error` (fail_on_error=False: timeout, refused call,
    # ...) has no score because the model failed; it stays in the denominator as a non-pass (Z1, AND-83).
    bad_score = raw_score is None or not 0.0 <= raw_score <= 1.0
    invalid_score = not sample_error and bad_score
    score = 0.0 if bad_score else raw_score
    usage = frame.get("usage") if isinstance(frame.get("usage"), dict) else {}

    def _int(v: Any) -> int:
        return int(v) if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 2**31 else 0

    in_tok, out_tok = _int(usage.get("input_tokens")), _int(usage.get("output_tokens"))
    limit = _cut(frame.get("limit"), 64)
    if sample_error or invalid_score:
        status = "error"
    elif score >= 1.0:
        status = "passed"
    else:
        status = "failed"
    error = sample_error or (f"limit exceeded: {limit}" if limit else None)
    if error is None and invalid_score:
        error = (
            "Inspect scorer returned an invalid score (missing, non-finite or outside [0, 1]); "
            "the sample is not counted as failed"
        )
    if error is None and status == "failed":
        error = "Inspect scorer marked the answer incorrect"

    steps = []
    messages = frame.get("messages") if isinstance(frame.get("messages"), list) else []
    for idx, msg in enumerate(messages[:50], start=1):
        if isinstance(msg, dict):
            steps.append({
                "step": idx,
                "kind": "message",
                "role": _cut(msg.get("role"), 32),
                "content": _cut(msg.get("content"), 4000) or "",
            })
    total_time = _finite_number(frame.get("total_time"))
    duration_ms = total_time * 1000.0 if total_time is not None else 0.0
    transcript = SandboxTaskTranscript(
        project_id=project_id,
        sandbox_run_id=run_id,
        task_key=str(frame["id"])[:200],
        status=status,
        simulated=False,
        score=score,
        scorer_details={
            "engine": "inspect",
            "scorer": scorer,
            "value": None if bad_score else score,
            "invalid_score": invalid_score,
            "raw": _cut(score_frame.get("raw"), 64),
            "answer": _cut(score_frame.get("answer"), 2000),
            "explanation": _cut(score_frame.get("explanation"), 2000),
            "input": _cut(frame.get("input"), 16000),
            "target": _cut(frame.get("target"), 2000),
            "completion": _cut(frame.get("completion"), 16000),
            "limit": limit,
        },
        steps=steps,
        verified_artifacts=[],
        duration_ms=round(max(0.0, duration_ms), 2),
        input_tokens=in_tok,
        output_tokens=out_tok,
        error=error,
    )
    return transcript, in_tok + out_tok


def _finalize(
    session_factory: sessionmaker[Session],
    run_id: str,
    *,
    status: str | None,
    error: str | None,
    engine_info: dict[str, Any],
    transcripts: list[SandboxTaskTranscript],
    tokens: int,
) -> None:
    with session_factory() as session, session.begin():
        for t in transcripts:
            session.add(t)
        run = session.get(SandboxRun, run_id)
        if run is None:
            return
        if run.status != "cancelled" and status is not None:
            run.status = status
            run.error = clean_text(error[:2000]) if error else None
        total = len(transcripts)
        passed = sum(1 for t in transcripts if t.status == "passed")
        # Z1-L7: samples whose score was invalid are scorer errors, not reprovações: out of the denominator.
        # Samples with a model `error` are not flagged `invalid_score` and stay in it (Z1 do ciclo 5).
        invalid_scores = sum(
            1 for t in transcripts if isinstance(t.scorer_details, dict) and t.scorer_details.get("invalid_score")
        )
        scored = total - invalid_scores
        run.total_tasks = total
        run.passed_tasks = passed
        # F-8: only a run that ended `completed` (every planned sample answered) has a pass rate.
        run.pass_rate = (passed / scored) if (scored > 0 and run.status == "completed") else None
        planned = engine_info.get("planned_tasks")
        if isinstance(planned, int) and planned > 0:
            engine_info = {**engine_info, "coverage": round(total / planned, 4)}
        if invalid_scores:
            engine_info = {**engine_info, "invalid_scores": invalid_scores}
        run.total_tokens = tokens
        run.total_cost_usd = 0.0  # local model: no paid API involved (ADR-016)
        run.simulated = False
        run.engine_info = engine_info
        run.finished_at = utcnow()


def _is_cancelled_factory(session_factory: sessionmaker[Session], run_id: str) -> Callable[[], bool]:
    def check() -> bool:
        with session_factory() as session:
            return session.scalar(select(SandboxRun.status).where(SandboxRun.id == run_id)) == "cancelled"

    return check


def execute_inspect_run(
    session_factory: sessionmaker[Session],
    sandbox_run_id: str,
    *,
    project_id: str,
    tasks: list[SandboxTask],
    solver_config: dict[str, Any],
    scorer_config: dict[str, Any],
    sandbox_policy: dict[str, Any],
    docker: DockerClient | None = None,
    relay: Callable[[Any, Any, Any], tuple[int, str]] | None = None,
    span_store: Any = None,
    on_spans_written: Callable[[str, list[Any]], None] | None = None,
    max_attribute_chars: int = 100_000,
) -> None:
    """Run a sandbox run's tasks as one real Inspect AI evaluation and persist the results.

    With a `span_store`, each sample is also recorded as a trace (I1, AND-123); `trace_id` goes into the
    transcript's `scorer_details`. A failure to write spans never changes the run."""
    docker = docker or CliDockerClient()
    image = (sandbox_policy or {}).get("image") or inspect_image()
    engine_info: dict[str, Any] = {"engine": "inspect", "executed": False, "image": image, "planned_tasks": len(tasks)}

    def fail(status: str, message: str) -> None:
        _finalize(
            session_factory, sandbox_run_id, status=status, error=message,
            engine_info=engine_info, transcripts=[], tokens=0,
        )

    try:
        resolved = resolve_inspect_policy(sandbox_policy)
        cfg = validate_inspect_config(solver_config, scorer_config)
    except SandboxPolicyError as exc:
        fail("failed", str(exc))
        return
    engine_info["model"] = cfg["model"]

    samples: list[dict[str, str]] = []
    for task in tasks:
        prompt = task.prompt if isinstance(task.prompt, str) else ""
        if not prompt.strip():
            fail("failed", f"task '{task.task_key}' has no prompt for the Inspect engine")
            return
        target = task.scorer_target
        samples.append({
            "id": str(task.task_key),
            "input": prompt,
            "target": "" if target is None else (target if isinstance(target, str) else json.dumps(target)),
        })
    ids = [s["id"] for s in samples]
    if len(set(ids)) != len(ids):
        fail("failed", "task keys must be unique for the Inspect engine")
        return
    if len(samples) > MAX_SAMPLES:
        fail("failed", f"the Inspect engine runs at most {MAX_SAMPLES} tasks per run")
        return

    base_url = resolve_local_model_base_url()
    if relay is None and base_url is None:
        fail(
            "failed",
            "local model server not configured: MATRIX_LOCAL_LLM_URL must be one of "
            "MATRIX_LOCAL_MODEL_ENDPOINTS (ADR-016)",
        )
        return

    try:
        if not docker.available():
            raise SandboxUnavailableError("Docker daemon is not available")
        image_id = docker.image_id(resolved["image"])
        if image_id is None:
            raise SandboxUnavailableError(
                f"Inspect sandbox image '{resolved['image']}' is not present on the Docker host; "
                "build it with `make sandbox-image`"
            )
    except SandboxUnavailableError as exc:
        fail("sandbox_unavailable", str(exc))
        return
    engine_info["image_id"] = image_id

    max_steps = int(policy_value(sandbox_policy, "max_steps", DEFAULT_MAX_STEPS))
    task_timeout = float(policy_value(sandbox_policy, "task_timeout_seconds", DEFAULT_TIMEOUT_SECONDS * 4))
    run_timeout = float(policy_value(sandbox_policy, "timeout_seconds", DEFAULT_INSPECT_TIMEOUT_SECONDS))
    max_calls = min(MAX_MODEL_CALLS, len(samples) * (2 if cfg["scorer"]["name"] == "llm_judge" else 1) * 2 + 4)
    model_relay = relay
    relay_obj: ModelRelay | None = None
    if model_relay is None:
        assert base_url is not None
        relay_obj = ModelRelay(
            model=cfg["model"], base_url=base_url, project_id=project_id,
            session_factory=session_factory, max_calls=max_calls,
        )
        model_relay = relay_obj.handle

    spec = {
        "t": "spec",
        "name": f"sandbox-{sandbox_run_id}",
        "model": cfg["model"],
        "samples": samples,
        "scorer": cfg["scorer"],
        "system_message": cfg["system_message"],
        "generate": cfg["generate"],
        "limits": {"time_limit": int(task_timeout), "message_limit": max(2, min(max_steps * 2 + 2, 202))},
        "model_call_timeout": int(MODEL_CALL_TIMEOUT_SECONDS),
        "watchdog_seconds": int(run_timeout + CONTAINER_GRACE_SECONDS),
    }
    if len(_frame_bytes(spec)) > MAX_SPEC_BYTES:
        fail("failed", f"the tasks of this run are too large for the Inspect engine (more than {MAX_SPEC_BYTES // 1024} KiB)")
        return
    cname = f"matrix-sbx-{_safe_name(sandbox_run_id)}-inspect-{secrets.token_hex(4)}"
    argv = build_inspect_run_args(resolved, cname, sandbox_run_id)
    t0 = time.perf_counter()
    try:
        outcome = run_inspect_container(
            docker=docker,
            argv=argv,
            container_name=cname,
            spec=spec,
            relay=model_relay,
            timeout_seconds=run_timeout,
            is_cancelled=_is_cancelled_factory(session_factory, sandbox_run_id),
            expected_ids=set(ids),
            max_requests=max_calls * 4 + 64,
        )
    except (OSError, ValueError) as exc:
        fail("sandbox_unavailable", f"Docker CLI/daemon unavailable: {exc}")
        return
    if outcome.lost:
        raise JobLost(f"sandbox run {sandbox_run_id}: worker lease lost; container removed")

    stderr_tail = outcome.stderr_tail
    if outcome.exit_code == 125 and any(m in stderr_tail.lower() for m in _runner._DAEMON_ERROR_MARKERS):
        fail("sandbox_unavailable", f"Docker daemon unavailable: {stderr_tail[-300:]}")
        return

    done = outcome.done or {}
    executed = bool(outcome.samples) or bool(done.get("inspect_version"))
    engine_info.update({
        "executed": executed,
        "inspect_version": _cut(done.get("inspect_version"), 32),
        "inspect_status": _cut(done.get("status"), 32),
        "metrics": _clean_metrics(done.get("metrics")),
        "exit_code": outcome.exit_code,
        "timed_out": outcome.timed_out,
        "cancelled": outcome.cancelled,
        "flooded": outcome.flooded,
        "truncated": outcome.truncated,
        "protocol_errors": outcome.protocol_errors,
        "model_calls": relay_obj.calls if relay_obj else None,
        "model_calls_refused": relay_obj.refused if relay_obj else None,
        "duration_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        "stderr_tail": stderr_tail[-4000:],
    })

    transcripts: list[SandboxTaskTranscript] = []
    tokens = 0
    for frame in outcome.samples:
        transcript, used = _transcript_from_frame(
            frame, project_id=project_id, run_id=sandbox_run_id, scorer=cfg["scorer"]["name"]
        )
        trace_id = record_sample_trace(
            span_store,
            on_spans_written,
            project_id=project_id,
            run_id=sandbox_run_id,
            backend="inspect",
            task_key=transcript.task_key,
            status=transcript.status,
            simulated=False,
            score=transcript.score,
            scorer_details=transcript.scorer_details,
            steps=transcript.steps,
            events=frame.get("events") if isinstance(frame.get("events"), list) else None,
            duration_ms=transcript.duration_ms,
            input_tokens=transcript.input_tokens,
            output_tokens=transcript.output_tokens,
            error=transcript.error,
            model=cfg["model"],
            max_chars=max_attribute_chars,
        )
        if trace_id:
            transcript.scorer_details = {**transcript.scorer_details, "trace_id": trace_id}
        transcripts.append(transcript)
        tokens += used

    status: str | None
    error: str | None = None
    if outcome.cancelled:
        status, error = None, None  # keeps `cancelled`
    elif outcome.timed_out:
        status, error = "failed", f"Inspect evaluation timed out after {run_timeout:g}s; container removed"
    elif outcome.flooded:
        status, error = "failed", "Inspect container flooded the model relay with requests; container removed"
    elif outcome.exit_code == 137:
        status, error = "failed", "Inspect container killed (exit 137: memory limit exceeded or killed)"
    elif not outcome.done:
        status = "failed"
        error = (
            f"Inspect evaluation ended without a result (exit code {outcome.exit_code}): "
            f"{stderr_tail[-500:]}"
        )
    elif done.get("status") != "success":
        status, error = "failed", f"Inspect evaluation {_cut(done.get('status'), 64)}: {_cut(done.get('error'), 1500)}"
    elif len(transcripts) != len(samples):
        status = "failed"
        error = f"Inspect returned {len(transcripts)} of {len(samples)} samples"
        if outcome.truncated:
            error += " (transcript size cap reached)"
    else:
        status = "completed"
    _finalize(
        session_factory, sandbox_run_id, status=status, error=error,
        engine_info=engine_info, transcripts=transcripts, tokens=tokens,
    )


__all__ = [
    "DEFAULT_INSPECT_IMAGE",
    "CliDockerClient",
    "DockerClient",
    "InspectOutcome",
    "ModelRelay",
    "build_inspect_run_args",
    "execute_inspect_run",
    "inspect_image",
    "resolve_inspect_policy",
    "run_inspect_container",
    "validate_inspect_config",
]
