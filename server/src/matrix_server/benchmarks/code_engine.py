"""Code benchmark on the own `code_mini` fixture (B1, Ciclo 9): HumanEval-format problems whose tests
run in the hardened Docker sandbox, never on the host.

The model is called through the same local session as the text engine (`LocalModelSession`: local
egress client, audited, bounded). Each answer becomes one program (the function, the problem's
`check` and a call to it) that runs with `python -c` in a fresh container from the operator's sandbox
image (`--network none`, read-only, uid 65534, no capabilities, bounded memory/pids/CPU, see
`sandboxes.runner.hardened_container_flags`). A problem passes when the program exits 0: `pass@1`
with one greedy sample per problem.

lm-eval's own `humaneval` task is not used: it downloads the data set from the Hugging Face Hub and
executes the generated code in the worker process through `evaluate`'s `code_eval`.
"""

from __future__ import annotations

import json
import math
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from matrix_server.benchmarks import own_scoring
from matrix_server.benchmarks.catalog import BenchmarkTaskDef
from matrix_server.benchmarks.errors import EngineUnavailable, RealEngineError
from matrix_server.benchmarks.local_engine import (
    MAX_OUTPUT_TOKENS,
    LocalModelSession,
    RealRunConfig,
    RunControl,
    ensure_answered,
    percentile,
)
from matrix_server.storage.models import BenchmarkRun, BenchmarkTaskResult

DEFAULT_CODE_TOKENS = MAX_OUTPUT_TOKENS
PROBLEM_TIMEOUT_SECONDS = 15.0  # one container: start, run the tests, exit
DOCKER_PROBE_TIMEOUT_SECONDS = 15.0
SANDBOX_POLICY: dict[str, Any] = {"memory": "256m", "pids_limit": 64, "cpus": 1.0}
MAX_EXAMPLES = 3
_EXAMPLE_CHARS = 200
CHAT_PROMPT = (
    "Complete the following Python function. Reply with the whole function in one ```python code block "
    "and nothing else.\n\n```python\n{prompt}```"
)
# HumanEval's stop sequences for a raw completion of the function body.
COMPLETION_STOPS = ["\ndef ", "\nclass ", "\nif __name__", "\nprint("]


def _sandbox_image() -> str:
    from matrix_server.sandboxes.runner import default_sandbox_image

    return default_sandbox_image()


