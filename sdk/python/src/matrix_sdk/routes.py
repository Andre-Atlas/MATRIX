"""A/B routes of the gateway (`/api/v1/gateway/routes`, G1 of ciclo 11).

A route splits the chat calls of a project between local models. The app calls the gateway with
`model="route/<name>"` and sends its session in the `x-matrix-session-id` header, so each session keeps its arm:

    client = matrix_sdk.init()
    client.routes.create("chat", [
        {"name": "base", "model": "ollama/qwen2.5:0.5b", "weight": 1},
        {"name": "tuned", "model": "matrix/assistant@champion", "weight": 1},
    ])
    ...
    for arm in client.routes.results("chat")["arms"]:
        print(arm["arm"], arm["requests"], arm["error_rate"], arm["latency_p50_ms"], arm["scores"])
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any

from .client import _seg

if TYPE_CHECKING:
    from .client import MatrixClient

_PATH = "/api/v1/gateway/routes"


def _arms(arms: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return [{"weight": 1, **arm} for arm in arms]


class RoutesClient:
    """Write needs a project admin; reading the routes and their results, a viewer."""

    def __init__(self, client: MatrixClient) -> None:
        self._client = client

    def create(
        self, name: str, arms: Iterable[Mapping[str, Any]], *, description: str | None = None
    ) -> dict[str, Any]:
        """A route of 1 to 8 arms, each `{"name", "model", "weight"}` (weight 1 when left out). The model is local
        (`ollama/<name>`) or a served `matrix/<registered model>@<alias>`; a paid provider is refused."""
        body: dict[str, Any] = {"name": name, "arms": _arms(arms)}
        if description is not None:
            body["description"] = description
        return dict(self._client._request("POST", _PATH, json=body))

    def list(self) -> dict[str, Any]:
        return dict(self._client._request("GET", _PATH))

    def get(self, name: str) -> dict[str, Any]:
        return dict(self._client._request("GET", f"{_PATH}/{_seg(name)}"))

    def update(
        self, name: str, *, arms: Iterable[Mapping[str, Any]] | None = None, description: str | None = None
    ) -> dict[str, Any]:
        """`arms` replaces the whole list. An arm that keeps its name and model keeps its results; a weight of 0
        pauses it."""
        body: dict[str, Any] = {}
        if arms is not None:
            body["arms"] = _arms(arms)
        if description is not None:
            body["description"] = description
        return dict(self._client._request("PATCH", f"{_PATH}/{_seg(name)}", json=body))

    def delete(self, name: str) -> None:
        self._client._request("DELETE", f"{_PATH}/{_seg(name)}")

    def results(self, name: str, *, window_hours: int | None = None) -> dict[str, Any]:
        """The arms side by side: volume, errors, p50/p95 of latency and TTFT, tokens and the mean of each score of
        their traces, with the number of samples. Default window: all the gateway log keeps (30 days)."""
        params = {"window_hours": window_hours} if window_hours is not None else {}
        return dict(self._client._request("GET", f"{_PATH}/{_seg(name)}/results", params=params))
