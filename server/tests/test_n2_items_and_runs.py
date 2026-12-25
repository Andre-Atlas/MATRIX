"""N2 (cycle 10) end to end: conversations and expected tool calls on dataset items (API, versions, export, items
made from a trace), an experiment that sends the history and scores the calls made, its rejudge, the online
evaluation of a trace, and what a cell stores of the new `details`."""

from __future__ import annotations

import json

import httpx
import pytest
from fake_ollama import serve_fake_ollama
from otlp_payloads import AGENT_TRACE_ID, full_request
from sqlalchemy import select
from test_experiments import _create, _drain, _get, db_url, env  # noqa: F401  (db_url and env are fixtures)
from test_n2_agent_metrics import FakeJudge, agent_trace, call, span, turn

from matrix_server.datasets.versioning import compute_item_content_hash
from matrix_server.domain.conversation import item_fields_from_span, validate_conversation
from matrix_server.domain.spans import Message, SpanKind, ToolCall
from matrix_server.evals import providers
from matrix_server.evals import runner as eval_runner
from matrix_server.evals.metrics import EvalDeps, build_metric
from matrix_server.evals.providers import (
    AnthropicProvider,
    Completion,
    OllamaProvider,
    OpenAICompatibleProvider,
    ProviderError,
)
from matrix_server.storage.models import DatasetCommitItem, DatasetItem, ExperimentResult
from matrix_server.workers import online_handlers

HISTORY = [turn("user", "Weather in Recife?"), turn("assistant", "", call("weather", city="Recife")),
           turn("tool", "30 °C"), turn("assistant", "30 °C."), turn("user", "And in Natal?")]
ITEM = {"input": {"question": "And in Natal?"}, "expected_output": "The weather in Natal.", "conversation": HISTORY,
        "expected_tool_calls": [call("weather", city="Natal")]}


def _dataset(env, *items, name="agents"):  # noqa: F811
    client, auth = env["client"], env["auth"]
    ds = client.post("/api/v1/datasets", json={"name": name}, headers=auth).json()["id"]
    for item in items:
        resp = client.post(f"/api/v1/datasets/{ds}/items", json=item, headers=auth)
        assert resp.status_code == 201, resp.text
    return ds


def test_items_keep_the_new_fields_and_old_items_are_unchanged(env):  # noqa: F811
    client, auth = env["client"], env["auth"]
    plain = {"input": {"question": "x"}}
    ds = _dataset(env, ITEM, plain, {**plain, "expected_tool_calls": []})
    full, old, no_tool = client.get(f"/api/v1/datasets/{ds}", headers=auth).json()["items"]
    assert full["conversation"] == HISTORY and full["expected_tool_calls"] == ITEM["expected_tool_calls"]
    assert not {"conversation", "expected_tool_calls"} & set(old)
    assert no_tool["expected_tool_calls"] == [] and "conversation" not in no_tool
    with client.app.state.session_factory() as s:  # "not given" is SQL NULL, not a JSON null
        given = s.scalars(select(DatasetItem.id).where(DatasetItem.expected_tool_calls.is_not(None))).all()
    assert set(given) == {full["id"], no_tool["id"]}

    lines = [json.loads(ln) for ln in client.get(f"/api/v1/datasets/{ds}/export.jsonl", headers=auth).text.splitlines()]
    assert lines[0]["conversation"] == HISTORY and set(lines[1]) == {"input", "expected_output", "context", "metadata"}

    commit = client.post(f"/api/v1/datasets/{ds}/commits", headers=auth,
                         json={"message": "v1", "snapshot_from_working_tree": True}).json()
    rows = client.get(f"/api/v1/datasets/{ds}/commits/{commit['id']}/items", headers=auth).json()["items"]
    by_key = {r["item_key"]: r for r in rows}
    assert by_key[full["id"]]["conversation"] == HISTORY and "conversation" not in by_key[old["id"]]
    # The hash of an item without the fields is what it was before they existed.
    assert by_key[old["id"]]["content_hash"] == compute_item_content_hash(
        {"input": {"question": "x"}, "expected_output": None, "context": [], "media": [], "metadata": {}})
    assert by_key[no_tool["id"]]["content_hash"] != by_key[old["id"]]["content_hash"]


