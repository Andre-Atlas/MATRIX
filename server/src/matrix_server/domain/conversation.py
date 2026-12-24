"""Conversations and tool calls as evaluations read them (N2, cycle 10).

One shape everywhere (dataset items, `EvalCase`, metric details), plain JSON:

    turn       {"role": "user"|"assistant"|"system"|"tool", "content": str, "tool_calls"?: [tool call]}
    tool call  {"name": str, "arguments": <JSON value, normally an object>}

Two ways in. `ConversationTurn`/`ToolCallSpec` validate what an API caller sends (strict: a 422 says what is
wrong). `clean_conversation`/`clean_tool_calls` read what is already stored or came from a model (lenient:
a malformed entry is dropped, never an exception).

Spans: the messages read are the ones ingestion lifts into `Span.input_messages`/`output_messages`
(`llm.input_messages.N.message.*` with `message.tool_calls.N.tool_call.function.{name,arguments}` of
OpenInference, and the `gen_ai.*` equivalents, see `ingest.openinference`). A trace without messages has no
conversation (`None`): the metrics then say "not evaluated", nothing is guessed from the plain input/output.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)

from matrix_server.domain.spans import Message, Span, SpanKind
from matrix_server.storage.text import storable_text

__all__ = [
    "MAX_TOOL_CALLS",
    "MAX_TURNS",
    "ConversationTurn",
    "ToolCallSpec",
    "Turn",
    "answered_conversation",
    "clean_conversation",
    "clean_tool_calls",
    "conversation_before",
    "conversation_of_span",
    "item_fields_from_span",
    "parse_arguments",
    "render_transcript",
    "tool_calls_of_span",
    "validate_conversation",
    "validate_tool_calls",
]

Turn = dict[str, Any]

MAX_TURNS = 200
MAX_TURN_CHARS = 50_000
MAX_TOOL_CALLS = 100
MAX_TOOL_NAME_CHARS = 200
MAX_ARGUMENTS_CHARS = 20_000
MAX_ARGUMENTS_DEPTH = 32  # a deeper value cannot be written back as an API response
MAX_RAW_CHARS = 3_000  # of `{"raw": ...}`: under MAX_ARGUMENTS_CHARS even when every character is escaped
# What a judge is shown: a long turn is cut, and a long conversation loses its middle turns (both visible).
TRANSCRIPT_TURN_CHARS = 4_000
TRANSCRIPT_CHARS = 24_000

_ROLES = {
    "user": "user", "human": "user",
    "assistant": "assistant", "ai": "assistant", "model": "assistant",
    "system": "system", "developer": "system",
    "tool": "tool", "function": "tool",
}


def _checked(value: Any, depth: int = MAX_ARGUMENTS_DEPTH) -> Any:
    """`value` when every database and response can hold it: finite numbers, plain JSON types, bounded depth.
    Text loses NUL and lone surrogates. `ValueError` says what does not fit."""
    if isinstance(value, str):
        return storable_text(value)
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("a number is not finite")
        return value
    if not isinstance(value, (dict, list)):
        raise ValueError("not a JSON value")  # noqa: TRY004
    if depth <= 0:
        raise ValueError(f"nested more than {MAX_ARGUMENTS_DEPTH} levels")
    if isinstance(value, dict):
        return {storable_text(str(k)): _checked(v, depth - 1) for k, v in value.items()}
    return [_checked(v, depth - 1) for v in value]


def _size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False))


def _refuse_constant(name: str) -> Any:
    raise ValueError(f"{name} is not JSON")


def _parsed(raw: Any) -> Any:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return {}
    return json.loads(raw, parse_constant=_refuse_constant) if isinstance(raw, str) else raw


def parse_arguments(raw: Any) -> Any:
    """Tool arguments as a storable JSON value: a JSON string is parsed, an empty one is `{}`. What is not JSON
    (NaN and infinite numbers included), nests too deep or is too large stays as text, cut to
    `MAX_ARGUMENTS_CHARS` (it never equals an expected object)."""
    try:
        value = _checked(_parsed(raw))
        if _size(value) <= MAX_ARGUMENTS_CHARS:
            return value
    except (ValueError, RecursionError):
        pass
    try:
        text = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False, default=str)
    except (TypeError, ValueError, RecursionError):
        text = "(arguments that are not JSON)"
    return storable_text(text[:MAX_ARGUMENTS_CHARS])


# --------------------------------------------------------------------------- strict (API input)


class ToolCallSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=MAX_TOOL_NAME_CHARS)
    arguments: dict[str, Any] = Field(default_factory=dict)

    @field_validator("arguments", mode="before")
    @classmethod
    def _parse(cls, value: Any) -> Any:
        # A JSON string (the OpenAI form) is accepted; the value must be an object.
        try:
            parsed = _parsed(value)
        except (ValueError, RecursionError):
            raise ValueError("arguments must be a JSON object") from None
        return _checked(parsed) if isinstance(parsed, dict) else parsed

    @field_validator("arguments")
    @classmethod
    def _bounded(cls, value: dict[str, Any]) -> dict[str, Any]:
        if _size(value) > MAX_ARGUMENTS_CHARS:
            raise ValueError(f"arguments longer than {MAX_ARGUMENTS_CHARS} characters")
        return value


class ConversationTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant", "system", "tool"]
    content: str = Field(default="", max_length=MAX_TURN_CHARS)
    tool_calls: list[ToolCallSpec] | None = Field(default=None, max_length=MAX_TOOL_CALLS)

    @model_validator(mode="after")
    def _calls_only_from_the_assistant(self) -> ConversationTurn:
        if self.tool_calls and self.role != "assistant":
            raise ValueError("only an assistant turn has tool_calls")
        return self


_TURNS = TypeAdapter(list[ConversationTurn])
_CALLS = TypeAdapter(list[ToolCallSpec])


def _strict(adapter: TypeAdapter, value: Any, what: str, limit: int) -> list[dict[str, Any]] | None:
    if value is None:
        return None
    if isinstance(value, list) and len(value) > limit:
        raise ValueError(f"{what}: at most {limit} entries")
    try:
        parsed = adapter.validate_python(value)
    except ValidationError as exc:
        first = exc.errors(include_input=False, include_context=False, include_url=False)[0]
        where = ".".join(str(p) for p in first["loc"])
        raise ValueError(f"{what}{'.' + where if where else ''}: {first['msg']}") from None
    return [entry.model_dump(exclude_none=True) for entry in parsed]


def validate_conversation(value: Any) -> list[Turn] | None:
    """The turns as stored, or `ValueError` naming the first problem (never echoing the content)."""
    return _strict(_TURNS, value, "conversation", MAX_TURNS) or None


def validate_tool_calls(value: Any) -> list[dict[str, Any]] | None:
    """The calls as stored. `[]` is kept: it states that no tool should be called; `None` states nothing."""
    return _strict(_CALLS, value, "expected_tool_calls", MAX_TOOL_CALLS)


# --------------------------------------------------------------------------- lenient (stored / model data)


def _call(name: str, arguments: Any) -> dict[str, Any]:
    return {"name": storable_text(name.strip()[:MAX_TOOL_NAME_CHARS]), "arguments": parse_arguments(arguments)}


def clean_tool_calls(raw: Any) -> list[dict[str, Any]] | None:
    """Tool calls from stored or model data (also the OpenAI `{"function": {...}}` form); None when `raw` is
    not a list."""
    if not isinstance(raw, list):
        return None
    out: list[dict[str, Any]] = []
    for entry in raw[:MAX_TOOL_CALLS]:
        if not isinstance(entry, dict):
            continue
        fn = entry.get("function") if isinstance(entry.get("function"), dict) else entry
        name = fn.get("name")
        if isinstance(name, str) and name.strip():
            out.append(_call(name, fn.get("arguments")))
    return out


def _turn(role: Any, content: Any, calls: list[dict[str, Any]] | None) -> Turn | None:
    known = _ROLES.get(str(role or "").strip().lower())
    if known is None:
        return None
    text = storable_text(content[:MAX_TURN_CHARS]) if isinstance(content, str) else ""
    calls = calls if known == "assistant" else None
    if not text.strip() and not calls:
        return None
    turn: Turn = {"role": known, "content": text}
    if calls:
        turn["tool_calls"] = calls
    return turn


def clean_conversation(raw: Any) -> list[Turn] | None:
    """Turns from stored data; unknown roles and empty turns are left out. None when nothing is left. Of a
    conversation over the cap the last turns are kept (the ones closest to the answer)."""
    if not isinstance(raw, list):
        return None
    turns = [t for entry in raw if isinstance(entry, dict)
             and (t := _turn(entry.get("role"), entry.get("content"), clean_tool_calls(entry.get("tool_calls"))))]
    return turns[-MAX_TURNS:] or None


def answered_conversation(recorded: Any, question: str, output: str,
                          tool_calls: list[dict[str, Any]] | None = None) -> list[Turn]:
    """The conversation an answer is judged on: the item's recorded one (or `question` as the only user turn,
    also added when the recorded one ends with the assistant), then the answer."""
    turns = clean_conversation(recorded) or []
    if not turns or turns[-1]["role"] == "assistant":
        turns = [*turns, {"role": "user", "content": question}]
    answer: Turn = {"role": "assistant", "content": output}
    if tool_calls:
        answer["tool_calls"] = tool_calls
    return [*turns, answer]


# --------------------------------------------------------------------------- spans


def _calls_of(messages: Iterable[Message]) -> list[dict[str, Any]]:
    return [_call(tc.name, tc.arguments) for m in messages for tc in m.tool_calls if tc.name.strip()]


def _turns_of(messages: Iterable[Message]) -> list[Turn]:
    return [t for m in messages if (t := _turn(m.role, m.content, _calls_of([m])))]


def _order(span: Span) -> tuple[Any, str]:
    return span.start_time, span.span_id


def _subtree(span: Span, spans: list[Span]) -> tuple[list[Span], dict[str, Span]]:
    """`span` and everything under it in time order, and each span's parent inside the subtree."""
    children: dict[str, list[Span]] = {}
    for s in spans:
        if s.parent_span_id:
            children.setdefault(s.parent_span_id, []).append(s)
    out, parent, stack = [], {}, [span]
    seen = {span.span_id}
    while stack:
        cur = stack.pop()
        out.append(cur)
        for child in children.get(cur.span_id, []):
            if child.span_id not in seen:
                seen.add(child.span_id)
                parent[child.span_id] = cur
                stack.append(child)
    return sorted(out, key=_order), parent