def _image_present(image: str) -> bool:
    from matrix_server.sandboxes.runner import _docker_cli_env

    try:
        proc = subprocess.run(
            ["docker", "image", "inspect", image],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5.0,
            env=_docker_cli_env(),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


def docker_ready(timeout: float = DOCKER_PROBE_TIMEOUT_SECONDS) -> bool:
    """Is the Docker daemon answering? Same probe as `sandboxes.runner.is_docker_available`, with a
    longer wait: the first `docker info` of a fresh machine can take more than its 2 s."""
    from matrix_server.sandboxes.runner import _docker_cli_env

    if not shutil.which("docker"):
        return False
    try:
        proc = subprocess.run(
            ["docker", "info"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            env=_docker_cli_env(),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


def sandbox_reason() -> str | None:
    """Why the code tests cannot run in the sandbox right now, or None."""
    if not docker_ready():
        return "the Docker sandbox is not available (code tasks run their tests in a container)"
    image = _sandbox_image()
    if not _image_present(image):
        return f"sandbox image '{image}' is not present (docker pull {image})"
    return None


def unsupported_reason(task: BenchmarkTaskDef, run: BenchmarkRun) -> str | None:
    if run.num_fewshot > 0:
        return f"num_fewshot {run.num_fewshot} is above the 0 the fixture supports"
    return sandbox_reason()


def load_problems(directory: Path) -> list[dict[str, Any]]:
    rows = [json.loads(line) for line in (directory / "test.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    for row in rows:
        missing = {"task_id", "prompt", "test", "entry_point"} - set(row)
        if missing:
            raise RealEngineError(f"code fixture row is missing {sorted(missing)}")
    return rows


def _make_sandbox(workdir: Path, *, run_id: str, sample_id: str) -> Any:
    """One hardened container per problem (tests replace this to run without a Docker daemon)."""
    from matrix_server.sandboxes.runner import DockerSandbox

    return DockerSandbox(workdir=workdir, sandbox_policy=SANDBOX_POLICY, run_id=run_id, sample_id=sample_id)


def run_program(program: str, *, run_id: str, sample_id: str, timeout: float) -> tuple[bool, str]:
    """Run one program in a fresh container. Returns (passed, short outcome)."""
    from matrix_server.sandboxes.runner import SandboxUnavailableError

    workdir = Path(tempfile.mkdtemp(prefix="matrix_bench_code_"))
    sandbox = None
    try:
        sandbox = _make_sandbox(workdir, run_id=run_id, sample_id=sample_id)
        code, _out, err = sandbox.execute_python(program, timeout=timeout)
    except SandboxUnavailableError as exc:
        raise RealEngineError(f"the sandbox stopped working during the run: {str(exc)[:200]}") from exc
    finally:
        if sandbox is not None:
            sandbox.cleanup()
        shutil.rmtree(workdir, ignore_errors=True)
    if code == 125:  # `docker run` itself failed (image gone, bad option): not the model's fault
        raise RealEngineError(f"the sandbox could not start a container: {err.strip()[:200]}")
    if code == 0:
        return True, "passed"
    if code == -1:
        return False, "timed out"
    if code == 137:
        return False, "out of memory"
    last = next((ln for ln in reversed(err.strip().splitlines()) if ln.strip()), "")
    return False, (last[:120] or f"exit code {code}")


def run_code_task(
    task: BenchmarkTaskDef,
    *,
    run: BenchmarkRun,
    cfg: RealRunConfig,
    session: LocalModelSession,
    control: RunControl,
) -> tuple[BenchmarkTaskResult, dict[str, Any]]:
    from matrix_server.benchmarks.lm_eval_engine import CODE_FIXTURES, data_directory, fixture_label

    reason = sandbox_reason()
    if reason is not None:
        raise EngineUnavailable(reason)
    fixture = CODE_FIXTURES[task.name]
    directory, source = data_directory(fixture)
    problems = load_problems(directory)[: cfg.limit]
    if not problems:
        raise RealEngineError("the code fixture has no problem")
    calls_before, empty_before = session.answers, session.empty_answers
    control.update(task_samples_total=len(problems), task_samples_done=0, force=True)
    passed: list[bool] = []
    examples: list[dict[str, Any]] = []
    for index, problem in enumerate(problems):
        prompt, entry_point = str(problem["prompt"]), str(problem["entry_point"])
        if cfg.api == "completions":
            answer = session.complete(prompt, max_tokens=cfg.max_tokens, stop=COMPLETION_STOPS)
        else:
            answer = session.chat(CHAT_PROMPT.format(prompt=prompt), max_tokens=cfg.max_tokens)
        program = own_scoring.code_program(
            own_scoring.extract_code(answer, prompt, entry_point), str(problem["test"]), entry_point
        )
        control.check()
        timeout = max(1.0, min(PROBLEM_TIMEOUT_SECONDS, control.remaining()))
        ok, outcome = (False, "empty answer")
        if answer.strip():
            ok, outcome = run_program(program, run_id=run.id, sample_id=f"p{index}", timeout=timeout)
        passed.append(ok)
        if len(examples) < MAX_EXAMPLES:
            examples.append(
                {
                    "prompt": str(problem["task_id"])[:_EXAMPLE_CHARS],
                    "target": "tests pass",
                    "response": answer[:_EXAMPLE_CHARS],
                    "outcome": outcome,
                }
            )
        control.update(task_samples_done=index + 1)
    empty = ensure_answered(session, calls_before=calls_before, empty_before=empty_before)
    n = len(passed)
    rate = sum(passed) / n
    metrics: dict[str, float] = {"pass@1": round(rate, 6)}
    if n > 1:
        metrics["pass@1_stderr"] = round(math.sqrt(rate * (1 - rate) / (n - 1)), 6)
    details = {
        "engine": "docker-sandbox",
        "engine_version": None,
        "sandbox_image": _sandbox_image(),
        "fixture": f"fixture:{fixture}",
        "fixture_note": "small original problems in the style of the benchmark; not comparable with the public leaderboard",
        "fixture_label": fixture_label(source),
        "comparable_with_published": False,
        "data_source": source,
        "scoring": "pass@1: one greedy answer per problem, its tests run in the Docker sandbox",
        "model": session.model,
        "api": cfg.api,
        "limit": cfg.limit,
        "samples": n,
        "passed": sum(passed),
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
        sample_count=n,
        primary_metric="pass@1",
        primary_score=round(rate, 4),
        simulated=False,
        metrics=metrics,
        latency_ms_p50=percentile(session.latencies_ms, 50),
        latency_ms_p95=percentile(session.latencies_ms, 95),
    )
    return result, details
