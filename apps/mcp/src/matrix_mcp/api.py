"""The MATRIX API seen from the tools: one client, errors the model can act on, answers cut to a readable size."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

import httpx
from mcp.server.mcpserver.exceptions import ToolError

from matrix_mcp.config import Config, ConfigError

TIMEOUT_SECONDS = 30.0
MAX_ANSWER_CHARS = 40_000  # about 10 thousand tokens, where Claude Code starts to warn about a large answer
MAX_ERROR_CHARS = 1_000


def seg(value: str) -> str:
    """One path segment: `/`, `?` and `#` stay inside it, and `.`/`..` (which httpx resolves) are refused."""
    if value in ("", ".", ".."):
        raise ToolError(f"invalid id or name: {value!r}")
    return quote(value, safe="")


def shorten(value: Any, max_chars: int) -> Any:
    """`value` with every string longer than `max_chars` cut, saying how much was left out."""
    if isinstance(value, str):
        if len(value) <= max_chars:
            return value
        return f"{value[:max_chars]}… [+{len(value) - max_chars} chars]"
    if isinstance(value, dict):
        return {k: shorten(v, max_chars) for k, v in value.items()}
    if isinstance(value, list):
        return [shorten(v, max_chars) for v in value]
    return value


def compact(value: Any) -> Any:
    """Without the fields that say nothing (null, empty text, list or object). Zero and false stay."""
    if isinstance(value, dict):
        cleaned = {k: compact(v) for k, v in value.items()}
        return {k: v for k, v in cleaned.items() if v is not None and v != "" and v != [] and v != {}}
    if isinstance(value, list):
        return [compact(v) for v in value]
    return value


def render(value: Any) -> str:
    """The answer of a tool: compact JSON, cut with a hint when it is still too large."""
    text = json.dumps(compact(value), ensure_ascii=False, separators=(",", ":"))
    if len(text) <= MAX_ANSWER_CHARS:
        return text
    left = len(text) - MAX_ANSWER_CHARS
    return (
        f"{text[:MAX_ANSWER_CHARS]}\n[answer cut: {left} more characters. "
        "Ask for fewer items, a smaller max_chars or a single item.]"
    )


def pick(item: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {k: item[k] for k in keys if k in item}


def _detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return ""
    detail = body.get("detail", body) if isinstance(body, dict) else body
    text = detail if isinstance(detail, str) else json.dumps(detail, ensure_ascii=False)
    return text[:MAX_ERROR_CHARS]


class MatrixApi:
    def __init__(self, config: Config, transport: httpx.BaseTransport | None = None) -> None:
        self.config = config
        # trust_env=False: a proxy of the environment must not see the key, and the API is on this machine.
        # Redirects are not followed (httpx's default), so the key never goes to another address.
        self._http = httpx.Client(
            base_url=config.endpoint, timeout=TIMEOUT_SECONDS, trust_env=False, transport=transport
        )

    def close(self) -> None:
        self._http.close()

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        body: Any = None,
        timeout: float = TIMEOUT_SECONDS,
        auth: bool = True,
        ok: tuple[int, ...] = (),
    ) -> Any:
        try:
            headers = {"Authorization": f"Bearer {self.config.api_key()}"} if auth else {}
        except ConfigError as exc:
            raise ToolError(str(exc)) from exc
        query = {k: v for k, v in (params or {}).items() if v is not None}
        try:
            response = self._http.request(method, path, params=query, json=body, headers=headers, timeout=timeout)
        except httpx.TimeoutException as exc:
            raise ToolError(f"MATRIX did not answer {method} {path} within {timeout:g} s") from exc
        except httpx.HTTPError as exc:
            raise ToolError(
                f"MATRIX is not answering at {self.config.endpoint}. Start it with `make start` in the MATRIX folder."
            ) from exc
        if response.is_success or response.status_code in ok:
            try:
                return response.json() if response.content else None
            except ValueError as exc:
                raise ToolError(f"{self.config.endpoint} answered something that is not the MATRIX API") from exc
        raise ToolError(self._explain(response))

    def get(self, path: str, **params: Any) -> Any:
        return self.request("GET", path, params=params)

    def post(self, path: str, body: Any, *, timeout: float = TIMEOUT_SECONDS) -> Any:
        return self.request("POST", path, body=body, timeout=timeout)

    @staticmethod
    def _explain(response: httpx.Response) -> str:
        status, detail = response.status_code, _detail(response)
        hint = {
            401: " The key is wrong or was revoked: run `make mcp-key` again.",
            403: " The key does not have this permission (writing needs a key made with WRITE=1;"
            " some actions are only for an admin, in the web).",
            429: " Too many requests: wait before trying again.",
        }.get(status, "")
        return f"MATRIX answered {status}{': ' + detail if detail else ''}.{hint}"