def _message_span(span: Span, spans: list[Span]) -> Span | None:
    """The span whose messages are the conversation of `span`: itself when it has messages, else the LLM call
    under it with the most turns (in an agent loop the last call carries the whole history; side calls such as
    a title or a guardrail are shorter), the latest one on a tie."""
    if span.input_messages or span.output_messages:
        return span
    calls = [s for s in _subtree(span, spans)[0] if s.kind == SpanKind.LLM and s.input_messages]
    return max(calls, key=lambda s: (len(_turns_of(s.input_messages)), *_order(s)), default=None)


def conversation_of_span(span: Span, spans: list[Span]) -> list[Turn] | None:
    """The whole conversation of a span, its answer included; None when no message was recorded."""
    source = _message_span(span, spans)
    if source is None:
        return None
    return _turns_of([*source.input_messages, *source.output_messages])[-MAX_TURNS:] or None


def tool_calls_of_span(span: Span, spans: list[Span]) -> list[dict[str, Any]] | None:
    """The tool calls made under a span, in order: the calls in the output messages of its LLM spans (an LLM
    span inside another one is the same call seen by two instrumentations and is skipped), else its TOOL
    spans. `[]` when messages were recorded and no tool was called; None when nothing says either way."""
    subtree, parent = _subtree(span, spans)

    def inside_llm(s: Span) -> bool:
        up = parent.get(s.span_id)
        while up is not None:
            if up.kind == SpanKind.LLM and up.output_messages:
                return True
            up = parent.get(up.span_id)
        return False

    sources = [s for s in subtree if s.output_messages and (s is span or s.kind == SpanKind.LLM)]
    if span.kind != SpanKind.LLM and len(sources) > 1:
        sources = [s for s in sources if s is not span]  # the agent span repeats the final answer of its LLM calls
    calls = [c for s in sources if not inside_llm(s) for c in _calls_of(s.output_messages)]
    if not calls:
        calls = [_call((s.tool.name if s.tool else "") or s.name, s.input)
                 for s in subtree if s.kind == SpanKind.TOOL and ((s.tool and s.tool.name) or s.name).strip()]
    if calls:
        return calls[:MAX_TOOL_CALLS]
    return [] if sources else None