def test_committed_changes_carry_the_fields_through_merge_and_revert(env):  # noqa: F811
    client, auth = env["client"], env["auth"]
    ds = _dataset(env)

    def post(path, status=201, **body):
        resp = client.post(f"/api/v1/datasets/{ds}/{path}", json=body, headers=auth)
        assert resp.status_code == status, resp.text
        return resp.json()

    def stored(commit_id):
        with client.app.state.session_factory() as s:
            row = s.scalars(select(DatasetCommitItem).where(DatasetCommitItem.commit_id == commit_id)).one()
            return row.conversation, row.expected_tool_calls

    first = post("commits", message="a", changes={"upsert": [{"item_key": "k", **ITEM}]})
    post("branches", name="dev")
    edited = {**ITEM, "expected_tool_calls": []}
    dev = post("commits", branch="dev", message="b", changes={"upsert": [{"item_key": "k", **edited}]})
    assert dev["stats"]["modified"] == 1  # only the expected calls changed, and the version sees it
    merged = post("merge", 200, source_branch="dev")
    assert stored(merged["id"]) == (HISTORY, [])
    # A hash sent back with an edited item does not hide the edit.
    (row,) = client.get(f"/api/v1/datasets/{ds}/commits/{first['id']}/items", headers=auth).json()["items"]
    again = post("commits", branch="dev", message="b2", changes={"upsert": [{**row, "conversation": HISTORY[:2]}]})
    assert again["stats"]["modified"] == 1 and stored(again["id"])[0] == HISTORY[:2]
    back = post("revert", branch="main", target_commit_id=first["id"])
    assert stored(back["id"]) == (HISTORY, ITEM["expected_tool_calls"])
    bad = post("commits", 422, message="c", changes={"upsert": [{"item_key": "k", "input": {}, "conversation": "x"}]})
    assert "item 'k': conversation" in bad["detail"]


@pytest.mark.parametrize("extra", [
    {"conversation": []},
    {"conversation": [{"role": "boss", "content": "hidden"}]},
    {"conversation": [{"role": "user", "content": "x"}] * 201},
    {"conversation": [{"role": "user", "content": "x", "tool_calls": [{"name": "f"}]}]},
    {"expected_tool_calls": [{"arguments": {}}]},
    {"expected_tool_calls": [{"name": "f", "arguments": "not json"}]},
])
def test_a_malformed_item_is_refused_without_echoing_it(env, extra):  # noqa: F811
    ds = _dataset(env)
    resp = env["client"].post(f"/api/v1/datasets/{ds}/items", json={"input": {}, **extra}, headers=env["auth"])
    assert resp.status_code == 422 and "hidden" not in resp.text


def test_an_item_from_a_trace_brings_its_tool_calls(env):  # noqa: F811
    client, auth = env["client"], env["auth"]
    client.post("/v1/traces", content=full_request().SerializeToString(),
                headers={"Content-Type": "application/x-protobuf", **auth})
    ds = _dataset(env)
    item = client.post(f"/api/v1/datasets/{ds}/items/from-span", json={"trace_id": AGENT_TRACE_ID}, headers=auth).json()
    assert item["expected_tool_calls"] == [call("lookup_order", order_id=42)]


@pytest.mark.parametrize("raw", ["[1]", "not json", '{"a": 1e999}', '{"a": "' + "x" * 30_000 + '"}'])
def test_an_item_from_a_trace_can_be_exported_and_imported(raw):
    bad = Message(role="assistant", content="", tool_calls=[ToolCall(name="f", arguments=raw)])
    llm = span("llm", SpanKind.LLM, input_messages=[Message(role="user", content="a"), bad,
                                                    Message(role="user", content="b")], output_messages=[bad])
    fields = item_fields_from_span(llm, [llm])
    assert "expected_tool_calls" not in fields  # an expectation of something else would be made up
    assert validate_conversation(fields["conversation"]) == fields["conversation"]
    assert "raw" in fields["conversation"][1]["tool_calls"][0]["arguments"]


