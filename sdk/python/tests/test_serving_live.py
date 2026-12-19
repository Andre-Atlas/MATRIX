"""S1 (ciclo 9) against a real MATRIX server: `serve-version` end to end.

The server runs over loopback in a subprocess (the server's own virtualenv) with a throwaway Ollama on 127.0.0.1
as its only local model server (it answers `/api/tags`; nothing else). The SDK uploads an adapter with `log_model`,
`serve_version` downloads it, writes the Modelfile and runs a recorded `ollama create` (the real one runs on the
Mac in the V1), which adds the tag to the fake; the server checks the tag and stores the binding, and
`name@alias` resolves to it. Without the server's virtualenv the module is skipped with that reason.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest
from test_data_sets_live import SERVER_PYTHON, _project

import matrix_sdk as mx
from matrix_sdk import serving

pytestmark = pytest.mark.skipif(not SERVER_PYTHON.exists(), reason="matrix-server virtualenv not found")

DIGEST = "e" * 64


class _Ollama:
    def __init__(self) -> None:
        self.models: list[dict[str, str]] = [{"name": "qwen2.5:0.5b", "digest": "f" * 64}]
        self.paths: list[str] = []


@pytest.fixture(scope="module")
def ollama_and_live():
    """A fake Ollama on 127.0.0.1; the live server lists it as its only local model server."""
    state = _Ollama()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            state.paths.append(self.path)
            body = json.dumps({"models": state.models} if self.path == "/api/tags" else {"error": "nope"}).encode()
            self.send_response(200 if self.path == "/api/tags" else 404)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_POST = do_GET

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        yield state, url
    finally:
        srv.shutdown()
        srv.server_close()


def _start_server(tmp: Path, ollama_url: str):
    env = {k: v for k, v in os.environ.items() if not k.startswith("MATRIX_") and "PROXY" not in k.upper()}
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server_env = {
        **env,
        "MATRIX_DATABASE_URL": f"sqlite:///{tmp / 'live.db'}",
        "MATRIX_SPAN_STORE": "memory",
        "MATRIX_ARTIFACT_LOCAL_DIR": str(tmp / "artifacts"),
        "MATRIX_ADMIN_TOKEN": "live-admin-token",
        "MATRIX_LOCAL_MODEL_ENDPOINTS": ollama_url,
        "MATRIX_LOCAL_LLM_URL": ollama_url,
    }
    log = (tmp / "server.log").open("wb")
    proc = subprocess.Popen(
        [str(SERVER_PYTHON), "-m", "uvicorn", "matrix_server.app:create_app", "--factory", "--host", "127.0.0.1",
         "--port", str(port), "--log-level", "warning"],
        env=server_env, cwd=SERVER_PYTHON.parents[2], stdout=log, stderr=subprocess.STDOUT,
    )
    endpoint = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 60
    while True:
        if proc.poll() is not None:
            raise RuntimeError(f"server exited early:\n{(tmp / 'server.log').read_text()}")
        try:
            if httpx.get(f"{endpoint}/health", timeout=1, trust_env=False).status_code == 200:
                return proc, log, endpoint
        except httpx.HTTPError:
            pass
        if time.monotonic() > deadline:
            raise RuntimeError("server did not start")
        time.sleep(0.2)


@pytest.fixture(scope="module")
def server(ollama_and_live, tmp_path_factory):
    """`uvicorn` over loopback in the server's virtualenv, like `test_data_sets_live`, on SQLite."""
    state, url = ollama_and_live
    proc, log, endpoint = _start_server(tmp_path_factory.mktemp("s1live"), url)
    try:
        yield state, url, endpoint
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()


def test_serve_version_end_to_end(server, tmp_path: Path) -> None:
    state, ollama_url, endpoint = server
    client = mx.MatrixClient(_project(endpoint), endpoint, timeout=30.0)
    try:
        adapter = tmp_path / "adapter"
        adapter.mkdir()
        (adapter / "adapters.safetensors").write_bytes(b"\0" * 64)
        (adapter / "adapter_config.json").write_text('{"r": 8}')
        name = f"lora-{uuid.uuid4().hex[:6]}"
        logged = client.registry.log_model(adapter, name, model_type="lora", lora_config={"base_model": "qwen2.5:0.5b"})
        model_id, version = logged["model_id"], logged["version"]

        created: list[list[str]] = []

        def fake_ollama_create(cmd):
            created.append(list(cmd))
            assert Path(cmd[cmd.index("-f") + 1]).read_text().startswith("FROM qwen2.5:0.5b\nADAPTER ")
            state.models.append({"name": cmd[2], "digest": DIGEST})
            return subprocess.CompletedProcess(cmd, 0, stdout="success", stderr="")

        out = serving.serve_version(
            model_id, version, client=client, runner=fake_ollama_create, ollama_host=ollama_url, workdir=tmp_path,
        )
        tag = f"matrix-{name}:v{version}"
        assert out["tag"] == tag and out["digest"] == DIGEST and out["kind"] == "adapter"
        assert created and created[0][1:3] == ["create", tag]

        detail = client.registry.get(model_id)
        served = {v["version"]: v["serving"] for v in detail["versions"]}[version]
        assert served["provider"] == "ollama" and served["model"] == tag and served["digest"] == DIGEST

        client.registry.set_alias(model_id, "canary", version)
        assert client.registry.resolve(f"{name}@canary")["model"] == tag

        with pytest.raises(httpx.HTTPStatusError) as exc:
            client.registry.serve(model_id, version, "never-created:v1")
        assert exc.value.response.status_code == 422
        assert "does not exist on the local Ollama" in exc.value.response.json()["detail"]

        client.registry.unserve(model_id, version)
        with pytest.raises(httpx.HTTPStatusError) as exc:
            client.registry.resolve(f"{name}@canary")
        assert exc.value.response.status_code == 409
        # The server only asked the model server for its tag list.
        assert set(state.paths) == {"/api/tags"}
    finally:
        client._http.close()
