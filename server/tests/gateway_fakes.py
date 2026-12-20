"""A fake local model server (OpenAI-compatible, like Ollama's `/v1`) on 127.0.0.1 for gateway tests.

It runs on a real socket so the gateway goes through the real local-model path (`egress`
`local_model_client` for buffered calls, `gateway.local_stream` for SSE), with the endpoint list
pointing at it. Behaviour is chosen by the model name:

- `slow-*`   : stream one chunk every 0.2 s for up to 50 chunks (cancellation tests);
- `redirect` : 302 to `/api/pull` (admin API, must never be reached);
- `boom`     : HTTP 500;
- `nousage`  : no `usage` in the answer (the gateway estimates it);
- `truncated`: the stream ends after two chunks with no usage and no `[DONE]` (a cut generation);
- `empty`    : an empty answer (`content: ""`, stream: `[DONE]` only);
- `nochoices`: `choices: []` in the buffered answer, a usage-only stream;
- `badjson`  : a body / stream chunk that is not valid JSON;
- anything else: a short answer with usage.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Self


class FakeLocalModelServer:
    def __init__(self) -> None:
        self.requests: list[tuple[str, str, dict]] = []  # (method, path, json body)
        self.disconnected = threading.Event()
        self.chunks_sent = 0
        self.tags: list[dict] = [{"name": "qwen2.5:0.5b"}]  # what `/api/tags` lists (tests add served tags)
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):  # quiet
                return

            def _json(self, status: int, obj: dict) -> None:
                data = json.dumps(obj).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                outer.requests.append(("GET", self.path, {}))
                if self.path == "/api/tags":
                    self._json(200, {"models": outer.tags})
                else:
                    self._json(404, {"error": "not found"})

            def do_POST(self):
                length = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                outer.requests.append(("POST", self.path, body))
                model = str(body.get("model", ""))
                if model == "redirect":
                    self.send_response(302)
                    self.send_header("location", "/api/pull")
                    self.send_header("content-length", "0")
                    self.end_headers()
                    return
                if model == "boom":
                    self._json(500, {"error": {"message": "model runner crashed"}})
                    return
                if self.path == "/v1/embeddings":
                    inputs = body.get("input")
                    inputs = [inputs] if isinstance(inputs, str) else inputs
                    self._json(
                        200,
                        {
                            "object": "list",
                            "model": model,
                            "data": [
                                {"object": "embedding", "index": i, "embedding": [0.1 * (i + 1)] * 8}
                                for i, _ in enumerate(inputs)
                            ],
                            "usage": {"prompt_tokens": 3 * len(inputs), "total_tokens": 3 * len(inputs)},
                        },
                    )
                    return
                if self.path != "/v1/chat/completions":
                    self._json(404, {"error": "not found"})
                    return
                if body.get("stream"):
                    self._stream(model, body)
                    return
                if model == "badjson":
                    raw = b"{not json"
                    self.send_response(200)
                    self.send_header("content-type", "application/json")
                    self.send_header("content-length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
                answer = {
                    "id": "chatcmpl-fake",
                    "object": "chat.completion",
                    "created": int(time.time()),
                    "model": model,
                    "choices": [
                        {"index": 0, "message": {"role": "assistant", "content": f"hello from {model}" if model.startswith("served-") else "hello from local"}, "finish_reason": "stop"}
                    ],
                }
                if model == "empty":
                    answer["choices"][0]["message"]["content"] = ""
                if model == "nochoices":
                    answer["choices"] = []
                if model != "nousage":
                    answer["usage"] = {"prompt_tokens": 11, "completion_tokens": 4, "total_tokens": 15}
                self._json(200, answer)

            def _stream(self, model: str, body: dict) -> None:
                self.send_response(200)
                self.send_header("content-type", "text/event-stream")
                self.send_header("connection", "close")
                self.end_headers()
                slow = model.startswith("slow-")
                words = ["w"] * 50 if slow else ["Hello", " from", " local"]
                if model == "empty" or model == "nochoices":
                    words = []
                if model == "truncated":
                    words = ["Hello", " fro"]
                try:
                    if model == "badjson":
                        self.wfile.write(b"data: {not json\n\n")
                        self.wfile.flush()
                        return
                    for i, w in enumerate(words):
                        chunk = {
                            "id": "chatcmpl-fake",
                            "object": "chat.completion.chunk",
                            "created": int(time.time()),
                            "model": model,
                            "choices": [{"index": 0, "delta": {"role": "assistant", "content": w}, "finish_reason": None}],
                        }
                        self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                        self.wfile.flush()
                        outer.chunks_sent += 1
                        if slow:
                            time.sleep(0.2)
                        elif i == 0:
                            # an SSE comment and a foreign field the gateway must not relay
                            self.wfile.write(b": keep-alive\n\nevent: injected\nretry: 1\n\n")
                    if model == "truncated":
                        self.wfile.flush()
                        return  # EOF with no usage chunk and no `[DONE]`
                    if (body.get("stream_options") or {}).get("include_usage") and model != "nousage":
                        usage = {"id": "chatcmpl-fake", "object": "chat.completion.chunk", "choices": [],
                                 "usage": {"prompt_tokens": 9, "completion_tokens": 3, "total_tokens": 12}}
                        self.wfile.write(f"data: {json.dumps(usage)}\n\n".encode())
                    self.wfile.write(b"data: [DONE]\n\n")
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    outer.disconnected.set()
                finally:
                    self.close_connection = True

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

    def paths(self) -> list[str]:
        return [p for _m, p, _b in self.requests]
