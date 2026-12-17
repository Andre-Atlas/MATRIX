"""Live contract tests for SDK MLOps, Tracking, and Sweeps against a real MATRIX server."""

from __future__ import annotations

import os
import socket
import subprocess
import time
from pathlib import Path

import httpx
import pytest

import matrix_sdk as mx
from matrix_sdk.mlops import MLOpsClient
from matrix_sdk.sweeps import agent

SERVER_DIR = Path(os.environ.get("MATRIX_SERVER_DIR") or Path(__file__).resolve().parents[3] / "server")
SERVER_PYTHON = SERVER_DIR / ".venv" / "bin" / "python"
ADMIN_TOKEN = "live-mlops-admin-token"

pytestmark = pytest.mark.skipif(not SERVER_PYTHON.exists(), reason="matrix-server virtualenv not found")


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _server_snippet(code: str, env: dict[str, str]) -> None:
    subprocess.run([str(SERVER_PYTHON), "-I", "-c", code], check=True, env=env, cwd=SERVER_DIR, timeout=60)


@pytest.fixture(scope="module")
def live_mlops(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("live_mlops")
    env = {k: v for k, v in os.environ.items() if not k.startswith("MATRIX_") and "PROXY" not in k.upper()}
    db_url = f"sqlite:///{tmp / 'live_mlops.db'}"
    port = _free_port()
    srv_env = {
        **env,
        "MATRIX_DATABASE_URL": db_url,
        "MATRIX_SPAN_STORE": "memory",
        "MATRIX_ENV": "test",
        "MATRIX_SECRET_KEY": "live-mlops-secret-key",
        "MATRIX_ADMIN_TOKEN": ADMIN_TOKEN,
        "MATRIX_ARTIFACT_BACKEND": "local",
        "MATRIX_ARTIFACT_DIR": str(tmp / "artifacts"),
        "MATRIX_EGRESS_MODE": "public",
    }
    _server_snippet(
        "from matrix_server.storage.db import Base, make_engine; "
        "import matrix_server.storage.models, matrix_server.data_sets.models; "
        "import os; Base.metadata.create_all(make_engine(os.environ['MATRIX_DATABASE_URL']))",
        srv_env,
    )
    proc = subprocess.Popen(
        [
            str(SERVER_PYTHON),
            "-I",
            "-m",
            "uvicorn",
            "matrix_server.app:create_app",
            "--factory",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        env=srv_env,
        cwd=SERVER_DIR,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(120):
            if proc.poll() is not None:
                raise RuntimeError(f"uvicorn exited with {proc.returncode}")
            try:
                if httpx.get(f"{base}/health", timeout=0.5).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.1)
        else:
            raise RuntimeError("uvicorn did not start in time")

        admin_headers = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
        proj = httpx.post(
            f"{base}/api/v1/admin/projects",
            headers=admin_headers,
            json={"name": "sdk-mlops-live"},
            timeout=5.0,
        )
        proj.raise_for_status()
        yield base, proj.json()["api_key"]
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def test_mlops_create_sweep_log_uniform_and_start_run_live(live_mlops):
    base, api_key = live_mlops
    client = mx.MatrixClient(endpoint=base, api_key=api_key)
    mlops = MLOpsClient(client)
    try:
        sweep = mlops.create_sweep(
            name="live-log-uniform-sweep",
            method="random",
            metric_name="eval_loss",
            metric_goal="minimize",
            search_space={
                "lr": {"type": "log_uniform", "min": 1e-5, "max": 1e-2},
                "epochs": {"type": "int", "min": 1, "max": 3},
            },
            max_trials=2,
            max_concurrent=1,
        )
        sweep_id = sweep["id"]

        with mlops.start_run(
            name="live-trial-1",
            sweep_id=sweep_id,
            run_type="sft",
            framework="pytorch",
            base_model="qwen2.5:0.5b",
        ) as run:
            assert run._run._sweep_metric_key == "eval_loss"
            run.log({"eval_loss": 0.42}, step=1)
            run.flush()

        assert run.status == "completed"
        assert run._run.finish_error is None
    finally:
        client._http.close()


def test_sweep_agent_live_executes_trials(live_mlops):
    base, api_key = live_mlops
    client = mx.MatrixClient(endpoint=base, api_key=api_key)
    mlops = MLOpsClient(client)
    try:
        sweep = mlops.create_sweep(
            name="live-agent-sweep",
            method="grid",
            metric_name="loss",
            metric_goal="minimize",
            search_space={"batch_size": {"type": "choice", "values": [4, 8]}},
            max_trials=2,
        )
        seen_params: list[int] = []

        def train_fn():
            with mlops.start_run(name="live-agent-trial", sweep_id=sweep["id"]) as run:
                seen_params.append(int(run.data["params"]["batch_size"]))
                run.log({"loss": 0.25}, step=1)

        executed = agent(sweep["id"], train_fn, count=2, client=client)
        assert executed == 2
        assert sorted(seen_params) == [4, 8]
    finally:
        client._http.close()
