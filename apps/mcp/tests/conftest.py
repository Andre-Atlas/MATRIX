"""A real MATRIX for the tools: API and worker from the server's own virtualenv, on SQLite, with a throwaway model server
on 127.0.0.1 in the place of Ollama."""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

SERVER_DIR = Path(__file__).resolve().parents[3] / "server"
SERVER_BIN = SERVER_DIR / ".venv" / "bin"
TRACE_ID = "5b8efff798038103d269b633813fc60c"
ROOT_SPAN = "00f067aa0ba902b7"
LLM_SPAN = "00f067aa0ba902b8"


@dataclass(frozen=True)
class Live:
    endpoint: str
    read_key: str
    write_key: str
    env: dict[str, str]


class _Ollama(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, body: dict) -> None:
        raw = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self._send({"models": [{"name": "qwen2.5:0.5b", "digest": "f" * 64}]})

    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
        if self.path != "/api/chat" and asked.get("stream"):  # the playground measures the time to the first token
            chunk = {"id": "c1", "model": "qwen2.5:0.5b", "choices": [
                {"index": 0, "delta": {"role": "assistant", "content": "Paris"}, "finish_reason": "stop"}]}
            usage = {"id": "c1", "choices": [], "usage": {
                "prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4}}
            raw = "".join(f"data: {json.dumps(e)}\n\n" for e in (chunk, usage)) + "data: [DONE]\n\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(raw.encode())
            return
        answer = {"role": "assistant", "content": "Paris"}
        if self.path == "/api/chat":
            self._send({"model": "qwen2.5:0.5b", "message": answer, "done": True, "prompt_eval_count": 3,
                        "eval_count": 1})
        else:
            self._send({"id": "c1", "model": "qwen2.5:0.5b", "choices": [
                {"index": 0, "message": answer, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4}})


def _otlp(now_ns: int) -> dict:
    def attrs(**values: object) -> list[dict]:
        return [
            {"key": k.replace("__", "."), "value": {"intValue": v} if isinstance(v, int) else {"stringValue": v}}
            for k, v in values.items()
        ]

    def span(span_id: str, name: str, start_ms: int, parent: str = "", status: dict | None = None, **values) -> dict:
        return {
            "traceId": TRACE_ID, "spanId": span_id, "parentSpanId": parent, "name": name, "kind": 1,
            "startTimeUnixNano": str(now_ns + start_ms * 1_000_000),
            "endTimeUnixNano": str(now_ns + (start_ms + 40) * 1_000_000),
            "attributes": attrs(**values), "status": status or {"code": 1},
        }

    spans = [
        span(ROOT_SPAN, "assistente", 0, openinference__span__kind="AGENT", input__value="Qual a capital da França?",
             output__value="Lyon"),
        span(LLM_SPAN, "resposta", 5, parent=ROOT_SPAN, status={"code": 2, "message": "tempo esgotado"},
             openinference__span__kind="LLM", llm__model_name="qwen2.5:0.5b",
             input__value="pergunta longa " * 200, output__value="Lyon", llm__token_count__prompt=12),
    ]
    return {"resourceSpans": [{"resource": {}, "scopeSpans": [{"scope": {}, "spans": spans}]}]}


def _admin(env: dict[str, str], *args: str) -> str:
    return subprocess.run(
        [str(SERVER_BIN / "matrix-admin"), *args], env=env, cwd=SERVER_DIR, check=True, capture_output=True, text=True,
        timeout=60,
    ).stdout


def _key(output: str) -> str:
    return re.search(r"^api_key: (\S+)$", output, re.MULTILINE).group(1)


@pytest.fixture(scope="session")
def live(tmp_path_factory):
    if not SERVER_BIN.exists():  # a failure, not a skip: without the server these tests would prove nothing
        pytest.fail("run `uv sync` in server/ first: these tests start the real API")
    tmp = tmp_path_factory.mktemp("matrix")
    ollama = ThreadingHTTPServer(("127.0.0.1", 0), _Ollama)
    ollama.daemon_threads = True
    threading.Thread(target=ollama.serve_forever, daemon=True).start()
    ollama_url = f"http://127.0.0.1:{ollama.server_address[1]}"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = {k: v for k, v in os.environ.items() if not k.startswith("MATRIX_") and "PROXY" not in k.upper()}
    env |= {
        "MATRIX_DATABASE_URL": f"sqlite:///{tmp / 'live.db'}",
        "MATRIX_SPAN_STORE": "memory",
        "MATRIX_ARTIFACT_LOCAL_DIR": str(tmp / "artifacts"),
        "MATRIX_LOCAL_MODEL_ENDPOINTS": ollama_url,
        "MATRIX_LOCAL_LLM_URL": ollama_url,
        "MATRIX_HOST": "127.0.0.1",
        "MATRIX_PORT": str(port),
    }
    ingest_key = _key(_admin(env, "create-project", "demo"))
    keys = [_key(_admin(env, "create-key", "demo", "--scopes", s)) for s in ("read", "read,write")]
    endpoint = f"http://127.0.0.1:{port}"
    log = (tmp / "server.log").open("wb")
    processes = []
    try:
        for name in ("matrix-api", "matrix-worker"):
            processes.append(subprocess.Popen(
                [str(SERVER_BIN / name)], env=env, cwd=SERVER_DIR, stdout=log, stderr=subprocess.STDOUT
            ))
        deadline = time.monotonic() + 60
        with httpx.Client(base_url=endpoint, trust_env=False, timeout=5) as http:
            while True:
                try:
                    if http.get("/ready").status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                if time.monotonic() > deadline or processes[0].poll() is not None:
                    raise RuntimeError(f"the API did not start:\n{(tmp / 'server.log').read_text()}")
                time.sleep(0.2)
            sent = http.post(
                "/v1/traces", json=_otlp(time.time_ns()), headers={"Authorization": f"Bearer {ingest_key}"}
            )
            assert sent.status_code == 200, sent.text
        yield Live(endpoint, *keys, env)
    finally:
        for process in processes:
            process.terminate()
        for process in processes:
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()
        ollama.shutdown()
        ollama.server_close()
        log.close()
