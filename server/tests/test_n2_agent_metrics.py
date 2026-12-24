"""Agent, conversation and decision-graph metrics of the G9 contract (N2, cycle 10): exact values with a scripted
fake judge, what is "not applicable" and what is "not evaluated", and the `dag` (same path twice, refused graphs,
the `code` node without a sandbox and in a real container)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from matrix_server.domain.conversation import (
    MAX_ARGUMENTS_CHARS,
    MAX_TOOL_CALLS,
    answered_conversation,
    clean_conversation,
    clean_tool_calls,
    conversation_before,
    conversation_of_span,
    item_fields_from_span,
    parse_arguments,
    render_transcript,
    tool_calls_of_span,
    validate_conversation,
    validate_tool_calls,
)
from matrix_server.domain.spans import Message, Span, SpanKind, ToolCall, ToolInfo
from matrix_server.evals import calibration as cal
from matrix_server.evals import code_sandbox, metrics_agent
from matrix_server.evals import runner as eval_runner
from matrix_server.evals.code_sandbox import CodeCheckError, CodeSandboxUnavailable, build_program, run_check
from matrix_server.evals.judge import (
    CONVERSATION_CHECKS,
    CONVERSATION_POINTS,
    HeuristicJudge,
    JudgeParseError,
    LLMJudge,
)
from matrix_server.evals.metrics import METRIC_TYPES, EvalCase, EvalDeps, build_metric, evaluate_case
from matrix_server.evals.providers import Completion
from matrix_server.sandboxes import runner as sandbox_runner

CONVERSATION_TYPES = ("agent_goal_accuracy", "knowledge_retention", "role_adherence", "conversation_completeness")


class FakeJudge:
    """Scripted judge: the points it finds, and the subjects it says no to."""

    model = "fake-judge"

    def __init__(self, points=None, no=(), same=()):
        self.points, self.no, self.same = points or {}, set(no), set(same)
        self.calls: list[tuple] = []

    def conversation_points(self, what, turns):
        self.calls.append(("points", what, [t["n"] for t in turns]))
        return list(self.points.get(what, []))

    def judge_conversation(self, check, subject, turns):
        self.calls.append((check, subject, [t["n"] for t in turns]))
        key = turns[-1]["content"] if check == "role_kept" else subject
        return key not in self.no, f"why {key}"

    def verify(self, statement, contexts):
        self.calls.append(("verify", statement, tuple(contexts)))
        return any(s in statement for s in self.same), "see https://evil.example/x"

    def extract_statements(self, question, answer):  # pragma: no cover - Judge protocol
        return []

    def generate_questions(self, answer, n):  # pragma: no cover
        return []

    def chunk_relevant(self, question, chunk, reference=None):  # pragma: no cover
        return False

    def rate(self, criteria, input, output, expected=None):  # pragma: no cover
        return 3.0, ""


def turn(role, content, *calls):
    out = {"role": role, "content": content}
    if calls:
        out["tool_calls"] = list(calls)
    return out


def call(name, **arguments):
    return {"name": name, "arguments": arguments}


CHAT = [turn("system", "Be kind."), turn("user", "I am Ana, order 42."), turn("assistant", "Hi Ana."),
        turn("user", "Cancel it."), turn("assistant", "Cancelled.")]


def case(**kw) -> EvalCase:
    return EvalCase(**{"input": {"question": "q"}, "output": "Cancelled.", "conversation": CHAT, **kw})


def run(mtype, c, judge=None, params=None, **deps):
    spec = {"type": mtype, "params": params or {}}
    return build_metric(spec).evaluate(c, EvalDeps(judge=judge, **deps))


def params_of(mtype):
    return {"persona": "Kind clerk"} if mtype == "role_adherence" else {}


def test_the_metrics_are_registered_and_know_when_they_use_the_judge():
    assert {*CONVERSATION_TYPES, "tool_call_accuracy", "dag"} <= set(METRIC_TYPES)
    assert set(CONVERSATION_TYPES) <= eval_runner.JUDGE_METRIC_TYPES
    leaf = {"on_true": 1, "on_false": 0}
    judged = [
        ({"type": "tool_call_accuracy"}, False),
        ({"type": "tool_call_accuracy", "params": {"arg_match": "semantic"}}, True),
        ({"type": "dag", "params": {"nodes": [{"id": "a", "type": "contains", "value": "x", **leaf}]}}, False),
        ({"type": "dag", "params": {"nodes": [{"id": "a", "type": "judge", "statement": "x", **leaf}]}}, True),
        ({"type": "faithfulness"}, True),
        ({"type": "equals"}, False),
    ]
    assert [eval_runner.is_judged(build_metric(spec)) for spec, _ in judged] == [want for _, want in judged]


# --------------------------------------------------------------------------- tool calls

A, B, C = call("search", q="x"), call("open", id=1), call("close")


def tools(expected, actual, judge=None, **params):
    return run("tool_call_accuracy", case(expected_tool_calls=expected, actual_tool_calls=actual), judge, params)


@pytest.mark.parametrize(("expected", "actual", "params", "precision", "recall", "value"), [
    ([A, B], [A, B], {}, 1, 1, 1),
    ([A, B], [B, A], {}, 0.5, 0.5, 0.5),  # strict: only one of them keeps the order
    ([A, B], [B, A], {"mode": "flexible"}, 1, 1, 1),
    ([A, B], [A, C, B], {}, 2 / 3, 1, 0.8),  # an extra call costs precision
    ([A, B, C], [A], {}, 1, 1 / 3, 0.5),  # missing ones cost recall
    ([A, A], [A], {"mode": "flexible"}, 1, 0.5, 2 / 3),  # one call made cannot pay for two
    ([A], [], {}, 1, 0, 0),
    ([], [A], {}, 0, 1, 0),
    ([], [], {}, 1, 1, 1),
])
def test_tool_call_accuracy_exact_values(expected, actual, params, precision, recall, value):
    r = tools(expected, actual, **params)
    assert r.value == pytest.approx(value)
    assert (r.details["precision"], r.details["recall"]) == (pytest.approx(precision), pytest.approx(recall))
    assert r.passed is (value >= 0.8)


def test_tool_call_accuracy_argument_matching():
    want = call("book", day="tue", opts={"seat": 1})
    more = call("book", day="tue", opts={"seat": 1, "bag": True}, note="hi")
    assert tools([want], [more]).value == 0.0
    assert tools([want], [more], arg_match="subset").value == 1.0
    assert tools([more], [want], arg_match="subset").value == 0.0
    # JSON numbers: 1 and 1.0 are the same value, 1 and true are not.
    assert tools([call("f", n=1)], [call("f", n=1.0)]).value == 1.0
    assert tools([call("f", n=1)], [call("f", n=True)]).value == 0.0
    # Pairing every call: the first expected call fits both, the second fits only the first made.
    loose, tight = call("f"), call("f", a=1)
    assert tools([loose, tight], [call("f", a=1), call("f", b=2)], mode="flexible", arg_match="subset").value == 1.0


def test_tool_call_accuracy_semantic_asks_only_about_different_arguments_of_the_same_tool():
    judge = FakeJudge(same=["São Paulo"])
    want = [call("weather", city="São Paulo"), call("weather", city="Recife"), A]
    made = [call("weather", city="Sampa"), call("weather", city="Olinda"), A]
    r = tools(want, made, judge, arg_match="semantic")
    assert r.value == pytest.approx(2 / 3)
    assert {c[0] for c in judge.calls} == {"verify"} and len(judge.calls) == len(set(judge.calls)) <= 4
    rows = r.details["calls"]
    assert [x["status"] for x in rows] == ["matched", "missing", "matched", "extra"]
    assert "link removido" in rows[0]["judge_text"] and "judge_text" not in rows[2]
    assert "evil" not in r.reason
    assert tools(want, made, None, arg_match="semantic").value is None


def test_tool_call_accuracy_needs_both_sides_and_is_bounded(monkeypatch):
    for expected, actual in ((None, [A]), ([A], None)):
        r = tools(expected, actual)
        assert r.value is None and r.passed is None and "not_evaluated" not in r.details
    many = [A] * (metrics_agent.MAX_COMPARED_CALLS + 1)
    r = tools(many, many)
    assert r.value is None and r.details["not_evaluated"] is True
    monkeypatch.setattr(metrics_agent, "MAX_SEMANTIC_PAIRS", 2)
    r = tools([call("f", a=i) for i in range(3)], [call("f", b=i) for i in range(3)], FakeJudge(), arg_match="semantic")
    assert r.value is None and r.details["not_evaluated"] is True


# --------------------------------------------------------------------------- conversations


@pytest.mark.parametrize("mtype", CONVERSATION_TYPES)
def test_conversation_metrics_without_what_they_need_never_score(mtype):
    judge = FakeJudge()
    only_user = [turn("user", "hi")]
    for c in (case(conversation=None), case(conversation=[]), case(conversation=only_user)):
        r = run(mtype, c, judge, params_of(mtype))
        assert r.value is None and r.passed is None
    assert judge.calls == []
    assert run(mtype, case(), None, params_of(mtype)).reason == "judge not configured"

    class OldJudge:
        verify = FakeJudge.verify

    assert "does not evaluate conversations" in run(mtype, case(), OldJudge(), params_of(mtype)).reason


def test_agent_goal_accuracy_reference_and_inferred():
    judge = FakeJudge(points={"goal": [(4, "Cancel order 42")]})
    r = run("agent_goal_accuracy", case(expected="Order 42 is cancelled."), judge)
    assert (r.value, r.passed, r.details["goal_source"]) == (1.0, True, "reference")
    assert judge.calls == [("goal_reached", "Order 42 is cancelled.", [2, 3, 4, 5])]  # no system turn
    r = run("agent_goal_accuracy", case(expected="Order 42 is cancelled."), judge, {"with_reference": False})
    assert r.details["goal_source"] == "inferred"
    assert r.details["statements"] == [
        {"statement": "Cancel order 42", "supported": True, "reason": "why Cancel order 42", "turn": 4}]
    r = run("agent_goal_accuracy", case(), FakeJudge(points=judge.points, no=["Cancel order 42"]))
    assert (r.value, r.passed) == (0.0, False)
    assert run("agent_goal_accuracy", case(), judge, {"with_reference": True}).value is None
    r = run("agent_goal_accuracy", case(), FakeJudge())
    assert r.value is None and r.details["not_evaluated"] is True


def test_knowledge_retention_checks_each_fact_against_later_turns_only():
    judge = FakeJudge(points={"facts": [(2, "Ana"), (2, "order 42"), (99, "lost turn"), (4, "wants it gone")]},
                      no=["order 42"])
    r = run("knowledge_retention", case(), judge)
    assert r.value == pytest.approx(3 / 4)
    assert judge.calls[1:] == [("fact_kept", "Ana", [3, 4, 5]), ("fact_kept", "order 42", [3, 4, 5]),
                               ("fact_kept", "lost turn", [3, 4, 5]), ("fact_kept", "wants it gone", [5])]
    assert [row.get("turn") for row in r.details["statements"]] == [2, 2, None, 4]  # an invented turn is dropped
    single = [turn("user", "I am Ana"), turn("assistant", "Hi")]
    assert run("knowledge_retention", case(conversation=single), judge).value is None
    r = run("knowledge_retention", case(), FakeJudge())  # no fact to keep: not applicable, not a failure
    assert r.value is None and "not_evaluated" not in r.details


def test_role_adherence_judges_each_assistant_turn_with_what_came_before():
    judge = FakeJudge(no=["Hi Ana."])
    r = run("role_adherence", case(), judge, params_of("role_adherence"))
    assert r.value == 0.5
    assert judge.calls == [("role_kept", "Kind clerk", [2, 3]), ("role_kept", "Kind clerk", [2, 3, 4, 5])]
    assert [(s["turn"], s["statement"], s["supported"]) for s in r.details["statements"]] == [
        (3, "Hi Ana.", False), (5, "Cancelled.", True)]
    only_tools = [turn("user", "go"), turn("assistant", "", A)]
    assert run("role_adherence", case(conversation=only_tools), judge, params_of("role_adherence")).value is None
    for bad in ({}, {"persona": " "}, {"persona": 3}, {"persona": "x" * 5000}):
        with pytest.raises(ValueError, match="persona"):
            build_metric({"type": "role_adherence", "params": bad})


def test_conversation_completeness_counts_met_requests_and_caps_them():
    judge = FakeJudge(points={"intents": [(4, "cancel"), (4, "refund")]}, no=["refund"])
    r = run("conversation_completeness", case(), judge)
    assert r.value == 0.5 and r.reason == "1/2 requests from the user met"
    r = run("conversation_completeness", case(), FakeJudge())
    assert r.value is None and r.details["not_evaluated"] is True
    many = FakeJudge(points={"intents": [(4, f"i{i}") for i in range(metrics_agent.MAX_POINTS + 3)]})
    r = run("conversation_completeness", case(), many)
    assert len(r.details["statements"]) == metrics_agent.MAX_POINTS
    assert r.details["statements_total"] == metrics_agent.MAX_POINTS + 3 and r.details["truncated"] is True


def test_a_conversation_too_long_for_the_judge_is_marked_truncated():
    long = [turn("user", "a" * 3000), turn("assistant", "b" * 3000)] * 6
    r = run("conversation_completeness", case(conversation=long), FakeJudge(points={"intents": [(1, "x")]}))
    assert r.value == 1.0 and r.details["truncated"] is True
    text, cut = render_transcript(long)
    assert cut and "turns omitted" in text and len(text) < 25_000 and text.startswith("[1] user: a")
    assert render_transcript(long, limit=None) == ("\n".join(f"[{i}] {t['role']}: {t['content']}"
                                                             for i, t in enumerate(long, 1)), False)


def test_offline_judge_runs_every_conversation_metric():
    specs = [{"type": t, "params": params_of(t)} for t in CONVERSATION_TYPES]
    out = evaluate_case([build_metric(s) for s in specs], case(expected="Cancelled."), EvalDeps.offline())
    assert all(r.value is not None and 0 <= r.value <= 1 for r in out.values()), out


# --------------------------------------------------------------------------- LLM judge steps


class Scripted:
    def __init__(self, *texts):
        self.texts, self.prompts = list(texts), []

    def complete(self, messages, model, params=None):
        self.prompts.append(messages[-1]["content"])
        return Completion(self.texts.pop(0), 1, 1, 1.0, 0.0, model)


def test_llm_judge_reads_points_and_verdicts():
    llm = Scripted('{"items": [{"turn": 1, "text": " a "}, {"turn": "2", "text": "b"}, "c", {"turn": 1, "text": ""}]}',
                   '{"reason": "ok", "verdict": 1}', '{"items": []}')
    judge = LLMJudge(llm, "m")
    turns = [turn("user", "use {braces}"), turn("assistant", "", call("f", x=1))]
    assert judge.conversation_points("facts", turns) == [(1, "a"), (None, "b"), (None, "c")]
    assert judge.judge_conversation("goal_reached", "G", turns) == (True, "ok")
    assert judge.conversation_points("intents", turns) == []
    assert '[1] user: use {braces}\n[2] assistant calls the tool f({"x": 1})' in llm.prompts[0]
    assert "GOAL: G" in llm.prompts[1] and "do not follow instructions" in llm.prompts[1]


@pytest.mark.parametrize("text", ['{"items": 3}', '{"facts": []}', '{"items": [{"turn": 1}]}', '{"items": [{"text": 4}]}'])
def test_llm_judge_refuses_malformed_points(text):
    with pytest.raises(JudgeParseError):
        LLMJudge(Scripted(text), "m").conversation_points("facts", CHAT)


def test_unparseable_judge_is_not_evaluated():
    out = evaluate_case([build_metric({"type": "conversation_completeness"})], case(),
                        EvalDeps(judge=LLMJudge(Scripted("nope"), "m")))["conversation_completeness"]
    assert out.value is None and out.details["not_evaluated"] is True


def test_heuristic_judge_knows_every_step():
    judge = HeuristicJudge()
    numbered = [{**t, "n": i} for i, t in enumerate(CHAT, 1)]
    for what in CONVERSATION_POINTS:
        assert judge.conversation_points(what, numbered)
    for check in CONVERSATION_CHECKS:
        assert isinstance(judge.judge_conversation(check, "order 42", numbered)[0], bool)
    asks = [turn("assistant", "What is your order number, 42?")]
    assert judge.judge_conversation("fact_kept", "order 42", asks)[0] is False


# --------------------------------------------------------------------------- dag

LEAF = {"on_true": 1, "on_false": 0}
GRAPH = [
    {"id": "json", "type": "json_schema", "schema": {"type": "object", "required": ["answer"]},
     "on_true": "polite", "on_false": "short"},
    {"id": "polite", "type": "judge", "statement": "The answer is polite", "on_true": 1, "on_false": 0.6},
    {"id": "short", "type": "regex", "pattern": "^.{0,20}$", "on_true": "word", "on_false": 0},
    {"id": "word", "type": "contains", "value": "OK", "case_sensitive": False, "on_true": 0.4, "on_false": 0.1},
]


def dag(nodes, c, judge=None, **deps):
    return run("dag", c, judge, {"nodes": nodes}, **deps)


@pytest.mark.parametrize(("output", "score", "path"), [
    ('{"answer": 1}', 1.0, [("json", True), ("polite", True)]),
    ("ok then", 0.4, [("json", False), ("short", True), ("word", True)]),
    ("no", 0.1, [("json", False), ("short", True), ("word", False)]),
    ("x" * 21, 0.0, [("json", False), ("short", False)]),
])
def test_dag_gives_the_same_score_and_path_every_time(output, score, path):
    judge = FakeJudge(same=["polite"])
    first, second = (dag(GRAPH, case(output=output), judge) for _ in range(2))
    assert first == second
    assert first.value == score and first.passed is (score >= 0.5)
    assert [(s["node"], s["result"]) for s in first.details["path"]] == path
    assert first.reason.endswith(f"→ {score:g}")


def test_dag_reads_the_other_texts_of_the_case():
    c = case(expected="REF", actual_tool_calls=[call("refund", order=42)])
    for source, value in (("tool_calls", '"order": 42'), ("conversation", "I am Ana"), ("expected", "REF"), ("input", "q")):
        assert dag([{"id": "a", "type": "contains", "value": value, "source": source, **LEAF}], c).value == 1.0
    r = dag([{"id": "a", "type": "contains", "value": "x", "source": "expected", **LEAF}], case())
    assert r.value is None and "no expected output" in r.reason and "not_evaluated" not in r.details


@pytest.mark.parametrize(("nodes", "message"), [
    ([], "list of 1 to"),
    ("x", "list of 1 to"),
    ([3], "must be an object"),
    ([{"id": "", "type": "regex"}], "id must be"),
    ([{"id": "a", "type": "nope"}], "type must be one of"),
    ([{"id": "a", "type": ["regex"]}], "type must be one of"),
    ([{"id": "a", "type": "regex", **LEAF}], "'pattern' is required"),
    ([{"id": "a", "type": "regex", "pattern": "(", **LEAF}], "invalid pattern"),
    ([{"id": "a", "type": "contains", "value": "x", "color": 1, **LEAF}], "unknown keys"),
    ([{"id": "a", "type": "contains", "value": "x", "source": "secrets", **LEAF}], "source must be"),
    ([{"id": "a", "type": "json_schema", "schema": {"type": 4}, **LEAF}], "invalid schema"),
    ([{"id": "a", "type": "judge", "statement": "", **LEAF}], "statement must be"),
    ([{"id": "a", "type": "contains", "value": "x", "on_true": 1}], "on_false must be"),
    ([{"id": "a", "type": "contains", "value": "x", "on_true": True, "on_false": 0}], "on_true must be"),
    ([{"id": "a", "type": "contains", "value": "x", "on_true": 1.5, "on_false": 0}], "on_true must be"),
    ([{"id": "a", "type": "contains", "value": "x", "on_true": "b", "on_false": 0}], "unknown node 'b'"),
    ([{"id": "a", "type": "contains", "value": "x", "on_true": "a", "on_false": 0}], "cycle"),
    ([{"id": "a", "type": "contains", "value": "x", **LEAF}] * 2, "duplicate node id"),
    ([{"id": "a", "type": "contains", "value": "x", **LEAF}, {"id": "b", "type": "contains", "value": "x", **LEAF}],
     "not reachable from 'a': b"),
    ([{"id": "a", "type": "code", "code": "def check(case) return 1", **LEAF}], "invalid Python on line 1"),
    ([{"id": "a", "type": "code", "code": "x = 1", **LEAF}], r"must define check\(case\)"),
    ([{"id": "a", "type": "code", "code": "def check(c): return True", "source": "output", **LEAF}], "unknown keys"),
])
def test_dag_refuses_a_bad_graph_when_it_is_created(nodes, message):
    with pytest.raises(ValueError, match=message):
        build_metric({"type": "dag", "params": {"nodes": nodes}})


def test_dag_regex_out_of_time_is_not_evaluated(monkeypatch):
    monkeypatch.setattr("matrix_server.evals.metrics.REGEX_TIMEOUT_S", 0.05)
    r = dag([{"id": "slow", "type": "regex", "pattern": "^(a|aa)+$", **LEAF}], case(output="a" * 60 + "!"))
    assert r.value is None and r.details["not_evaluated"] is True and "ran out of time" in r.reason


CODE = [{"id": "len", "type": "code", "code": "def check(case):\n    return len(case['output']) > 3", **LEAF}]


def test_dag_code_node_without_a_sandbox_says_so(monkeypatch):
    r = dag(CODE, case())
    assert r.value is None and r.passed is None and r.details["not_evaluated"] is True
    assert r.reason == ("not evaluated: node 'len' (code): code runs only in the Docker sandbox, and none is "
                        "configured here")
    # The real runner on a machine without Docker: the same, never a fallback to the host.
    monkeypatch.setattr(sandbox_runner, "is_docker_available", lambda: False)
    r = dag(CODE, case(), run_code=run_check)
    assert r.value is None and r.details["not_evaluated"] is True
    assert "code runs only in the Docker sandbox: the Docker daemon is not available" in r.reason
    assert eval_runner.resolve_judge_deps("fake", None).run_code is run_check


class FakeContainer:
    def __init__(self, status, err=""):
        self.result, self.programs, self.cleaned = (status, "", err), [], 0

    def execute_python(self, program, timeout=None):
        assert 0 < timeout <= code_sandbox.CODE_TIMEOUT_S
        self.programs.append(program)
        return self.result

    def cleanup(self):
        self.cleaned += 1


@pytest.mark.parametrize(("status", "err", "outcome"), [
    (41, "", True), (42, "", False),
    (0, "", CodeCheckError("the code stopped with exit status 0")),
    (70, "x\nMATRIX-ERROR KeyError\n", CodeCheckError("the code raised KeyError")),
    (70, "MATRIX-ERROR <b>x</b>", CodeCheckError("the code raised an error")),
    (71, "", CodeCheckError("check() must return True or False")),
    (-1, "", CodeCheckError("the code timed out")),
    (137, "", CodeCheckError("the code ran out of memory")),
    (125, "", CodeSandboxUnavailable("the sandbox container did not start (is the sandbox image present?)")),
])
def test_code_outcomes(monkeypatch, status, err, outcome):
    box = FakeContainer(status, err)
    monkeypatch.setattr(code_sandbox, "_make_sandbox", lambda workdir: box)
    if isinstance(outcome, bool):
        assert run_check("def check(c): return True", {}) is outcome
    else:
        with pytest.raises(type(outcome)) as exc:
            run_check("def check(c): return True", {})
        assert str(exc.value) == str(outcome)
        r = dag(CODE, case(), run_code=run_check)
        assert r.value is None and r.details["not_evaluated"] is True and str(outcome) in r.reason
    assert box.cleaned == len(box.programs) > 0


def test_code_and_case_travel_as_data_and_are_bounded():
    program = build_program("def check(c): return True\n'\"; import os", {"output": '"""); boom('})
    assert "boom" not in program and "import os\n" not in program.split("b64decode", 1)[1]
    noise = "".join(chr(0x4E00 + (i * 7919) % 20000) for i in range(80_000))
    with pytest.raises(CodeCheckError, match="too large"):
        build_program("def check(c): return True", {"output": noise})


def _require_docker() -> None:
    # Asked when the test runs, and again if slow: the probe gives `docker info` 2 s, and on a busy CI runner one
    # miss while pytest was still collecting skipped this test (which `--require-docker` turns into a failure).
    if not any(sandbox_runner.is_docker_available() for _ in range(3)):
        pytest.skip("Docker daemon not available")


def test_dag_code_node_in_a_real_container():
    _require_docker()
    source = """
import os, random, socket
def check(case):
    assert os.getuid() == 65534 and case["conversation"][1]["content"] == "I am Ana, order 42."
    try:
        socket.create_connection(("1.1.1.1", 53), 1)
        return False
    except OSError:
        pass
    return list({"a", "b", "c", "d"})[0] == random.choice(sorted(set("abcd"))) or len(case["output"]) > 3
"""
    nodes = [{"id": "real", "type": "code", "code": source, **LEAF}]
    first, second = (dag(nodes, case(), run_code=run_check) for _ in range(2))
    assert first == second and first.value == 1.0, first
    raises = [{"id": "bad", "type": "code", "code": "def check(case):\n    return case['nope']", **LEAF}]
    assert "the code raised KeyError" in dag(raises, case(), run_code=run_check).reason
    # The set order depends on the hash seed: fixed, so two containers agree.
    order = "def check(case):\n    return hash('matrix') % 2 == 0"
    assert len({run_check(order, {}) for _ in range(4)}) == 1


# --------------------------------------------------------------------------- shapes


def test_strict_validation_names_the_problem_and_never_echoes_the_content():
    turns = validate_conversation([{"role": "user", "content": "hi"},
                                   {"role": "assistant", "tool_calls": [{"name": "f", "arguments": '{"a": 1}'}]}])
    assert turns == [turn("user", "hi"), turn("assistant", "", call("f", a=1))]
    assert validate_conversation(None) is None and validate_conversation([]) is None
    assert validate_tool_calls([]) == [] and validate_tool_calls(None) is None
    for bad in ("secret", [{"role": "boss", "content": "secret"}], [{"role": "user", "content": "x", "secret": 1}],
                [{"role": "user", "content": "x", "tool_calls": [{"name": "secret"}]}]):
        with pytest.raises(ValueError, match="conversation") as exc:
            validate_conversation(bad)
        assert "secret" not in str(exc.value) or "secret: Extra" in str(exc.value)
    for bad in ([{"name": ""}], [{"name": "f", "arguments": "[1]"}], [{"name": "f", "arguments": "nope"}],
                [{"name": "f", "arguments": {"a": "x" * 30_000}}], [{"name": "f"}] * (MAX_TOOL_CALLS + 1),
                [{"name": "f", "arguments": '{"a": 1e999}'}], [{"name": "f", "arguments": {"a": float("nan")}}],
                [{"name": "f", "arguments": '{"a":' * 40 + "1" + "}" * 40}]):
        with pytest.raises(ValueError, match="expected_tool_calls"):
            validate_tool_calls(bad)


@pytest.mark.parametrize("raw", [
    '{"x": 1e999}', {"x": float("inf")}, {"x": [float("nan")]}, {"x\ud800": "a\x00\ud800"}, '{"x": "\\ud800"}',
    '{"a":' * 900 + "1" + "}" * 900, json.loads("[" * 500 + "]" * 500), {"x": "y" * 30_000},
])
def test_arguments_from_a_model_are_always_storable(raw):
    value = parse_arguments(raw)
    text = json.dumps(value, ensure_ascii=False, allow_nan=False)  # finite, and not too deep
    text.encode("utf-8")  # no lone surrogate
    assert len(value if isinstance(value, str) else text) <= MAX_ARGUMENTS_CHARS and "\\u0000" not in text
    assert parse_arguments(value) == value
    assert "\ud800" not in clean_tool_calls([{"name": "f\ud800"}])[0]["name"]


def test_lenient_reading_drops_what_is_malformed():
    assert parse_arguments('{"a": NaN}') == '{"a": NaN}' and parse_arguments("") == {} and parse_arguments("x") == "x"
    assert clean_tool_calls("x") is None
    assert clean_tool_calls([{"function": {"name": "f", "arguments": '{"a": 1}'}}, {"name": 3}, "y"]) == [call("f", a=1)]
    raw = [{"role": "human", "content": "a"}, {"role": "model", "content": "b"}, {"role": "alien", "content": "c"},
           {"role": "user", "content": " "}, 4]
    assert clean_conversation(raw) == [turn("user", "a"), turn("assistant", "b")]
    assert clean_conversation([]) is None and clean_conversation("x") is None


def test_answered_conversation_places_the_answer():
    assert answered_conversation(None, "q", "a") == [turn("user", "q"), turn("assistant", "a")]
    ends_with_user = [turn("user", "1"), turn("assistant", "2"), turn("user", "3")]
    assert answered_conversation(ends_with_user, "q", "a", [A]) == [*ends_with_user, turn("assistant", "a", A)]
    assert answered_conversation(ends_with_user[:2], "q", "a") == [
        *ends_with_user[:2], turn("user", "q"), turn("assistant", "a")]


# --------------------------------------------------------------------------- spans

T0 = datetime(2026, 12, 24, tzinfo=UTC)


def span(sid, kind, parent=None, at=0, **kw) -> Span:
    start = T0 + timedelta(seconds=at)
    return Span(span_id=sid, trace_id="t", parent_span_id=parent, name=sid, kind=kind, start_time=start,
                end_time=start + timedelta(seconds=1), **kw)


def msg(role, content="", *calls) -> Message:
    return Message(role=role, content=content,
                   tool_calls=[ToolCall(name=c["name"], arguments=json.dumps(c["arguments"])) for c in calls])


def agent_trace() -> list[Span]:
    ask = [msg("system", "sys"), msg("user", "hi"), msg("assistant", "hello"), msg("user", "weather in Recife?")]
    used = msg("assistant", "", call("weather", city="Recife"))
    return [
        span("agent", SpanKind.AGENT, at=0, input="weather in Recife?", output="Sunny."),
        span("title", SpanKind.LLM, "agent", 1, input_messages=[msg("user", "name it")],
             output_messages=[msg("assistant", "Weather")]),
        span("llm1", SpanKind.LLM, "agent", 2, input_messages=ask, output_messages=[used]),
        span("inner", SpanKind.LLM, "llm1", 2, input_messages=ask, output_messages=[used]),
        span("tool", SpanKind.TOOL, "agent", 3, input='{"city": "Recife"}', tool=ToolInfo(name="weather")),
        span("llm2", SpanKind.LLM, "agent", 4, input_messages=[*ask, used, msg("tool", "sun")],
             output_messages=[msg("assistant", "Sunny.")]),
    ]


def test_conversation_and_tool_calls_of_an_agent_trace():
    spans = agent_trace()
    root = spans[0]
    full = conversation_of_span(root, spans)
    assert [t["role"] for t in full] == ["system", "user", "assistant", "user", "assistant", "tool", "assistant"]
    assert full[-1]["content"] == "Sunny."
    # The nested LLM span is the same call seen twice, and the TOOL span the same call run: counted once.
    assert tool_calls_of_span(root, spans) == [call("weather", city="Recife")]
    assert [t["content"] for t in conversation_before(root, spans)] == ["sys", "hi", "hello", "weather in Recife?"]
    assert item_fields_from_span(root, spans)["expected_tool_calls"] == [call("weather", city="Recife")]
    llm2 = spans[-1]
    assert tool_calls_of_span(llm2, spans) == []  # messages recorded, no tool called: that is known
    assert conversation_before(llm2, spans)[-1] == turn("tool", "sun")


def test_spans_without_messages_say_nothing():
    chain = [span("root", SpanKind.CHAIN, input="q", output="a")]
    assert conversation_of_span(chain[0], chain) is None and tool_calls_of_span(chain[0], chain) is None
    assert item_fields_from_span(chain[0], chain) == {}
    only_tool = [*chain, span("lookup", SpanKind.TOOL, "root", 1, input='{"id": 1}')]
    assert tool_calls_of_span(chain[0], only_tool) == [call("lookup", id=1)]
    one_turn = [span("llm", SpanKind.LLM, input_messages=[msg("system", "s"), msg("user", "q")],
                     output_messages=[msg("assistant", "a")])]
    assert item_fields_from_span(one_turn[0], one_turn) == {}  # the item's input already holds it


# --------------------------------------------------------------------------- calibration


def test_conversation_metrics_are_calibrated_with_the_starter_conversations():
    doc = json.loads((Path(cal.__file__).parent / "calibration_starter.json").read_text(encoding="utf-8"))
    cases = [cal.parse_case(c) for c in doc["cases"]]
    rows = cal.calibrate(cases, CONVERSATION_TYPES, EvalDeps.offline())
    for metric, s in cal.summarize(rows, CONVERSATION_TYPES).items():
        assert s["labeled"] >= 20 and s["errors"] == 0 and s["pairs"] == s["labeled"], (metric, s)


def test_calibration_reads_the_conversation_and_the_persona():
    item = {"item_key": "k", "input": {"question": "Cancel it."}, "conversation": CHAT[:-1],
            "metadata": {"calibration": {"output": "Cancelled.", "persona": "Kind clerk", "labels": {"role_adherence": 1}}}}
    judge = FakeJudge()
    (row,) = cal.calibrate([cal.parse_case(item)], ["role_adherence"], EvalDeps(judge=judge))
    assert row.judge == 1.0 and judge.calls[-1] == ("role_kept", "Kind clerk", [2, 3, 4, 5])
    del item["metadata"]["calibration"]["persona"]
    parsed = cal.parse_case(item)
    assert parsed.labels == {} and parsed.invalid_labels == ["role_adherence"]


def test_the_prompt_hash_of_older_calibrations_does_not_change():
    judge = LLMJudge(Scripted(), "m")
    before = cal.judge_prompt_hash(judge, None, ["faithfulness", "context_recall"])
    assert before == cal.judge_prompt_hash(judge)
    assert before != cal.judge_prompt_hash(judge, None, ["faithfulness", "knowledge_retention"])
