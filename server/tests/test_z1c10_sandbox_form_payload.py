"""The web form "New Sandbox Run" sends bodies the API accepts (audit Z-06). The bodies are the ones checked in
apps/web/src/components/sandboxes/sandboxes.test.tsx; the limits are the edges of the form's number fields."""

from __future__ import annotations

import pytest
from test_sandboxes_api import env  # noqa: F401 - fixture

from matrix_server.sandboxes.inspect_engine import MAX_GENERATE_TOKENS
from matrix_server.sandboxes.runner import INSPECT_SCORERS

SCORERS = {
    "includes": {},
    "match": {},
    "exact": {},
    "regex": {"pattern": "^ok$"},
    "llm_judge": {"rubric": "Accept any case."},
}


def _body(scorer: str, *, max_tokens: int = 256, **policy) -> dict:
    task = {"task_key": "task-1", "prompt": "What is 17 + 25?"}
    if scorer != "regex":
        task["expected_output"] = "42"
    return {
        "name": "sum",
        "runner_backend": "inspect",
        "solver_config": {"tasks": [task], "max_tokens": max_tokens},
        "scorer_config": {"name": scorer, **SCORERS[scorer]},
        "sandbox_policy": {"timeout_seconds": 600, "memory_mb": 2048, "cpus": 2, **policy},
    }


def test_the_form_offers_every_inspect_scorer():
    assert set(SCORERS) == INSPECT_SCORERS


@pytest.mark.parametrize(
    "body",
    [
        *(_body(name) for name in SCORERS),
        _body("includes", max_tokens=1, timeout_seconds=1, memory_mb=512, cpus=1),
        _body("includes", max_tokens=MAX_GENERATE_TOKENS, timeout_seconds=3600, memory_mb=8192, cpus=4),
    ],
)
def test_the_api_accepts_what_the_form_sends(env, monkeypatch, body):  # noqa: F811
    monkeypatch.setenv("MATRIX_SANDBOX_IMAGES", "python:3.12-slim,matrix-sandbox-inspect:0.3.293")
    resp = env["client"].post("/api/v1/sandboxes/runs", headers=env["member_a"], json=body)
    assert resp.status_code == 201, resp.text
    assert resp.json()["status"] == "queued" and resp.json()["simulated"] is False
