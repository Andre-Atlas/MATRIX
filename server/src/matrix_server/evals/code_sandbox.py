"""The `code` node of the `dag` metric (N2, cycle 10): one `check(case) -> bool` in the hardened Docker sandbox.

The code comes from a metric spec, so it never runs in the server or worker process: each verdict is one fresh
container (`sandboxes.runner.DockerSandbox`: no network, read-only, uid 65534, no capabilities, bounded
memory/pids/CPU/time). Without Docker there is no fallback, only `CodeSandboxUnavailable`.

The program passes the case and the code as data (compressed, inside the `python -c` text) and answers with its
exit status. It runs with a fixed hash seed and `random` seed, so the same code on the same case gives the same
verdict; code that reads the clock or `os.urandom` is the author's choice.
"""

from __future__ import annotations

import base64
import json
import re
import shutil
import tempfile
import zlib
from pathlib import Path
from typing import Any

from matrix_server.evals.budget import call_timeout

__all__ = ["CODE_TIMEOUT_S", "CodeCheckError", "CodeSandboxUnavailable", "build_program", "run_check"]

CODE_TIMEOUT_S = 10.0  # container start included
SANDBOX_POLICY: dict[str, Any] = {"memory": "256m", "pids_limit": 64, "cpus": 1.0}
# Linux takes at most 128 KiB per argument, and the program is one argument of `python -c`.
MAX_PROGRAM_BYTES = 120_000

_TRUE, _FALSE, _RAISED, _NOT_BOOL = 41, 42, 70, 71
_ERROR_NAME_RX = re.compile(r"^MATRIX-ERROR ([A-Za-z_][A-Za-z0-9_]{0,59})$", re.MULTILINE)

_PROGRAM = """\
import os, sys
if os.environ.get("PYTHONHASHSEED") != "0":
    os.environ["PYTHONHASHSEED"] = "0"
    os.execv(sys.executable, sys.orig_argv)
import base64, json, random, zlib
random.seed(0)
data = json.loads(zlib.decompress(base64.b64decode("{payload}")))
status = {raised}
try:
    scope = {{"__name__": "dag_node"}}
    exec(compile(data["code"], "<dag node>", "exec"), scope)
    verdict = scope["check"](data["case"])
    status = {true} if verdict is True else {false} if verdict is False else {not_bool}
except BaseException as exc:
    print("\\nMATRIX-ERROR " + type(exc).__name__, file=sys.stderr)
sys.stdout.flush()
sys.stderr.flush()
os._exit(status)
"""


class CodeSandboxUnavailable(RuntimeError):
    """The sandbox cannot run code now. The message is the server's own text, safe to show."""


class CodeCheckError(RuntimeError):
    """The code ran and gave no verdict (it raised, timed out, returned something else)."""


def build_program(source: str, case: dict[str, Any]) -> str:
    raw = json.dumps({"code": source, "case": case}, ensure_ascii=False, default=str).encode("utf-8", "replace")
    payload = base64.b64encode(zlib.compress(raw, 9)).decode("ascii")
    program = _PROGRAM.format(payload=payload, true=_TRUE, false=_FALSE, raised=_RAISED, not_bool=_NOT_BOOL)
    if len(program) > MAX_PROGRAM_BYTES:
        raise CodeCheckError("the case is too large for a code node")
    return program


def _make_sandbox(workdir: Path) -> Any:
    """One hardened container per verdict (tests replace this to run without a Docker daemon)."""
    from matrix_server.sandboxes.runner import DockerSandbox

    return DockerSandbox(workdir=workdir, sandbox_policy=SANDBOX_POLICY, run_id="dag", sample_id="code")


def run_check(source: str, case: dict[str, Any]) -> bool:
    """The verdict of `check(case)` run in a fresh container."""
    from matrix_server.sandboxes.runner import SandboxUnavailableError

    program = build_program(source, case)
    workdir = Path(tempfile.mkdtemp(prefix="matrix_dag_code_"))
    sandbox = None
    try:
        sandbox = _make_sandbox(workdir)
        status, _out, err = sandbox.execute_python(program, timeout=call_timeout(CODE_TIMEOUT_S))
    except SandboxUnavailableError as exc:
        raise CodeSandboxUnavailable("the Docker daemon is not available") from exc
    finally:
        if sandbox is not None:
            sandbox.cleanup()
        shutil.rmtree(workdir, ignore_errors=True)
    if status in (_TRUE, _FALSE):
        return status == _TRUE
    if status == 125:  # `docker run` itself failed: the image is missing or an option was refused
        raise CodeSandboxUnavailable("the sandbox container did not start (is the sandbox image present?)")
    if status == -1:
        raise CodeCheckError("the code timed out")
    if status == 137:
        raise CodeCheckError("the code ran out of memory")
    if status == _NOT_BOOL:
        raise CodeCheckError("check() must return True or False")
    if status == _RAISED:
        name = _ERROR_NAME_RX.findall(err)
        raise CodeCheckError(f"the code raised {name[-1] if name else 'an error'}")
    raise CodeCheckError(f"the code stopped with exit status {status}")
