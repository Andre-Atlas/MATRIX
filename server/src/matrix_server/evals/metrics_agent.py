"""Agent, conversation and decision-graph metrics of the G9 contract, T56 (N2, cycle 10).

- `tool_call_accuracy`: the tool calls made against the expected ones.
- `agent_goal_accuracy`, `knowledge_retention`, `role_adherence`, `conversation_completeness`: judged over the
  conversation (`EvalCase.conversation`, see `domain.conversation` for where it comes from).
- `dag`: a deterministic decision graph whose result says the path it took.

As in `metrics_rag`, nothing here invents a number. What the case does not have gives "not applicable"
(`value=None`), and a step that could not be decided (the judge found nothing to check, a regex ran out of
time, a `code` node without a sandbox) gives `not_evaluated` with the reason (ADR-018). `reason` is always text
of the server; what the judge or a model wrote goes to `details`, through `sanitize_judge_text`.

Judged rows use the `statements` shape of the other judged metrics (`statement`, `supported`, `reason`), plus
`turn`, the number of the turn they are about.
"""

from __future__ import annotations

import ast
import json
import math
from collections.abc import Callable
from typing import Any, ClassVar

from matrix_server.domain.conversation import Turn, render_transcript
from matrix_server.evals.budget import check_budget
from matrix_server.evals.code_sandbox import CodeCheckError, CodeSandboxUnavailable
from matrix_server.evals.judge import ConversationJudge, Judge, sanitize_judge_text
from matrix_server.evals.metrics import (
    EvalCase,
    EvalDeps,
    Metric,
    MetricResult,
    _need_judge,
    build_metric,
    case_question,
    register_metric,
)
from matrix_server.evals.metrics_rag import f_beta

__all__ = [
    "AgentGoalAccuracy",
    "ConversationCompleteness",
    "DecisionGraph",
    "KnowledgeRetention",
    "RoleAdherence",
    "ToolCallAccuracy",
    "arguments_match",
]

# Judge calls are the cost (the local 7b judge does ~0.4 per second): above these caps only the first ones are
# asked and `details.truncated` says so, with the total.
MAX_POINTS = 20
MAX_JUDGED_TURNS = 30
# Calls compared on each side, and how many argument pairs the judge may be asked about (`semantic`).
MAX_COMPARED_CALLS = 50
MAX_SEMANTIC_PAIRS = 60

# --------------------------------------------------------------------------- tool calls


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _same(a: Any, b: Any) -> bool:
    """JSON equality: 1 and 1.0 are equal, 1 and true are not (Python says they are)."""
    if _is_num(a) and _is_num(b):
        return a == b
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_same(v, b[k]) for k, v in a.items())
    if isinstance(a, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b, strict=True))
    return a == b


