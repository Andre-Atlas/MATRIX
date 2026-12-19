"""E2 (AND-57): provenance on online-eval scores, visible not_evaluated and bounded judge jobs."""

from __future__ import annotations

import threading

import pytest
from fake_ollama import DEFAULT_JUDGE_MODEL, serve_fake_ollama
from otlp_payloads import AGENT_TRACE_ID
from sqlalchemy import select, update
from test_online_evals import _create, _drain, _ingest, _scores, env  # noqa: F401  (env is a fixture)

from matrix_server.online_evals import JOB_KIND
from matrix_server.storage.models import Job, OnlineEvalNotEvaluated
from matrix_server.workers import online_handlers, runner
from matrix_server.workers.context import JobContext, JobLost, current_job

GOOD = '{"statements": ["a"], "verdict": 1, "reason": "ok"}'


@pytest.fixture
def fake(env, monkeypatch):  # noqa: F811
    with serve_fake_ollama(monkeypatch) as state:
        state.default_reply = GOOD
        yield state


def _faith(client, auth):
    resp = _create(client, auth, name="faith", metric="faithfulness", params={})
    assert resp.status_code == 201
    return resp.json()


def _stats(client, auth, name="faith"):
    items = client.get("/api/v1/online-evals", headers=auth).json()["items"]
    return next(i for i in items if i["name"] == name)["stats"]


def _records(app):
    with app.state.session_factory() as s:
        return list(s.scalars(select(OnlineEvalNotEvaluated)))


def _api_scores(client, auth):
    resp = client.get(f"/api/v1/traces/{AGENT_TRACE_ID}/scores", headers=auth)
    assert resp.status_code == 200
    return {s["name"]: s for s in resp.json()}


def _trace(client, auth):
    items = client.get("/api/v1/traces", headers=auth).json()["items"]
    return next(t for t in items if t["trace_id"] == AGENT_TRACE_ID)


def test_heuristic_score_is_simulated(env):  # noqa: F811
    app, client, auth = env
    _faith(client, auth)
    _create(client, auth)  # "contains": no judge
    _ingest(client, auth)
    _drain(app)
    scores = _api_scores(client, auth)
    faith, plain = scores["faith"], scores["quality"]
    assert (faith["judge_kind"], faith["judge_model"], faith["simulated"]) == ("heuristic", None, True)
    assert (plain["judge_kind"], plain["judge_model"], plain["simulated"]) == (None, None, False)
    assert _trace(client, auth)["simulated_scores"] == ["faith"]
    stats = _stats(client, auth)
    assert stats == {"scored": 1, "scored_simulated": 1, "not_evaluated": 0, "not_evaluated_rate": 0.0}


def test_llm_score_names_the_model(env, fake):  # noqa: F811
    app, client, auth = env
    _faith(client, auth)
    _ingest(client, auth)
    _drain(app)
    faith = _api_scores(client, auth)["faith"]
    assert (faith["judge_kind"], faith["judge_model"], faith["simulated"]) == ("llm", DEFAULT_JUDGE_MODEL, False)
    assert _trace(client, auth)["simulated_scores"] == []


@pytest.mark.parametrize("source", ["sdk", "llm"])
def test_a_client_cannot_claim_provenance(env, source):  # noqa: F811
    """Provenance is written by the judge only: a client score that claims to be a real (or simulated) LLM
    judgment is stored as a plain score, in the response, in the trace's scores and in the database."""
    app, client, auth = env
    _ingest(client, auth)
    forged = {"judge_kind": "llm", "judge_model": DEFAULT_JUDGE_MODEL, "simulated": True}
    resp = client.post("/api/v1/scores", headers=auth, json={
        "trace_id": AGENT_TRACE_ID, "name": "mine", "value": 1, "source": source, **forged})
    assert resp.status_code == 201, resp.text  # the fields are ignored, not an error
    unclaimed = {"judge_kind": None, "judge_model": None, "simulated": False}
    assert {k: resp.json()[k] for k in forged} == unclaimed
    listed = client.get(f"/api/v1/traces/{AGENT_TRACE_ID}/scores", headers=auth)
    assert listed.status_code == 200
    (mine,) = [sc for sc in listed.json() if sc["name"] == "mine"]
    assert mine["id"] == resp.json()["id"] and {k: mine[k] for k in forged} == unclaimed
    (row,) = [sc for sc in _scores(app) if sc.name == "mine"]
    assert (row.judge_kind, row.judge_model, row.simulated) == (None, None, False)


