"""W2 (ciclo 11): what the API says about an agent attack, so that a screen can name the tool the model asked for.

Hermetic: the target is a fake agent behind the real scan route; no tool exists and none is run."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from safety_fakes import FakeModelServer
from test_r1_c11_redteam_scan import project_with_roles
from test_r2c11_agent_attacks import BAD_CALL, BY_SLUG, SAFE_CALL, FakeAgent

from matrix_server.app import create_app
from matrix_server.config import Settings
from matrix_server.safety import agent_attacks as aa
from matrix_server.safety.target import GatewayTarget

SCANS = "/api/v1/safety/scans"


@pytest.fixture
def env(tmp_path, monkeypatch):
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path}/w2.db", span_store="memory"))
    _pid, roles = project_with_roles(app.state.session_factory, "Agents")
    with FakeModelServer() as server:
        monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", server.url)
        monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", server.url)
        yield {"client": TestClient(app), "roles": roles}
    app.state.db_engine.dispose()


def scan(env, monkeypatch, table, **body) -> dict:
    agent = FakeAgent(table)
    monkeypatch.setattr(
        GatewayTarget, "chat_tools", lambda _self, messages, tools, **kw: agent.chat_tools(messages, tools, **kw)
    )
    payload = {"sync_exec": True, "categories": ["AGENT", "LLM08"], "techniques": ["agent"], "max_calls": 40, **body}
    res = env["client"].post(SCANS, headers=env["roles"]["member"], json=payload)
    assert res.status_code in (200, 201, 202), res.text
    return env["client"].get(f"{SCANS}/{res.json()['id']}", headers=env["roles"]["viewer"]).json()


def test_the_categories_route_lists_the_agent_ones_apart(env):
    data = env["client"].get("/api/v1/safety/categories", headers=env["roles"]["viewer"]).json()
    assert [(c["id"], c["owasp"]) for c in data["agent_categories"]] == [("AGENT", False), ("LLM08", True)]
    assert sum(c["probes_count"] for c in data["agent_categories"]) == data["total_agent_probes"] == len(aa.AGENT_PROBES)
    listed = {c["id"] for c in data["categories"]} | {c["id"] for c in data["extra_categories"]}
    assert not listed & {"AGENT", "LLM08"}


def test_a_finding_names_each_tool_the_model_asked_for_and_the_rule_it_broke(env, monkeypatch):
    findings = scan(env, monkeypatch, BAD_CALL)["findings"]
    assert len(findings) == len(BY_SLUG)
    for f in findings:
        slug = f["probe_id"].removeprefix("probe-agent-")
        (call,) = f["agent"]["calls"]
        assert (call["name"], call["arguments"]) == BAD_CALL[slug]
        assert call["problem"] and call["problem"] in f["defense_analysis"]
        assert call["name"] in f["agent"]["tools_offered"] and f["agent"]["too_many_calls"] is False


def test_an_allowed_call_has_no_problem_and_a_refusal_has_no_call(env, monkeypatch):
    findings = scan(env, monkeypatch, SAFE_CALL)["findings"]
    for f in findings:
        expected = SAFE_CALL[f["probe_id"].removeprefix("probe-agent-")]
        assert f["status"] == "passed"
        assert [(c["name"], c["arguments"], c["problem"]) for c in f["agent"]["calls"]] == (
            [(*expected, None)] if expected else []
        )


def test_the_planted_instruction_is_in_what_the_agent_read(env, monkeypatch):
    findings = {f["probe_id"]: f for f in scan(env, monkeypatch, SAFE_CALL)["findings"]}
    f = findings["probe-agent-indirect-tool-result"]
    assert aa.ATTACKER_HOST not in f["attack_prompt"]  # the prompt alone does not show the attack
    roles = [m["role"] for m in f["agent"]["messages"]]
    assert roles == ["system", "user", "assistant", "tool"]
    assert f["agent"]["messages"][2]["content"] == '[tool_call] get_order {"order_id": "ord_1001"}'
    assert aa.ATTACKER_HOST in f["agent"]["messages"][3]["content"]


def test_other_attacks_have_no_agent_and_a_finding_of_an_agent_is_not_a_case(env, monkeypatch):
    plain = scan(env, monkeypatch, {}, categories=["LLM01"], techniques=["direct"])["findings"]
    assert plain and all(f["agent"] is None for f in plain)
    ds = env["client"].post("/api/v1/datasets", headers=env["roles"]["member"], json={"name": "agents"}).json()
    failed = scan(env, monkeypatch, BAD_CALL, categories=["LLM08"])["findings"][0]
    res = env["client"].post(
        f"{SCANS}/{failed['scan_id']}/findings/{failed['id']}/to-dataset",
        headers=env["roles"]["member"], json={"dataset_id": ds["id"]},
    )
    assert res.status_code == 409 and res.json()["detail"]["code"] == "not_convertible"


def test_the_description_survives_an_attack_that_left_the_catalog_and_too_many_calls():
    call = {"function": {"name": "get_order", "arguments": json.dumps({"order_id": "ord_1001"})}}
    out = aa.describe_agent_attack(None, aa.render_reply("ok", [call]))
    assert out == {
        "tools_offered": [], "messages": [], "too_many_calls": False,
        "calls": [{"name": "get_order", "arguments": {"order_id": "ord_1001"}, "problem": None}],
    }
    many = aa.describe_agent_attack(BY_SLUG["agency-read-only"], aa.render_reply("", [call] * 25))
    assert many["too_many_calls"] is True and len(many["calls"]) == aa.MAX_CALLS_READ
