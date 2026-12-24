"""RoutesClient (G1, ciclo 11): the requests it sends to `/api/v1/gateway/routes`."""

from __future__ import annotations

import json

import httpx

import matrix_sdk as mx


def test_routes_client_requests() -> None:
    calls: list[tuple[str, str, dict | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url)[len("https://matrix.local") :],
                      json.loads(request.content) if request.content else None))
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(200, json={"name": "chat", "arms": []})

    client = mx.MatrixClient(
        api_key="mx_test", endpoint="https://matrix.local", transport=httpx.MockTransport(handler)
    )
    base = {"name": "base", "model": "ollama/qwen2.5:0.5b"}
    assert client.routes is client.routes
    client.routes.create("chat", [base, {"name": "tuned", "model": "matrix/a@champion", "weight": 3}])
    client.routes.update("chat", arms=[{**base, "weight": 0}], description="d")
    client.routes.list()
    client.routes.get("chat")
    client.routes.results("chat")
    client.routes.results("chat", window_hours=24)
    assert client.routes.delete("chat") is None

    path = "/api/v1/gateway/routes"
    assert calls == [
        ("POST", path, {"name": "chat", "arms": [
            {"weight": 1, **base}, {"name": "tuned", "model": "matrix/a@champion", "weight": 3}]}),
        ("PATCH", f"{path}/chat", {"arms": [{**base, "weight": 0}], "description": "d"}),
        ("GET", path, None),
        ("GET", f"{path}/chat", None),
        ("GET", f"{path}/chat/results", None),
        ("GET", f"{path}/chat/results?window_hours=24", None),
        ("DELETE", f"{path}/chat", None),
    ]