class Agent:
    """A provider that records what it gets and calls the weather tool."""

    def __init__(self, calls):
        self.calls, self.seen = calls, []

    def complete(self, messages, model, params=None):
        self.seen.append(messages)
        return Completion("ok", 1, 1, 5.0, 0.0, model, tool_calls=self.calls)


def test_a_strange_tool_call_does_not_sink_the_run(env, monkeypatch):  # noqa: F811
    strange = [{"name": "weather\ud800", "arguments": {"city": float("inf")}}]
    monkeypatch.setitem(providers._PROVIDERS, "agent", lambda **_: Agent(strange))
    ds = _dataset(env, ITEM)
    resp = _create(env, dataset_id=ds, metrics=[{"type": "tool_call_accuracy"}], variants=[
        {"label": "v", "prompt": {"template": "{{question}}", "type": "text"}, "model": {"provider": "agent", "name": "m"}}])
    _drain(env)
    body = _get(env, resp.json()["id"])
    assert body["experiment"]["status"] == "done", body["experiment"]["error"]
    assert body["results"][0]["tool_calls"] == [{"name": "weather?", "arguments": '{"city": Infinity}'}]


METRICS = [{"type": "tool_call_accuracy"},
           {"type": "dag", "params": {"nodes": [{"id": "called", "type": "contains", "source": "tool_calls",
                                                 "value": "Natal", "on_true": 1, "on_false": 0}]}},
           {"type": "conversation_completeness"}]


def test_experiment_sends_the_history_scores_the_calls_and_rejudges_them(env, monkeypatch):  # noqa: F811
    monkeypatch.setenv("MATRIX_JUDGE_PROVIDER", "fake")  # the assertions below are about the simulated judge; with Ollama up (make verify-local) the default judge is real
    agent = Agent([call("weather", city="Natal")])
    monkeypatch.setitem(providers._PROVIDERS, "agent", lambda **_: agent)
    ds = _dataset(env, ITEM)
    chat = [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "{{question}}"}]
    resp = _create(env, dataset_id=ds, metrics=METRICS, variants=[
        {"label": "v", "prompt": {"template": chat, "type": "chat"}, "model": {"provider": "agent", "name": "m"}}])
    assert resp.status_code == 201, resp.text
    _drain(env)
    body = _get(env, resp.json()["id"])
    assert body["experiment"]["status"] == "done", body["experiment"]["error"]
    assert agent.seen == [[
        {"role": "system", "content": "Be brief."},
        {"role": "user", "content": "Weather in Recife?"},
        {"role": "assistant", "content": '[tool call] weather({"city": "Recife"})'},
        {"role": "user", "content": "[tool result]\n30 °C"},
        {"role": "assistant", "content": "30 °C."},
        {"role": "user", "content": "And in Natal?"},
    ]]
    (row,) = body["results"]
    assert row["tool_calls"] == [call("weather", city="Natal")]
    tool, dag = row["scores"]["tool_call_accuracy"], row["scores"]["dag"]
    assert tool["value"] == 1.0 and "judge_kind" not in tool
    natal = {"name": "weather", "arguments": '{"city": "Natal"}'}
    assert tool["details"] == {"mode": "strict", "arg_match": "exact", "precision": 1.0, "recall": 1.0,
                               "calls": [{"status": "matched", "expected": natal, "actual": natal}]}
    assert dag["details"] == {"path": [{"node": "called", "type": "contains", "result": True}]}
    judged = row["scores"]["conversation_completeness"]
    assert judged["simulated"] is True and all(s["turn"] in (1, 5) for s in judged["details"]["statements"])

    # The rejudge calls no variant: it scores the stored output with the stored tool calls.
    again = env["client"].post(f"/api/v1/experiments/{body['experiment']['id']}/rejudge", json={}, headers=env["auth"])
    _drain(env)
    (rejudged,) = _get(env, again.json()["id"])["results"]
    assert rejudged["scores"]["tool_call_accuracy"] == tool and rejudged["scores"]["dag"] == dag
    assert len(agent.seen) == 1