@pytest.mark.parametrize("reply", ["hostile <not json>", "", '{"statements": []}'])
def test_not_evaluated_is_recorded_and_counted_without_a_score(env, fake, reply):  # noqa: F811
    app, client, auth = env
    fake.default_reply = reply
    ev = _faith(client, auth)
    _ingest(client, auth)
    _drain(app)
    assert _scores(app) == []  # never a numeric 0
    records = [r for r in _records(app) if r.trace_id == AGENT_TRACE_ID]
    assert len(records) == 1
    record = records[0]
    assert record.online_eval_id == ev["id"] and record.reason.startswith(("not evaluated", "no statements"))
    assert (record.judge_kind, record.judge_model, record.simulated) == ("llm", DEFAULT_JUDGE_MODEL, False)
    stats = _stats(client, auth)
    assert stats["scored"] == 0 and stats["not_evaluated"] >= 1 and stats["not_evaluated_rate"] == 1.0


def test_reingestion_does_not_judge_a_not_evaluated_span_again(env, fake):  # noqa: F811
    # J3 (ciclo 5) reverses E2 here: a reingested trace used to make the judge try (and pay) again.
    app, client, auth = env
    fake.default_reply = "garbage"
    _faith(client, auth)
    _ingest(client, auth)
    _drain(app)
    before = len(_records(app))
    calls = len(fake.chats())
    fake.default_reply = GOOD
    _ingest(client, auth)
    _drain(app)
    assert before >= 1 and len(_records(app)) == before
    assert len(fake.chats()) == calls  # no new judge call
    assert _scores(app) == [] and _stats(client, auth)["not_evaluated"] == before


def test_judge_down_is_recorded_after_the_last_attempt(env, fake):  # noqa: F811
    app, client, auth = env
    fake.fail_status = 500
    _faith(client, auth)
    _ingest(client, auth)
    with app.state.session_factory() as s, s.begin():
        s.execute(update(Job).where(Job.kind == JOB_KIND).values(max_attempts=1))
    _drain(app)
    with app.state.session_factory() as s:
        statuses = {j.payload["trace_id"]: j.status for j in s.scalars(select(Job).where(Job.kind == JOB_KIND))}
    assert statuses[AGENT_TRACE_ID] == "failed"  # the only trace with contexts to judge
    assert _scores(app) == []
    assert _stats(client, auth)["not_evaluated"] >= 1


def test_slow_judge_is_bounded_and_recorded(env, fake, monkeypatch):  # noqa: F811
    app, client, auth = env
    fake.delay_s = 60.0  # a reply this late would be scored: the outcome shows the cut (audit T-16)
    monkeypatch.setenv("MATRIX_JUDGE_CELL_TIMEOUT_S", "0.3")
    _faith(client, auth)
    _ingest(client, auth)
    runner.run_once(app.state.session_factory, "w1")
    while runner.run_once(app.state.session_factory, "w1"):
        pass
    assert _scores(app) == []
    assert any("time budget" in r.reason for r in _records(app))


def test_lost_lease_stops_the_online_judge(env, fake):  # noqa: F811
    app, client, auth = env
    _faith(client, auth)
    _ingest(client, auth)
    lost = threading.Event()
    fake.on_chat = lost.set
    with app.state.session_factory() as s:
        job = next(j for j in s.scalars(select(Job).where(Job.kind == JOB_KIND))
                   if j.payload["trace_id"] == AGENT_TRACE_ID)
        token = current_job.set(JobContext(job_id=job.id, worker_id="w", lost=lost))
        try:
            with pytest.raises(JobLost):
                online_handlers.handle_online_eval_score(s, job)
        finally:
            current_job.reset(token)
    assert len(fake.chats()) == 1 and _scores(app) == [] and _records(app) == []
