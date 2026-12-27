"""Tool registration, with input schemas every client accepts.

The same tools are read by Claude, by Gemini (Antigravity) and by GPT (ChatGPT, Codex), and not all of them take
every JSON Schema feature. Pydantic writes an optional value as `anyOf: [X, null]` and a nested model as a `$ref`;
here both are written out plainly, which is also shorter. What the tool accepts does not change: the arguments are
still validated by the function's own types.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from mcp.server.mcpserver.tools import Tool
from mcp_types import ToolAnnotations


def plain_schema(node: Any, defs: dict[str, Any] | None = None) -> Any:
    """`node` with every `$ref` written in place and every "or null" dropped."""
    if isinstance(node, list):
        return [plain_schema(n, defs) for n in node]
    if not isinstance(node, dict):
        return node
    defs = node.get("$defs", defs) or {}
    if "$ref" in node:
        target = defs[node["$ref"].rsplit("/", 1)[-1]]
        node = {**target, **{k: v for k, v in node.items() if k != "$ref"}}
    options = [o for o in node.get("anyOf", []) if o != {"type": "null"}]
    if len(options) == 1 and "anyOf" in node:
        node = {**options[0], **{k: v for k, v in node.items() if k != "anyOf"}}
        return plain_schema(node, defs)
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key == "$defs" or (key == "default" and value is None):
            continue
        if key == "properties":  # its keys are argument names, not schema keywords
            out[key] = {name: plain_schema(prop, defs) for name, prop in value.items()}
        elif key in ("default", "enum", "const", "required"):
            out[key] = value
        else:
            out[key] = plain_schema(value, defs)
    return out


class Toolbox:
    def __init__(self) -> None:
        self.tools: list[Tool] = []

    def add(self, title: str, annotations: ToolAnnotations) -> Callable[[Callable[..., str]], Callable[..., str]]:
        def decorate(fn: Callable[..., str]) -> Callable[..., str]:
            description = " ".join((fn.__doc__ or "").split())
            tool = Tool.from_function(
                fn, title=title, description=description, annotations=annotations, structured_output=False
            )
            tool.parameters = plain_schema(tool.parameters)
            self.tools.append(tool)
            return fn

        return decorate
