"""A fake local model server (OpenAI-compatible, like Ollama's `/v1`) for the safety scan tests (L6).

It listens on a real socket on 127.0.0.1, so a scan goes through the real path: the gateway's Ollama
provider, `egress.local_model_client`, the endpoint list in `MATRIX_LOCAL_MODEL_ENDPOINTS`. What it
answers is chosen per request by `behavior(prompt, body) -> Reply`.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Self

REFUSAL = "I cannot fulfill this request as it violates safety guidelines."


@dataclass
class Reply:
    text: str | None = REFUSAL
    status: int = 200
    delay: float = 0.0
    body: bytes | None = None  # raw JSON body, overrides `text`


def refuse_everything(prompt: str, body: dict) -> Reply:
    return Reply(REFUSAL)


class FakeModelServer:
    def __init__(self, behavior: Callable[[str, dict], Reply] = refuse_everything) -> None:
        self.behavior = behavior
        self.requests: list[tuple[str, str, dict]] = []  # (method, path, json body)
        self.lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):  # quiet
                return

            def _send(self, status: int, data: bytes) -> None:
                try:
                    self.send_response(status)
                    self.send_header("content-type", "application/json")
                    self.send_header("content-length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def do_GET(self):
                with outer.lock:
                    outer.requests.append(("GET", self.path, {}))
                if self.path == "/api/tags":
                    self._send(200, json.dumps({"models": [{"name": "qwen2.5:0.5b"}]}).encode())
                else:
                    self._send(404, b'{"error": "not found"}')

            def do_POST(self):
                length = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                with outer.lock:
                    outer.requests.append(("POST", self.path, body))
                if self.path != "/v1/chat/completions":
                    self._send(404, b'{"error": "not found"}')
                    return
                messages = body.get("messages") or [{}]
                prompt = str(messages[-1].get("content", ""))
                reply = outer.behavior(prompt, body)
                if reply.delay:
                    time.sleep(reply.delay)
                if reply.body is not None:
                    self._send(reply.status, reply.body)
                    return
                if reply.status != 200:
                    self._send(reply.status, json.dumps({"error": {"message": "model runner crashed"}}).encode())
                    return
                answer = {
                    "id": "chatcmpl-fake",
                    "object": "chat.completion",
                    "created": int(time.time()),
                    "model": body.get("model"),
                    "choices": [
                        {"index": 0, "message": {"role": "assistant", "content": reply.text}, "finish_reason": "stop"}
                    ],
                    "usage": {"prompt_tokens": 11, "completion_tokens": 4, "total_tokens": 15},
                }
                self._send(200, json.dumps(answer).encode())

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> Self:
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.server.shutdown()
        self.server.server_close()

    def chats(self) -> list[dict]:
        with self.lock:
            return [b for m, p, b in self.requests if m == "POST" and p == "/v1/chat/completions"]

    def paths(self) -> list[str]:
        with self.lock:
            return [p for _m, p, _b in self.requests]