def conversation_before(span: Span, spans: list[Span]) -> list[Turn] | None:
    """What had been said when the span started: an LLM span's own input messages; for an agent or a whole
    trace, the messages up to the user's last turn (its tool calls and their results are part of the answer)."""
    source = _message_span(span, spans)
    if source is None:
        return None
    turns = _turns_of(source.input_messages)
    if source is not span or span.kind != SpanKind.LLM:
        last_user = max((i for i, t in enumerate(turns) if t["role"] == "user"), default=None)
        if last_user is not None:
            turns = turns[: last_user + 1]
    return turns[-MAX_TURNS:] or None


def _with_object_arguments(turn: Turn) -> Turn:
    """A turn the item API accepts: arguments that are not an object are kept as `{"raw": text}`."""
    calls = [c if isinstance(c["arguments"], dict) else
             {**c, "arguments": {"raw": json.dumps(c["arguments"], ensure_ascii=False)[:MAX_RAW_CHARS]}}
             for c in (turn.get("tool_calls") or [])[:MAX_TOOL_CALLS]]
    return {**turn, "tool_calls": calls} if calls else turn


def item_fields_from_span(span: Span, spans: list[Span]) -> dict[str, Any]:
    """The optional dataset item fields a span gives, in the form the item API accepts (so an export can be
    imported): `conversation`, only when there is more than the user turn the item's `input` already holds, and
    `expected_tool_calls`, only when a tool was called and every call has an object as arguments (a partial list
    would state an expectation that nobody made)."""
    out: dict[str, Any] = {}
    turns = conversation_before(span, spans)
    if turns and sum(t["role"] != "system" for t in turns) > 1:
        out["conversation"] = [_with_object_arguments(t) for t in turns]
    calls = tool_calls_of_span(span, spans)
    if calls and all(isinstance(c["arguments"], dict) for c in calls):
        out["expected_tool_calls"] = calls
    return out