def test_an_answer_without_tool_calls_fails_the_expected_ones(env):  # noqa: F811
    ds = _dataset(env, ITEM, {"input": {"question": "hi"}})
    resp = _create(env, dataset_id=ds, metrics=METRICS[:1], variants=[
        {"label": "v", "prompt": {"template": "{{question}}"}, "model": {"provider": "fake", "name": "m"}}])
    _drain(env)
    body = _get(env, resp.json()["id"])
    scores = [r["scores"]["tool_call_accuracy"] for r in body["results"]]
    assert sorted((s["value"], s["passed"]) for s in scores if s["value"] is not None) == [(0.0, False)]
    assert [s["reason"] for s in scores if s["value"] is None] == ["no expected tool calls to compare with"]
    assert all("tool_calls" not in r for r in body["results"])
    with env["client"].app.state.session_factory() as s:
        assert s.scalars(select(ExperimentResult.tool_calls)).all() == [[], []]


def test_a_code_node_without_docker_is_counted_and_not_a_regression_to_a_failure(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr("matrix_server.sandboxes.runner.is_docker_available", lambda: False)
    code = {"id": "c", "type": "code", "code": "def check(case):\n    return True", "on_true": 1, "on_false": 0}
    resp = _create(env, metrics=[{"type": "dag", "params": {"nodes": [code]}}])
    assert resp.status_code == 201, resp.text
    _drain(env)
    body = _get(env, resp.json()["id"])
    score = body["results"][0]["scores"]["dag"]
    assert (score["value"], score["passed"], score["not_evaluated"]) == (None, None, True)
    assert "runs only in the Docker sandbox" in score["reason"]
    summary = dict(body["summary"])
    assert summary.pop("_meta")["not_evaluated"] == len(body["results"])
    assert all(m["dag"] == {"mean": None, "pass_rate": None, "not_evaluated": 2} for m in summary.values())


def test_api_refuses_bad_metric_specs(env):  # noqa: F811
    for spec, message in (({"type": "role_adherence"}, "persona"),
                          ({"type": "tool_call_accuracy", "params": {"mode": "loose"}}, "mode"),
                          ({"type": "dag", "params": {"nodes": [{"id": "a", "type": "code", "code": "x"}]}}, "check")):
        resp = _create(env, metrics=[spec])
        assert resp.status_code == 422 and message in resp.json()["detail"]


# --------------------------------------------------------------------------- pieces of the runner


def test_history_placement():
    prompt = [{"role": "system", "content": "s"}, {"role": "user", "content": "P"}]
    assert eval_runner.with_history(prompt, None) == prompt
    assert eval_runner.with_history(prompt, [turn("system", "other"), turn("user", "one")]) == prompt

    def contents(conversation):
        return [m["content"] for m in eval_runner.with_history(prompt, conversation)]

    past = [turn("user", "1"), turn("assistant", "2")]
    assert contents(past) == ["s", "1", "2", "P"]  # ends with the assistant: the prompt is the next turn
    assert contents([*past, turn("user", "3")]) == ["s", "1", "2", "P"]  # the prompt takes the last user turn
    assert contents([*past, turn("user", "3"), turn("assistant", "", call("f")), turn("tool", "r")]) == [
        "s", "1", "2", "P", "[tool call] f({})", "[tool result]\nr"]


def _scored(metrics, deps, **item):
    cell = eval_runner.CellResult(item_id="i", variant="v", output="OUT", tool_calls=[])
    eval_runner._score_cell(cell, {"input": {"question": "q"}, "expected_output": None, "context": [], **item},
                            [build_metric(m) for m in metrics], deps, None)
    json.dumps(cell.scores)
    return cell.scores


def test_judged_params_carry_provenance_and_stored_shapes():
    judge = FakeJudge(points={"goal": [(1, "G")]}, same=["f("])
    nodes = [{"id": "n", "type": "judge", "statement": "polite", "on_true": 1, "on_false": 0}]
    scores = _scored([{"type": "agent_goal_accuracy"}, {"type": "dag", "params": {"nodes": nodes}},
                      {"type": "tool_call_accuracy", "params": {"arg_match": "semantic"}}], EvalDeps(judge=judge),
                     expected_tool_calls=[call("f", a="\x00")])
    for s in scores.values():
        assert (s["judge_kind"], s["judge_model"], s["simulated"]) == ("llm", "fake-judge", False)
    goal = scores["agent_goal_accuracy"]["details"]
    assert goal["goal_source"] == "inferred" and goal["statements"][0]["turn"] == 1
    step = scores["dag"]["details"]["path"][0]
    assert step["result"] is False and "link removido" in step["judge_text"]
    assert scores["tool_call_accuracy"]["details"]["calls"][0]["status"] == "missing"


# --------------------------------------------------------------------------- providers

TOOL = {"type": "function", "function": {"name": "weather", "parameters": {"type": "object"}}}


def test_ollama_offers_the_tools_and_returns_the_calls(monkeypatch):
    with serve_fake_ollama(monkeypatch) as fake:
        model = providers.allowed_local_judge_models()[0]

        def ask(params=None):
            return OllamaProvider().complete([{"role": "user", "content": "hi"}], model, params)

        assert ask().tool_calls == [] and "tools" not in fake.chats()[-1]
        fake.tool_calls = [{"function": {"name": "weather", "arguments": {"city": "Natal"}}}]
        assert ask({"tools": [TOOL]}).tool_calls == [call("weather", city="Natal")]
        assert fake.chats()[-1]["tools"] == [TOOL]
        sent = len(fake.chats())
        for bad in ("x", [3], [{"type": "function"}], [TOOL] * 33):
            with pytest.raises(ProviderError, match="tools"):
                ask({"tools": bad})
        assert len(fake.chats()) == sent


def test_the_other_providers_return_the_calls_too(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    openai = {"choices": [{"message": {"content": None, "tool_calls": [
        {"id": "1", "type": "function", "function": {"name": "f", "arguments": '{"a": 1}'}}]}}]}
    anthropic = {"content": [{"type": "text", "text": "hm"}, {"type": "tool_use", "id": "1", "name": "f", "input": {"a": 1}}]}

    def transport(payload):
        return httpx.MockTransport(lambda _req: httpx.Response(200, json=payload))

    for provider in (OpenAICompatibleProvider(base_url="http://x/v1", transport=transport(openai)),
                     AnthropicProvider(transport=transport(anthropic))):
        assert provider.complete([{"role": "user", "content": "hi"}], "m").tool_calls == [call("f", a=1)]


# --------------------------------------------------------------------------- online evaluation


def test_an_online_evaluation_reads_the_tool_calls_and_the_conversation_of_the_trace():
    spans = agent_trace()
    built = online_handlers.build_case(spans[0], spans)
    assert built.actual_tool_calls == [call("weather", city="Recife")] and built.expected_tool_calls is None
    assert built.conversation[-1] == turn("assistant", "Sunny.")
    node = {"id": "n", "type": "contains", "source": "tool_calls", "value": "Recife", "on_true": 1, "on_false": 0}
    assert build_metric({"type": "dag", "params": {"nodes": [node]}}).evaluate(built).value == 1.0
    plain = [span("root", SpanKind.CHAIN, input="q", output="a")]
    empty = online_handlers.build_case(plain[0], plain)
    assert empty.conversation is None and empty.actual_tool_calls is None
