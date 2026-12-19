"""Token estimation for the gateway when the provider does not report usage (L2, audit MEDIUM 4).

The old pre-check counted whitespace-separated words (`len(text.split()) * 2`), so a long payload
without spaces was estimated at 2 tokens and slipped past the TPM limit. The estimate here depends
only on characters: about 4 ASCII characters per token (BPE tokenizers for English and code) and
one token per non-ASCII character (CJK, emoji and accented text tokenize far worse than ASCII), plus
a fixed overhead per chat message. It is deliberately conservative: it reserves rate-limit capacity
before the call and fills `usage` when the provider (or a cut-off stream) does not return it.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable
from typing import Any

CHARS_PER_TOKEN = 4
MESSAGE_OVERHEAD_TOKENS = 4  # role, separators and priming of each chat message
REPLY_PRIMING_TOKENS = 3


def estimate_text_tokens(text: str | None) -> int:
    """Tokens of `text`: ceil(ascii / 4) + non-ascii characters. 0 for empty text."""
    if not text:
        return 0
    if text.isascii():  # C-speed check: the common case needs no scan in Python (audit R-5)
        return math.ceil(len(text) / CHARS_PER_TOKEN)
    ascii_chars = len(text.encode("ascii", "ignore"))
    non_ascii = len(text) - ascii_chars
    return math.ceil(ascii_chars / CHARS_PER_TOKEN) + non_ascii


def _content_text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):  # OpenAI content parts: text parts count, others by their JSON size
        parts: list[str] = []
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                parts.append(str(part.get("text", "")))
            else:
                parts.append(json.dumps(part, separators=(",", ":"), default=str))
        return "\n".join(parts)
    return json.dumps(content, separators=(",", ":"), default=str)


def estimate_messages_tokens(messages: Iterable[dict[str, Any]]) -> int:
    """Prompt tokens of a chat request (content, name and tool calls of every message)."""
    total = 0
    count = 0
    for message in messages:
        count += 1
        total += MESSAGE_OVERHEAD_TOKENS
        total += estimate_text_tokens(_content_text(message.get("content")))
        if message.get("name"):
            total += estimate_text_tokens(str(message["name"]))
        if message.get("tool_calls"):
            total += estimate_text_tokens(_content_text(message["tool_calls"]))
    return total + (REPLY_PRIMING_TOKENS if count else 0)


def estimate_input_tokens(value: str | list[Any]) -> int:
    """Tokens of an embeddings `input` (a string or a list of strings)."""
    if isinstance(value, str):
        return estimate_text_tokens(value)
    return sum(estimate_text_tokens(v if isinstance(v, str) else _content_text(v)) for v in value)


def completion_text(response: dict[str, Any]) -> str:
    """Concatenated assistant text of a chat completion (all choices)."""
    out: list[str] = []
    for choice in response.get("choices") or []:
        message = (choice or {}).get("message") or {}
        out.append(_content_text(message.get("content")))
        if message.get("tool_calls"):
            out.append(_content_text(message["tool_calls"]))
    return "".join(out)


def usage_or_estimate(
    usage: dict[str, Any] | None, *, prompt_tokens: int, completion: str
) -> tuple[int, int, int, bool]:
    """(prompt, completion, total, estimated): the provider's usage when it reports any token, else
    the estimate. A provider that reports prompt tokens but no completion tokens for a non-empty
    answer gets its completion side estimated."""
    usage = usage or {}

    def _int(key: str) -> int | None:
        try:
            value = usage.get(key)
            return None if value is None else max(0, int(value))
        except (TypeError, ValueError):
            return None

    p = _int("prompt_tokens")
    c = _int("completion_tokens")
    estimated = False
    if p is None or (p == 0 and c in (None, 0)):
        p = prompt_tokens
        estimated = True
    if c is None or (c == 0 and completion):
        c = estimate_text_tokens(completion)
        estimated = True
    return p, c, p + c, estimated