def _within(expected: Any, actual: Any) -> bool:
    """Every key of `expected` is in `actual` with the same value, at any depth of objects."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        return all(k in actual and _within(v, actual[k]) for k, v in expected.items())
    return _same(expected, actual)


def arguments_match(expected: Any, actual: Any, how: str) -> bool:
    """`exact`: the same JSON value; `subset`: the expected arguments are in the call, extra ones are fine."""
    return _within(expected, actual) if how == "subset" else _same(expected, actual)


def _call_text(call: dict[str, Any]) -> str:
    return f"{call['name']}({json.dumps(call['arguments'], ensure_ascii=False, sort_keys=True, default=str)})"


def _in_order(n: int, m: int, match: Callable[[int, int], bool]) -> list[tuple[int, int]]:
    """The longest run of matches that keeps both orders (LCS), earliest pairs first."""
    best = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            best[i][j] = best[i + 1][j + 1] + 1 if match(i, j) else max(best[i + 1][j], best[i][j + 1])
    pairs, i, j = [], 0, 0
    while i < n and j < m:
        if match(i, j) and best[i][j] == best[i + 1][j + 1] + 1:
            pairs.append((i, j))
            i, j = i + 1, j + 1
        elif best[i + 1][j] >= best[i][j + 1]:
            i += 1
        else:
            j += 1
    return pairs


def _any_order(n: int, m: int, match: Callable[[int, int], bool]) -> list[tuple[int, int]]:
    """A largest one-to-one pairing (augmenting paths): with `subset`, taking the first match of each call
    could leave another one without a partner."""
    owner: dict[int, int] = {}

    def assign(i: int, seen: set[int]) -> bool:
        for j in range(m):
            if j not in seen and match(i, j):
                seen.add(j)
                if j not in owner or assign(owner[j], seen):
                    owner[j] = i
                    return True
        return False

    for i in range(n):
        assign(i, set())
    return sorted((i, j) for j, i in owner.items())


class _TooManyPairs(Exception):
    pass


@register_metric
class ToolCallAccuracy(Metric):
    """F1 between the tool calls made and the expected ones (`details` has precision and recall).

    `mode: strict` (default) keeps the order: only calls matched in sequence count; `flexible` ignores it.
    `arg_match: exact` (default) wants the same JSON arguments; `subset` accepts extra ones; `semantic` asks the
    judge whether arguments that are not equal mean the same. An expected list that is empty states that no
    tool should be called: 1 when none was, else 0."""

    type = "tool_call_accuracy"
    default_threshold = 0.8
    ALLOWED_PARAMS = frozenset({"mode", "arg_match"})

    def validate(self) -> None:
        super().validate()
        if self.params.get("mode", "strict") not in ("strict", "flexible"):
            raise ValueError("tool_call_accuracy: param 'mode' must be 'strict' or 'flexible'")
        if self.params.get("arg_match", "exact") not in ("exact", "subset", "semantic"):
            raise ValueError("tool_call_accuracy: param 'arg_match' must be 'exact', 'subset' or 'semantic'")

    @property
    def uses_judge(self) -> bool:
        return self.params.get("arg_match") == "semantic"

    def evaluate(self, case: EvalCase, deps: EvalDeps | None = None) -> MetricResult:
        mode, how = self.params.get("mode", "strict"), self.params.get("arg_match", "exact")
        judge = _need_judge(deps) if how == "semantic" else None
        if how == "semantic" and judge is None:
            return self._na("judge not configured")
        if case.expected_tool_calls is None:
            return self._na("no expected tool calls to compare with")
        if case.actual_tool_calls is None:
            return self._na("no tool calls recorded for this answer")
        expected, actual = case.expected_tool_calls, case.actual_tool_calls
        details: dict[str, Any] = {"mode": mode, "arg_match": how}
        if max(len(expected), len(actual)) > MAX_COMPARED_CALLS:
            return self._na(f"not evaluated: more than {MAX_COMPARED_CALLS} tool calls to compare",
                            {**details, "not_evaluated": True})
        judged: dict[tuple[int, int], tuple[bool, str]] = {}

        def match(i: int, j: int) -> bool:
            want, got = expected[i], actual[j]
            if want["name"] != got["name"]:
                return False
            if arguments_match(want["arguments"], got["arguments"], how):
                return True
            if judge is None:
                return False
            if (i, j) not in judged:
                if len(judged) >= MAX_SEMANTIC_PAIRS:
                    raise _TooManyPairs
                judged[i, j] = _same_meaning(judge, want, got)
            return judged[i, j][0]

        try:
            pairs = (_in_order if mode == "strict" else _any_order)(len(expected), len(actual), match)
        except _TooManyPairs:
            return self._na(f"not evaluated: more than {MAX_SEMANTIC_PAIRS} argument pairs for the judge",
                            {**details, "not_evaluated": True})
        details["calls"] = _call_rows(expected, actual, pairs, judged)
        # With nothing on one side its ratio is vacuous (nothing asked was missed, nothing made was wrong).
        precision = len(pairs) / len(actual) if actual else 1.0
        recall = len(pairs) / len(expected) if expected else 1.0
        details.update(precision=precision, recall=recall)
        if not expected and not actual:
            return self._score(1.0, "no tool call expected and none made", details)
        value = f_beta(precision, recall) if expected and actual else 0.0
        order = "in order" if mode == "strict" else "in any order"
        return self._score(value, f"{len(pairs)} of {len(expected)} expected calls matched {order}, {len(actual)} made"
                                  f" (precision {precision:.3f}, recall {recall:.3f})", details)


def _same_meaning(judge: Judge, want: dict[str, Any], got: dict[str, Any]) -> tuple[bool, str]:
    check_budget()
    ok, why = judge.verify(f"The assistant made a tool call equivalent to {_call_text(want)}",
                           [f"The assistant made the tool call {_call_text(got)}"])
    return bool(ok), sanitize_judge_text(why)


def _call_rows(expected: list[dict], actual: list[dict], pairs: list[tuple[int, int]],
               judged: dict[tuple[int, int], tuple[bool, str]]) -> list[dict[str, Any]]:
    """One row per expected call (`matched` or `missing`), then the `extra` ones made."""
    by_expected = dict(pairs)
    rows: list[dict[str, Any]] = []
    for i, want in enumerate(expected):
        j = by_expected.get(i)
        row: dict[str, Any] = {"status": "missing" if j is None else "matched", "expected": want,
                               "actual": None if j is None else actual[j]}
        if j is not None and (i, j) in judged:
            row["judge_text"] = judged[i, j][1]
        rows.append(row)
    used = set(by_expected.values())
    rows.extend({"status": "extra", "expected": None, "actual": got}
                for j, got in enumerate(actual) if j not in used)
    return rows


# --------------------------------------------------------------------------- conversations


def _numbered(case: EvalCase) -> list[Turn]:
    """The turns without the system ones, each with its number in the conversation."""
    return [{**t, "n": i} for i, t in enumerate(case.conversation or [], start=1) if t["role"] != "system"]


class _ConversationMetric(Metric):
    """Judged over the conversation. Subclasses get a judge that knows conversations and at least one turn of
    the user and one of the assistant."""

    default_threshold = 0.7

    def evaluate(self, case: EvalCase, deps: EvalDeps | None = None) -> MetricResult:
        judge = _need_judge(deps)
        if judge is None:
            return self._na("judge not configured")
        if not isinstance(judge, ConversationJudge):
            return self._na("the configured judge does not evaluate conversations")
        turns = _numbered(case)
        roles = {t["role"] for t in turns}
        if not turns:
            return self._na("no conversation recorded")
        if not {"user", "assistant"} <= roles:
            return self._na("the conversation needs a user turn and an assistant turn")
        result = self._judge(case, turns, judge)
        if render_transcript(turns)[1]:
            result.details["truncated"] = True  # the judge saw a cut conversation: visible, never silent
        return result

    def _judge(self, case: EvalCase, turns: list[Turn], judge: ConversationJudge) -> MetricResult:
        raise NotImplementedError

    @staticmethod
    def _ask(judge: ConversationJudge, check: str, subject: str, turns: list[Turn], shown: str | None = None,
             turn: int | None = None) -> dict[str, Any]:
        check_budget()
        ok, why = judge.judge_conversation(check, subject, turns)
        row = {"statement": sanitize_judge_text(shown or subject), "supported": bool(ok),
               "reason": sanitize_judge_text(why)}
        if turn is not None:
            row["turn"] = turn
        return row

    def _rate(self, rows: list[dict[str, Any]], what: str, total: int) -> MetricResult:
        met = sum(r["supported"] for r in rows)
        details: dict[str, Any] = {"statements": rows}
        if total > len(rows):
            details.update(statements_total=total, truncated=True)
        return self._score(met / len(rows), f"{met}/{len(rows)} {what}", details)


def _user_turn(number: int | None, turns: list[Turn]) -> int | None:
    """The turn number a judge gave, only when it is a user turn of this conversation."""
    return number if any(t["n"] == number and t["role"] == "user" for t in turns) else None


@register_metric
class AgentGoalAccuracy(_ConversationMetric):
    """1 when the final state of the conversation reaches the goal, else 0 (a judge's verdict).

    `with_reference: true` takes the goal from the expected output and is not applicable without one; `false`
    makes the judge infer it from the user's turns; left out, the reference is used when the case has one.
    `details.goal_source` says which (`reference` or `inferred`)."""

    type = "agent_goal_accuracy"
    default_threshold = 0.5
    ALLOWED_PARAMS = frozenset({"with_reference"})

    def validate(self) -> None:
        super().validate()
        self._bool_param("with_reference")

    def _judge(self, case: EvalCase, turns: list[Turn], judge: ConversationJudge) -> MetricResult:
        reference = (case.expected or "").strip()
        wanted = self.params.get("with_reference")
        if wanted and not reference:
            return self._na("no expected output (reference) to take the goal from")
        turn = None
        if reference and wanted is not False:
            goal, source = reference, "reference"
        else:
            source = "inferred"
            points = judge.conversation_points("goal", turns)
            if not points:
                return self._na("not evaluated: the judge found no goal in the conversation",
                                {"statements": [], "goal_source": source, "not_evaluated": True})
            turn, goal = _user_turn(points[0][0], turns), points[0][1]
        row = self._ask(judge, "goal_reached", goal, turns, turn=turn)
        verdict = "reached" if row["supported"] else "not reached"
        return self._score(float(row["supported"]), f"goal {verdict} ({source} goal)",
                           {"statements": [row], "goal_source": source})


@register_metric
class KnowledgeRetention(_ConversationMetric):
    """Share of the facts the user stated that later assistant turns keep (no contradiction, nothing asked
    again). Needs a conversation with at least two user turns."""

    type = "knowledge_retention"

    def _judge(self, case: EvalCase, turns: list[Turn], judge: ConversationJudge) -> MetricResult:
        user_turns = [t["n"] for t in turns if t["role"] == "user"]
        if len(user_turns) < 2:
            return self._na("needs a conversation with more than one user turn")
        facts = judge.conversation_points("facts", turns)
        # A fact whose turn the judge did not name is checked from the first user turn on.
        placed = [(_user_turn(n, turns), text) for n, text in facts]
        later = [(n, text, [t for t in turns if t["n"] > (n or user_turns[0])]) for n, text in placed]
        later = [(n, text, rest) for n, text, rest in later if any(t["role"] == "assistant" for t in rest)]
        if not later:
            return self._na("the user stated no fact before an assistant turn", {"statements": []})
        rows = [self._ask(judge, "fact_kept", text, rest, turn=n) for n, text, rest in later[:MAX_POINTS]]
        return self._rate(rows, "facts from the user kept in later turns", len(later))


@register_metric
class RoleAdherence(_ConversationMetric):
    """Share of the assistant turns that follow the role in `params.persona`, judged one by one with what came
    before each. Turns that only call tools are not judged."""

    type = "role_adherence"
    ALLOWED_PARAMS = frozenset({"persona"})
    MAX_PERSONA_CHARS: ClassVar[int] = 4_000

    def validate(self) -> None:
        super().validate()
        self._str_param("persona", required=True, max_len=self.MAX_PERSONA_CHARS)

    def _judge(self, case: EvalCase, turns: list[Turn], judge: ConversationJudge) -> MetricResult:
        spoken = [i for i, t in enumerate(turns) if t["role"] == "assistant" and t["content"].strip()]
        if not spoken:
            return self._na("no assistant turn with text")
        rows = [self._ask(judge, "role_kept", self.params["persona"], turns[: i + 1], shown=turns[i]["content"],
                          turn=turns[i]["n"]) for i in spoken[:MAX_JUDGED_TURNS]]
        return self._rate(rows, "assistant turns follow the role", len(spoken))


@register_metric
class ConversationCompleteness(_ConversationMetric):
    """Share of the user's requests that were met by the end of the conversation."""

    type = "conversation_completeness"

    def _judge(self, case: EvalCase, turns: list[Turn], judge: ConversationJudge) -> MetricResult:
        intents = judge.conversation_points("intents", turns)
        if not intents:
            return self._na("not evaluated: the judge found no request from the user",
                            {"statements": [], "not_evaluated": True})
        rows = [self._ask(judge, "intent_met", text, turns, turn=_user_turn(n, turns))
                for n, text in intents[:MAX_POINTS]]
        return self._rate(rows, "requests from the user met", len(intents))


# --------------------------------------------------------------------------- decision graph

MAX_NODES = 50
MAX_NODE_ID_CHARS = 64
MAX_CODE_CHARS = 20_000
MAX_STATEMENT_PARAM_CHARS = 2_000
_NODE_PARAMS: dict[str, tuple[str, ...]] = {
    "regex": ("pattern",),
    "contains": ("value", "case_sensitive"),
    "json_schema": ("schema",),
    "code": ("code",),
    "judge": ("statement",),
}
_ASSERTIONS = {"regex": "regex", "contains": "contains", "json_schema": "is_json"}
_SOURCES = ("output", "input", "expected", "conversation", "tool_calls")


class _Undecided(Exception):
    """A node that gives no verdict; the message is the server's."""

    def __init__(self, message: str, *, not_evaluated: bool = True) -> None:
        self.not_evaluated = not_evaluated
        super().__init__(message)


@register_metric
class DecisionGraph(Metric):
    """A deterministic decision graph: from the first node, each verdict follows `on_true` or `on_false` to
    another node (its id) or to a leaf (the score, a number in 0..1). `details.path` is the way taken.

    `params.nodes`: `[{"id", "type", "source"?, "on_true", "on_false", ...}]`, by type:
    `regex` (`pattern`), `contains` (`value`, `case_sensitive`?), `json_schema` (`schema`), `code` (`code`, which
    defines `check(case) -> bool`) and `judge` (`statement`, true when it follows from the text). `source` is the
    text read: `output` (default), `input`, `expected`, `conversation` or `tool_calls`; a `code` node gets the
    whole case. The graph has no cycle and no unreachable node, checked when the metric is created.

    Same case, same path, same score: a node that cannot decide makes the metric `not_evaluated` instead of
    picking an edge. A `judge` node is as deterministic as the judge (temperature 0; the heuristic is exact)."""

    type = "dag"
    default_threshold = 0.5
    ALLOWED_PARAMS = frozenset({"nodes"})

    def validate(self) -> None:
        super().validate()
        nodes = self.params.get("nodes")
        if not isinstance(nodes, list) or not 1 <= len(nodes) <= MAX_NODES:
            raise ValueError(f"dag: param 'nodes' must be a list of 1 to {MAX_NODES} nodes")
        self._nodes: dict[str, dict[str, Any]] = {}
        self._assertions: dict[str, Metric] = {}
        for i, node in enumerate(nodes):
            self._add(i, node)
        self._root = next(iter(self._nodes))
        self._check_edges()

    def _add(self, index: int, node: Any) -> None:
        if not isinstance(node, dict):
            raise ValueError(f"dag: nodes[{index}] must be an object")  # noqa: TRY004
        nid, kind = node.get("id"), node.get("type")
        if not isinstance(nid, str) or not nid.strip() or len(nid) > MAX_NODE_ID_CHARS:
            raise ValueError(f"dag: nodes[{index}].id must be a string of 1 to {MAX_NODE_ID_CHARS} characters")
        if nid in self._nodes:
            raise ValueError(f"dag: duplicate node id {nid!r}")
        if not isinstance(kind, str) or kind not in _NODE_PARAMS:
            raise ValueError(f"dag: node {nid!r}: type must be one of {', '.join(_NODE_PARAMS)}")
        own = _NODE_PARAMS[kind]
        extra = set(node) - {"id", "type", "on_true", "on_false", *own, *(() if kind == "code" else ("source",))}
        if extra:
            raise ValueError(f"dag: node {nid!r}: unknown keys {sorted(map(str, extra))}")
        if node.get("source", "output") not in _SOURCES:
            raise ValueError(f"dag: node {nid!r}: source must be one of {', '.join(_SOURCES)}")
        if kind in _ASSERTIONS:
            if own[0] not in node:
                raise ValueError(f"dag: node {nid!r}: {own[0]!r} is required")
            try:
                self._assertions[nid] = build_metric(
                    {"type": _ASSERTIONS[kind], "params": {k: node[k] for k in own if k in node}})
            except ValueError as exc:
                raise ValueError(f"dag: node {nid!r}: {exc}") from None
        elif kind == "judge":
            statement = node.get("statement")
            if not isinstance(statement, str) or not statement.strip() or len(statement) > MAX_STATEMENT_PARAM_CHARS:
                raise ValueError(f"dag: node {nid!r}: statement must be a string of 1 to "
                                 f"{MAX_STATEMENT_PARAM_CHARS} characters")
        else:
            _check_code(nid, node.get("code"))
        self._nodes[nid] = node

    def _check_edges(self) -> None:
        for nid, node in self._nodes.items():
            for edge in ("on_true", "on_false"):
                target = node.get(edge)
                if isinstance(target, str):
                    if target not in self._nodes:
                        raise ValueError(f"dag: node {nid!r}: {edge} points to unknown node {target!r}")
                elif isinstance(target, bool) or not isinstance(target, (int, float)) or not math.isfinite(target) \
                        or not 0 <= target <= 1:
                    raise ValueError(f"dag: node {nid!r}: {edge} must be a node id or a score between 0 and 1")
        done: set[str] = set()
        open_: set[str] = set()

        def visit(nid: str) -> None:  # depth is bounded by MAX_NODES
            if nid in open_:
                raise ValueError(f"dag: the graph has a cycle through node {nid!r}")
            if nid in done:
                return
            open_.add(nid)
            for edge in ("on_true", "on_false"):
                if isinstance(self._nodes[nid][edge], str):
                    visit(self._nodes[nid][edge])
            open_.discard(nid)
            done.add(nid)

        visit(self._root)
        if unreachable := [nid for nid in self._nodes if nid not in done]:
            raise ValueError(f"dag: nodes not reachable from {self._root!r}: {', '.join(unreachable)}")

    @property
    def uses_judge(self) -> bool:
        return any(n["type"] == "judge" for n in self._nodes.values())

    def evaluate(self, case: EvalCase, deps: EvalDeps | None = None) -> MetricResult:
        path: list[dict[str, Any]] = []
        target: Any = self._root
        while isinstance(target, str):
            check_budget()
            node = self._nodes[target]
            step: dict[str, Any] = {"node": target, "type": node["type"], "result": None}
            path.append(step)
            try:
                step["result"] = self._decide(node, case, deps, step)
            except _Undecided as exc:
                details: dict[str, Any] = {"path": path}
                if exc.not_evaluated:
                    details["not_evaluated"] = True
                prefix = "not evaluated: " if exc.not_evaluated else ""
                return self._na(f"{prefix}node {target!r} ({node['type']}): {exc}", details)
            target = node["on_true" if step["result"] else "on_false"]
        score = float(target)
        way = " → ".join(f"{s['node']}={'true' if s['result'] else 'false'}" for s in path)
        return self._score(score, f"{way} → {score:g}", {"path": path})

    def _decide(self, node: dict[str, Any], case: EvalCase, deps: EvalDeps | None, step: dict[str, Any]) -> bool:
        kind = node["type"]
        if kind == "code":
            return _run_code(node["code"], case, deps)
        text = _source_text(node.get("source", "output"), case)
        if kind == "judge":
            judge = _need_judge(deps)
            if judge is None:
                raise _Undecided("judge not configured", not_evaluated=False)
            ok, why = judge.verify(node["statement"], [text])
            step["judge_text"] = sanitize_judge_text(why)
            return bool(ok)
        result = self._assertions[node["id"]].evaluate(EvalCase(input={}, output=text), deps)
        if result.details.get("timeout"):  # a verdict that depends on the clock is not deterministic
            raise _Undecided("the pattern ran out of time")
        return bool(result.passed)


def _check_code(nid: str, code: Any) -> None:
    """Only parsed here (never compiled or run), so a typo is refused when the metric is created."""
    if not isinstance(code, str) or not code.strip() or len(code) > MAX_CODE_CHARS:
        raise ValueError(f"dag: node {nid!r}: code must be a string of 1 to {MAX_CODE_CHARS} characters")
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise ValueError(f"dag: node {nid!r}: invalid Python on line {exc.lineno}") from None
    except (ValueError, RecursionError, MemoryError):
        raise ValueError(f"dag: node {nid!r}: the code cannot be parsed") from None
    if not any(isinstance(st, ast.FunctionDef) and st.name == "check" for st in tree.body):
        raise ValueError(f"dag: node {nid!r}: the code must define check(case)")


def _source_text(source: str, case: EvalCase) -> str:
    if source == "output":
        return case.output or ""
    if source == "input":
        return case_question(case) or json.dumps(case.input, ensure_ascii=False, sort_keys=True, default=str)
    if source == "expected":
        value, what = case.expected, "expected output"
    elif source == "tool_calls":
        calls = case.actual_tool_calls
        value = None if calls is None else json.dumps(calls, ensure_ascii=False, sort_keys=True, default=str)
        what = "tool calls"
    else:
        value, what = render_transcript(case.conversation, limit=None)[0] if case.conversation else None, "conversation"
    if value is None:
        raise _Undecided(f"the case has no {what}", not_evaluated=False)
    return value


def _run_code(code: str, case: EvalCase, deps: EvalDeps | None) -> bool:
    run = deps.run_code if deps is not None else None
    needs = "code runs only in the Docker sandbox"
    if run is None:
        raise _Undecided(f"{needs}, and none is configured here")
    try:
        return run(code, {
            "input": case.input,
            "output": case.output,
            "expected": case.expected,
            "contexts": case.contexts,
            "latency_ms": case.latency_ms,
            "cost_usd": case.cost_usd,
            "conversation": case.conversation,
            "expected_tool_calls": case.expected_tool_calls,
            "actual_tool_calls": case.actual_tool_calls,
        })
    except CodeSandboxUnavailable as exc:
        raise _Undecided(f"{needs}: {exc}") from exc
    except CodeCheckError as exc:
        raise _Undecided(str(exc)) from exc
