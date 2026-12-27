"""The tools through a real MCP client, over a real API and worker."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import anyio
import httpx
import pytest
from conftest import LLM_SPAN, SERVER_BIN, SERVER_DIR, TRACE_ID
from mcp import Client, StdioServerParameters

from matrix_mcp.config import Config
from matrix_mcp.server import build_server

READ_TOOLS = {
    "matrix_status", "overview", "list_traces", "get_trace", "list_sessions", "get_session", "list_training_runs",
    "get_training_run", "compare_training_runs", "list_models", "get_model", "get_lineage", "list_experiments",
    "get_experiment", "list_datasets", "get_dataset", "benchmark_runs", "safety_scans", "list_prompts", "get_prompt",
    "gateway_usage", "list_alerts", "drift_reports",
}
WRITE_TOOLS = {
    "create_dataset", "add_dataset_item", "add_trace_to_dataset", "score_trace", "create_prompt_version",
    "create_experiment", "run_playground", "rejudge_experiment",
}


def _text(result) -> str:
    return "".join(c.text for c in result.content)


def _run(steps, config: Config | StdioServerParameters):
    """Run `steps(ok, fail)`: `ok` gives the parsed answer of a tool, `fail` the text of the error it must give."""

    async def main():
        target = config if isinstance(config, StdioServerParameters) else build_server(config)
        async with Client(target) as client:
            async def ok(tool: str, **args):
                result = await client.call_tool(tool, args)
                assert not result.is_error, _text(result)
                return json.loads(_text(result))

            async def fail(tool: str, **args) -> str:
                result = await client.call_tool(tool, args)
                assert result.is_error, _text(result)
                return _text(result)

            await steps(ok, fail)

    anyio.run(main)


def _config(live, *, write: bool = False) -> Config:
    return Config(endpoint=live.endpoint, env_key=live.write_key if write else live.read_key, write=write)


def test_only_reads_unless_asked(live):
    async def names(write: bool):
        async with Client(build_server(_config(live, write=write))) as client:
            return {t.name: t for t in (await client.list_tools()).tools}

    reading, writing = anyio.run(names, False), anyio.run(names, True)
    assert set(reading) == READ_TOOLS
    assert set(writing) == READ_TOOLS | WRITE_TOOLS
    assert all(t.annotations.read_only_hint for t in reading.values())
    assert all(writing[n].annotations.read_only_hint is False for n in WRITE_TOOLS)
    assert all(writing[n].annotations.destructive_hint is False for n in WRITE_TOOLS)
    assert not [n for n in writing if "delete" in n or "remove" in n]


def test_schemas_are_plain_for_every_client(live):
    """No `$ref`, no "or null" and a description in every tool: Gemini and GPT read the same list as Claude."""

    async def schemas():
        async with Client(build_server(_config(live, write=True))) as client:
            return (await client.list_tools()).tools

    for tool in anyio.run(schemas):
        text = json.dumps(tool.input_schema)
        assert tool.input_schema["type"] == "object"
        for keyword in ("$ref", "$defs", "anyOf", "null"):
            assert keyword not in text, (tool.name, keyword)
        assert tool.description and "\n" not in tool.description


def test_every_read_tool_answers(live):
    async def steps(ok, fail):
        assert (await ok("matrix_status"))["api_key"] == "ok"
        assert (await ok("overview"))["trace_count"] >= 1  # the playground also leaves traces
        for tool in (
            "list_sessions", "list_training_runs", "list_models", "list_experiments", "list_datasets", "benchmark_runs",
            "safety_scans", "list_prompts", "list_alerts", "drift_reports",
        ):
            await ok(tool)
        assert "stats" in await ok("gateway_usage", calls=5)
        for tool, args in {
            "get_session": {"session_id": "x"}, "get_training_run": {"run_id": "x"},
            "compare_training_runs": {"run_ids": ["x", "y"]}, "get_experiment": {"experiment_id": "x"},
            "get_dataset": {"dataset_id": "x"}, "get_prompt": {"name": "x"}, "benchmark_runs": {"run_id": "x"},
            "safety_scans": {"scan_id": "x"}, "drift_reports": {"report_id": "x"}, "get_lineage": {"node": "run:x"},
        }.items():
            assert "404" in await fail(tool, **args)
        assert "no registry model" in await fail("get_model", model="x")

    _run(steps, _config(live))


def test_debug_a_failed_trace(live):
    async def steps(ok, fail):
        found = await ok("list_traces", since="1h")
        assert [t["trace_id"] for t in found["traces"]] == [TRACE_ID]
        assert (await ok("list_traces", since="1h", name="nada")) == {}

        trace = await ok("get_trace", trace_id=TRACE_ID, max_chars=100)
        assert [s["name"] for s in trace["spans"]] == ["assistente", "resposta"]
        failed = trace["spans"][1]
        assert (failed["status"], failed["status_message"], failed["model"]) == (
            "error", "tempo esgotado", "qwen2.5:0.5b"
        )
        assert failed["input"].endswith("chars]") and len(failed["input"]) < 130

        whole = await ok("get_trace", trace_id=TRACE_ID, span_id=LLM_SPAN)
        assert whole["input"] == "pergunta longa " * 200
        assert "no span" in await fail("get_trace", trace_id=TRACE_ID, span_id="ffff")
        assert "invalid id" in await fail("get_trace", trace_id="..")

    _run(steps, _config(live))


def test_training_runs_and_registry(live):
    with httpx.Client(
        base_url=live.endpoint, trust_env=False, headers={"Authorization": f"Bearer {live.write_key}"}
    ) as http:
        def post(path: str, body: dict) -> dict:
            answer = http.post(f"/api/v1{path}", json=body)
            assert answer.is_success, answer.text
            return answer.json()

        runs = []
        for rate in (0.1, 0.01):
            run = post("/runs", {"name": f"treino-{rate}", "params": {"lr": rate, "epochs": 3}})["id"]
            post(f"/runs/{run}/metrics", {"points": [{"key": "loss", "step": i, "value": rate * i} for i in range(20)]})
            runs.append(run)
        model = post("/mlops/models", {"name": "classificador"})["id"]
        version = post(f"/mlops/models/{model}/versions", {"run_id": runs[0]})

    async def steps(ok, fail):
        assert {r["id"] for r in (await ok("list_training_runs", search="treino"))["runs"]} == set(runs)
        run = await ok("get_training_run", run_id=runs[0], metrics=["loss"], max_points=10)
        assert run["metrics"][0]["max"] == pytest.approx(1.9)
        assert 0 < len(run["curves"]["loss"]["values"]) <= 20
        compared = await ok("compare_training_runs", run_ids=runs)
        assert [r["params"] for r in compared["runs"]] == [{"lr": 0.1}, {"lr": 0.01}]
        assert compared["equal_params"] == 1

        assert (await ok("list_models"))["items"][0]["name"] == "classificador"
        found = await ok("get_model", model="classificador")
        assert found == await ok("get_model", model=model) and found["versions"][0]["version"] == version["version"]
        lineage = await ok("get_lineage", node=f"run:{runs[0]}")
        assert len(lineage["nodes"]) == 2

    _run(steps, _config(live))


def test_from_failure_to_experiment(live):
    """The path the MCP exists for: a bad answer becomes a case, a new prompt is tried and measured."""

    async def steps(ok, fail):
        dataset = (await ok("create_dataset", name="capitais"))["id"]
        saved = await ok("add_trace_to_dataset", dataset_id=dataset, trace_id=TRACE_ID)
        assert saved["source_trace_id"] == TRACE_ID and saved["expected_output"] == "Lyon"
        await ok("add_dataset_item", dataset_id=dataset, input={"input": "Capital da França?"}, expected_output="Paris")
        assert (await ok("get_dataset", dataset_id=dataset))["dataset"]["item_count"] == 2

        scored = await ok("score_trace", trace_id=TRACE_ID, name="correto", value=0, comment="é Paris")
        assert scored["source"] == "llm"
        assert (await ok("get_trace", trace_id=TRACE_ID))["scores"][0]["comment"] == "é Paris"

        prompt = await ok("create_prompt_version", name="geo/capital", template="Responda: {{input}}")
        assert prompt["version"] == 1 and "labels" not in prompt
        assert (await ok("get_prompt", name="geo/capital"))["template"] == "Responda: {{input}}"
        chat = await ok(
            "create_prompt_version", name="geo/capital", messages=[{"role": "user", "content": "{{input}}"}]
        )
        assert (chat["version"], chat["type"]) == (2, "chat")

        tried = await ok("run_playground", models=["qwen2.5:0.5b"], message="Capital da França?")
        assert tried["results"][0].get("output") == "Paris", tried

        variant = {"label": "v1", "model": "qwen2.5:0.5b", "prompt_name": "geo/capital", "prompt_version": 1}
        experiment = (await ok(
            "create_experiment", name="capital", dataset_id=dataset, variants=[variant],
            metrics=[{"type": "contains", "params": {"value": "Paris"}}],
        ))["id"]
        deadline = time.monotonic() + 60
        while (found := await ok("get_experiment", experiment_id=experiment))["experiment"]["status"] != "done":
            assert found["experiment"]["status"] != "failed" and time.monotonic() < deadline, found
            await anyio.sleep(0.3)
        assert found["results_total"] == 2
        assert found["results"][0]["output"] == "Paris"
        assert found["experiment"]["variants"][0]["model"]["provider"] == "ollama"
        assert (await ok("list_experiments"))["experiments"][0]["id"] == experiment
        page = await ok("get_experiment", experiment_id=experiment, limit=1)
        assert len(page["results"]) == 1 and page["next_offset"] == 1

        again = await ok("rejudge_experiment", experiment_id=experiment)
        assert again["rejudged_from_experiment_id"] == experiment

    _run(steps, _config(live, write=True))


def test_mistakes_come_back_as_advice(live):
    async def steps(ok, fail):
        base = {"name": "x", "dataset_id": "x", "metrics": [{"type": "contains"}]}
        both = {"label": "a", "model": "m", "template": "t", "prompt_name": "p"}
        assert "either template or prompt_name" in await fail("create_experiment", variants=[both], **base)
        loose = {"label": "a", "model": "m", "prompt_name": "p"}
        assert "needs prompt_version" in await fail("create_experiment", variants=[loose], **base)
        paid = {"label": "a", "model": "gpt-5", "template": "t", "provider": "openai"}
        assert "provider" in await fail("create_experiment", variants=[paid], **base)
        assert "either template or messages" in await fail("create_prompt_version", name="x")
        assert "422" in await fail("run_playground", models=["gpt-5"], message="oi")

    _run(steps, _config(live, write=True))


def test_a_reading_key_cannot_write_even_with_the_write_tools(live):
    async def steps(ok, fail):
        assert "WRITE=1" in await fail("create_dataset", name="nao")

    _run(steps, Config(endpoint=live.endpoint, env_key=live.read_key, write=True))


def test_wrong_key_and_stopped_matrix_say_what_to_do(live):
    wrong = "mx_00000000_" + "a" * 43

    async def refused(ok, fail):
        message = await fail("matrix_status")
        assert "401" in message and "make mcp-key" in message and wrong not in message

    async def stopped(ok, fail):
        assert "make start" in await fail("overview")

    _run(refused, Config(endpoint=live.endpoint, env_key=wrong))
    _run(stopped, Config(endpoint="http://127.0.0.1:1", env_key=wrong))


@pytest.mark.parametrize("write", [False, True])
def test_the_installed_program_over_stdio(live, tmp_path, write):
    """As a client starts it: the program by its path, an almost empty environment and the key in a file."""
    key_file = tmp_path / "mcp.key"
    key_file.touch(mode=0o600)
    key_file.write_text(live.read_key + "\n")
    program = StdioServerParameters(
        command=str(Path(sys.executable).with_name("matrix-mcp")), args=["--write"] if write else [],
        env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin", "MATRIX_ENDPOINT": live.endpoint,
             "MATRIX_API_KEY_FILE": str(key_file)},
        cwd=os.sep,
    )

    async def steps(ok, fail):
        assert (await ok("matrix_status")).get("write_tools", False) is write
        assert (await ok("overview"))["trace_count"] >= 1  # the playground also leaves traces

    _run(steps, program)


def test_the_key_script_against_the_real_admin_command(live, tmp_path):
    """`make mcp-key` twice: each key works through the MCP, and the second revokes the first."""
    compose = tmp_path / "compose"  # `<compose> exec -T api matrix-admin ...`, without the container
    compose.write_text(f'#!/bin/sh\nshift 4\nexec "{SERVER_BIN}/matrix-admin" "$@"\n')
    compose.chmod(0o755)
    path = tmp_path / "mcp.key"
    keys = []
    for extra in ([], ["--write"]):
        done = subprocess.run(
            [sys.executable, str(SERVER_DIR.parent / "scripts/mcp_key.py"), "--compose", str(compose), "--file", str(path),
             *extra],
            check=False, env=live.env, capture_output=True, text=True, timeout=60,
        )
        assert done.returncode == 0 and "aviso" not in done.stderr, done.stderr
        keys.append(path.read_text().strip())

    async def current(ok, fail):
        await ok("overview")
        await ok("create_dataset", name="feito com a chave nova")

    async def revoked(ok, fail):
        assert "401" in await fail("overview")

    _run(current, Config(endpoint=live.endpoint, key_file=path, write=True))
    _run(revoked, Config(endpoint=live.endpoint, env_key=keys[0]))