# --------------------------------------------------------------------------- text


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _turn_lines(number: int, turn: Turn) -> list[str]:
    lines = [f"[{number}] {turn['role']}: {turn['content'].strip()}"] if turn["content"].strip() else []
    for call in turn.get("tool_calls") or []:
        args = json.dumps(call["arguments"], ensure_ascii=False, sort_keys=True, default=str)
        lines.append(f"[{number}] {turn['role']} calls the tool {call['name']}({args})")
    return lines


def render_transcript(turns: list[Turn], limit: int | None = TRANSCRIPT_CHARS) -> tuple[str, bool]:
    """The conversation as numbered text, and whether something was cut. A turn's number is its `n` when it has
    one (a slice of a longer conversation), else its position. With `limit` (for a judge) long turns are cut to
    `TRANSCRIPT_TURN_CHARS`, and over it the first turn and the last ones stay and the middle is replaced by a
    line that says how many turns are missing. None cuts nothing."""
    lines = [_turn_lines(int(t.get("n") or i), t) for i, t in enumerate(turns, start=1)]
    if limit is None:
        return "\n".join(ln for turn in lines for ln in turn), False
    cut = any(len(ln) > TRANSCRIPT_TURN_CHARS for turn in lines for ln in turn)
    texts = ["\n".join(_cut(ln, TRANSCRIPT_TURN_CHARS) for ln in turn) for turn in lines]
    if sum(len(t) + 1 for t in texts) <= limit:
        return "\n".join(texts), cut
    head, tail, size = texts[0], [], len(texts[0])
    for text in reversed(texts[1:]):
        if size + len(text) + 1 > limit:
            break
        tail.insert(0, text)
        size += len(text) + 1
    omitted = len(texts) - 1 - len(tail)
    if not omitted:
        return "\n".join(texts), cut
    return "\n".join([head, f"[... {omitted} turns omitted ...]", *tail]), True
