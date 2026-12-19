"""E3 review (AND-58): a faithfulness cell keeps the sentence-level `details.statements` next to
`details.judge` (capped), and `GET /experiments/{id}` returns them in the shape the web page and the
SDK (`MetricScore.statements`) read: `[{statement, supported, reason}]`."""

from __future__ import annotations

import json

import pytest
from fake_ollama import serve_fake_ollama
from test_experiments import (  # noqa: F401  (db_url and env are fixtures)
    _run,
    _variants,
    db_url,
    env,
)

from matrix_server.evals import runner as eval_runner

FAITH = [{"type": "faithfulness"}]
ONE_VARIANT = {"inline": {"template": "Answer briefly: {{question}}", "type": "text"}}


@pytest.fixture
def fake(env, monkeypatch):  # noqa: F811
    with serve_fake_ollama(monkeypatch) as state:
        yield state


def _score(body):
    return body["results"][0]["scores"]["faithfulness"]


def test_faithfulness_cell_exposes_statements_and_judge(env, fake):  # noqa: F811
    fake.default_reply = '{"statements": ["Paris is the capital."], "verdict": 1, "reason": "in context"}'
    body = _run(env, variants=_variants(prompts=ONE_VARIANT, models=("model-a",)), metrics=FAITH)
    score = _score(body)
    assert score["judge_kind"] == "llm" and score["simulated"] is False
    details = score["details"]
    assert details["judge"] == "llm"
    assert details["statements"] == [{"statement": "Paris is the capital.", "supported": True, "reason": "in context"}]
    assert "statements_total" not in details


def test_statements_are_capped_in_count_and_length(env, fake):  # noqa: F811
    many = [f"statement {i} " + "x" * 5000 for i in range(eval_runner.MAX_STORED_STATEMENTS + 10)]
    fake.default_reply = json.dumps({"statements": many, "verdict": 1, "reason": "r" * 5000})
    body = _run(env, variants=_variants(prompts=ONE_VARIANT, models=("model-a",)), metrics=FAITH)
    details = _score(body)["details"]
    rows = details["statements"]
    assert len(rows) == eval_runner.MAX_STORED_STATEMENTS
    assert details["statements_total"] == eval_runner.MAX_STORED_STATEMENTS + 10
    assert all(len(r["statement"]) <= eval_runner.MAX_STATEMENT_CHARS for r in rows)
    assert all(len(r["reason"]) <= eval_runner.MAX_STATEMENT_CHARS for r in rows)
    assert rows[0]["statement"].startswith("statement 0 ") and rows[0]["supported"] is True
    assert details["judge"] == "llm"


def test_heuristic_judge_keeps_statements_too(env):  # noqa: F811
    body = _run(env, variants=_variants(prompts=ONE_VARIANT, models=("model-a",)), metrics=FAITH)
    details = _score(body)["details"]
    assert details["judge"] == "heuristic"
    assert isinstance(details["statements"], list) and details["statements"], details
