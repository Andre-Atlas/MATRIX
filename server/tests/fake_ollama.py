"""A throwaway Ollama on 127.0.0.1 for hermetic judge tests, including the ways it degrades.

`replies` is a queue of chat contents; when empty, `default_reply` is used. Degraded modes:
invalid JSON (`default_reply = "garbage"`), empty (`default_reply = ""`), slow (`delay_s`: the reply
waits that long, or until the fake is torn down) and down (`fail_status`). `on_chat` runs on every chat request (e.g. to simulate a lost job lease).
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from matrix_server import egress
from matrix_server.evals.providers import DEFAULT_LOCAL_JUDGE_MODEL

DEFAULT_JUDGE_MODEL = DEFAULT_LOCAL_JUDGE_MODEL


class FakeOllama:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.replies: list[str] = []
        self.default_reply = '{"statements": ["Paris is the capital of France."]}'
        self.redirect_to: str | None = None
        self.dim = 4
        self.delay_s = 0.0
        self.released = threading.Event()  # set on teardown: ends the slow replies still waiting
        self.fail_status: int | None = None
        self.on_chat: Callable[[], None] | None = None
        self.served_model: str | None = None  # the model name the chat answers carry (default: the one asked)
        self.tool_calls: list[dict[str, Any]] | None = None  # native tool calls the chat answers carry (N2)
        self.url = ""

    def chats(self) -> list[dict[str, Any]]:
        return [r["body"] for r in self.requests if r["path"] == "/api/chat"]


def _handler(fake: FakeOllama):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _reply(self, code: int, payload: Any, headers: dict[str, str] | None = None) -> None:
            body = json.dumps(payload).encode()
            try:
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)
            except OSError:  # the client gave up (slow mode)
                pass

        def do_GET(self):
            fake.requests.append({"method": "GET", "path": self.path, "body": None})
            if self.path == "/api/tags":
                self._reply(200, {"models": [{"name": DEFAULT_JUDGE_MODEL}, {"name": "all-minilm:latest"}]})
            else:
                self._reply(404, {"error": "nope"})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
            fake.requests.append({"method": "POST", "path": self.path, "body": body})
            if fake.redirect_to is not None:
                self._reply(307, {}, {"Location": fake.redirect_to})
                return
            if self.path == "/api/chat":
                if fake.on_chat is not None:
                    fake.on_chat()
                if fake.delay_s:
                    fake.released.wait(fake.delay_s)
                if fake.fail_status is not None:
                    self._reply(fake.fail_status, {"error": "model server failure"})
                    return
                content = fake.replies.pop(0) if fake.replies else fake.default_reply
                message = {"role": "assistant", "content": content}
                if fake.tool_calls is not None:
                    message["tool_calls"] = fake.tool_calls
                self._reply(200, {
                    "model": fake.served_model or body.get("model"),
                    "message": message,
                    "done": True,
                    "prompt_eval_count": 11,
                    "eval_count": 7,
                })
            elif self.path == "/v1/embeddings":
                inputs = body.get("input") or []
                data = [
                    {"index": i, "embedding": [float(len(t) % 7 + 1), 1.0, float(i), 0.5][: fake.dim]}
                    for i, t in enumerate(inputs)
                ]
                self._reply(200, {"data": data, "model": body.get("model")})
            else:
                self._reply(404, {"error": "nope"})

    return Handler


def clear_local_env(monkeypatch) -> None:
    for name in list(os.environ):
        if name.startswith(("MATRIX_EGRESS_", "MATRIX_LOCAL_", "MATRIX_JUDGE_", "MATRIX_GATEWAY_")):
            monkeypatch.delenv(name)
    for name in ("MATRIX_OPENAI_BASE_URL", "MATRIX_EMBEDDING_MODEL"):
        monkeypatch.delenv(name, raising=False)


@contextmanager
def serve_fake_ollama(monkeypatch) -> Iterator[FakeOllama]:
    """Serve a FakeOllama and make it the operator's only listed local model server."""
    clear_local_env(monkeypatch)
    state = FakeOllama()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _handler(state))
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    state.url = f"http://127.0.0.1:{srv.server_address[1]}"
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", state.url)
    monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", state.url)
    try:
        yield state
    finally:
        state.released.set()
        srv.shutdown()
        srv.server_close()
        egress.set_resolver_for_tests(None)
        egress.set_dialer_for_tests(None)
