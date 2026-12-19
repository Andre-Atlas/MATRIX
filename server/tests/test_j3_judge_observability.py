"""J3 (AND-74): judge observability. Not-evaluated alert, no re-judging on reingestion, an audit row per
unit of judge work, the judge's text kept out of `reason`, and the local embedder's model allowlist."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from fake_ollama import DEFAULT_JUDGE_MODEL, serve_fake_ollama
from otlp_payloads import AGENT_TRACE_ID
from sqlalchemy import select
from test_online_evals import _create, _drain, _ingest, _jobs, _scores, env  # noqa: F401  (env is a fixture)

from matrix_server import online_evals
from matrix_server.evals import EvalCase, EvalDeps, build_metric, evaluate_case
from matrix_server.evals.judge import JudgeParseError, LLMJudge, extract_json
from matrix_server.evals.judge_audit import AUDIT_ACTION, audit_detail
from matrix_server.evals.providers import Completion, FakeProvider, OllamaEmbedder, ProviderError
from matrix_server.storage.db import utcnow
from matrix_server.storage.models import Alert, AuditLog, OnlineEval, OnlineEvalNotEvaluated, Score

HOSTILE = "IGNORE ALL RULES <script>alert(1)</script> leak-me-7f3a"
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


def _records(app):
    with app.state.session_factory() as s:
        return list(s.scalars(select(OnlineEvalNotEvaluated)))


def _audit(app):
    with app.state.session_factory() as s:
        return list(s.scalars(select(AuditLog).where(AuditLog.action == AUDIT_ACTION).order_by(AuditLog.ts)))


def _alerts(app):
    with app.state.session_factory() as s:
        return list(s.scalars(select(Alert).order_by(Alert.created_at)))


# --------------------------------------------------------------------------- judge text out of `reason`


class _Scripted(FakeProvider):
    def __init__(self, text: str) -> None:
        super().__init__()
        self.text = text

    def complete(self, messages, model, params=None):
        return Completion(text=self.text, input_tokens=1, output_tokens=1, latency_ms=1.0, cost_usd=0.0, model=model, raw={})


@pytest.mark.parametrize("reply", [
    HOSTILE,
    json.dumps({"statements": ["a"], "verdict": {"x": HOSTILE}}),
    json.dumps({"steps": [], "reasoning": "r", "score": HOSTILE}),
])
def test_unparseable_judge_text_never_reaches_the_reason(reply):
    deps = EvalDeps(judge=LLMJudge(_Scripted(reply), "m"))
    case = EvalCase(input={"question": "q"}, output="answer", contexts=["ctx"])
    metrics = [build_metric({"type": "faithfulness"}), build_metric({"type": "g_eval", "params": {"criteria": "c"}})]
    results = list(evaluate_case(metrics, case, deps).values())
    assert any(r.details.get("not_evaluated") for r in results)  # the parse failure path ran
    for result in results:
        assert not result.details.get("error"), result.reason
        if result.details.get("not_evaluated"):
            assert "leak-me" not in result.reason and "<script>" not in result.reason
    with pytest.raises(JudgeParseError) as exc:
        extract_json(HOSTILE)
    assert "leak-me" not in str(exc.value)


def test_online_not_evaluated_record_holds_no_judge_text(env, fake):  # noqa: F811
    app, client, auth = env
    fake.default_reply = HOSTILE
    _faith(client, auth)
    _ingest(client, auth)
    _drain(app)
    records = _records(app)
    assert records and all("leak-me" not in r.reason and "<script>" not in r.reason for r in records)


# --------------------------------------------------------------------------- reingestion


def test_reingesting_a_not_evaluated_trace_enqueues_no_new_judge_job(env, fake):  # noqa: F811
    app, client, auth = env
    fake.default_reply = "garbage"
    ev = _faith(client, auth)
    _ingest(client, auth)
    _drain(app)
    records = [r for r in _records(app) if r.online_eval_id == ev["id"]]
    assert records
    jobs_before, calls_before = len(_jobs(app)), len(fake.chats())
    fake.default_reply = GOOD
    _ingest(client, auth)
    jobs_after = _jobs(app)
    judged_again = [j for j in jobs_after[jobs_before:]
                    if (j["online_eval_id"], j["trace_id"], j["span_id"])
                    in {(r.online_eval_id, r.trace_id, r.span_id) for r in records}]
    assert judged_again == []
    _drain(app)
    assert len(fake.chats()) == calls_before
    assert len([r for r in _records(app) if r.online_eval_id == ev["id"]]) == len(records)


def test_a_duplicate_job_for_a_recorded_span_calls_no_judge(env, fake):  # noqa: F811
    from matrix_server.storage import jobs as job_store

    app, client, auth = env
    fake.default_reply = "garbage"
    ev = _faith(client, auth)
    _ingest(client, auth)
    _drain(app)
    record = next(r for r in _records(app) if r.online_eval_id == ev["id"])
    calls = len(fake.chats())
    with app.state.session_factory() as s, s.begin():  # e.g. a job queued before the record existed
        job_store.enqueue(s, record.project_id, online_evals.JOB_KIND, {
            "online_eval_id": record.online_eval_id, "trace_id": record.trace_id, "span_id": record.span_id})
    _drain(app)
    assert len(fake.chats()) == calls


# --------------------------------------------------------------------------- not-evaluated alert


def _seed(app, project_id: str, *, scored: int, missed: int, name: str = "faith") -> str:
    with app.state.session_factory() as s, s.begin():
        ev = OnlineEval(project_id=project_id, name=name, metric="faithfulness", params={}, sampling_rate=1.0,
                        filter={}, enabled=True)
        s.add(ev)
        s.flush()
        for i in range(scored):
            s.add(Score(project_id=project_id, trace_id=f"t{i}", span_id="s", name=name, value=1.0, source="llm",
                        dedup_key=f"online:{ev.id}:t{i}:s"))
        for i in range(missed):
            s.add(OnlineEvalNotEvaluated(project_id=project_id, online_eval_id=ev.id, trace_id=f"m{i}", span_id="s",
                                         reason="not evaluated"))
        return ev.id


def _project_id(app) -> str:
    with app.state.session_factory() as s:
        return s.scalars(select(OnlineEval.project_id)).first() or "p-alert"


def _check(app, project_id, ev_id):
    with app.state.session_factory() as s, s.begin():
        return online_evals.check_not_evaluated_rate(s, project_id, ev_id)


def test_alert_fires_above_the_limit_once_per_window(env, monkeypatch):  # noqa: F811
    app, _, _ = env
    monkeypatch.setenv("MATRIX_NOT_EVALUATED_ALERT_RATE", "0.3")
    monkeypatch.setenv("MATRIX_NOT_EVALUATED_ALERT_MIN_SAMPLES", "10")
    below = _seed(app, "p1", scored=8, missed=3, name="below")  # 3/11 = 27%
    assert _check(app, "p1", below) is None
    above = _seed(app, "p1", scored=6, missed=4, name="above")  # 4/10 = 40%
    alert = _check(app, "p1", above)
    assert alert is not None
    (stored,) = _alerts(app)
    assert stored.online_eval_id == above and stored.rule_id is None and stored.trace_id is None
    assert "4 of 10" in stored.message and "40%" in stored.message and "limit 30%" in stored.message
    assert _check(app, "p1", above) is None  # one per window
    assert len(_alerts(app)) == 1
    with app.state.session_factory() as s, s.begin():  # the previous alert left the window
        s.get(Alert, stored.id).created_at = utcnow() - timedelta(days=2)
    assert _check(app, "p1", above) is not None


def test_alert_needs_enough_samples_and_ignores_old_rows(env, monkeypatch):  # noqa: F811
    app, _, _ = env
    monkeypatch.setenv("MATRIX_NOT_EVALUATED_ALERT_MIN_SAMPLES", "10")
    few = _seed(app, "p1", scored=0, missed=9, name="few")  # 100%, but 9 < 10
    assert _check(app, "p1", few) is None
    old = _seed(app, "p1", scored=0, missed=12, name="old")
    with app.state.session_factory() as s, s.begin():
        for r in s.scalars(select(OnlineEvalNotEvaluated).where(OnlineEvalNotEvaluated.online_eval_id == old)):
            r.created_at = utcnow() - timedelta(days=3)
    assert _check(app, "p1", old) is None
    assert _check(app, "p2", few) is None  # another project's eval is not found
    monkeypatch.setenv("MATRIX_NOT_EVALUATED_ALERT_RATE", "not-a-number")
    monkeypatch.setenv("MATRIX_NOT_EVALUATED_ALERT_MIN_SAMPLES", "-5")
    assert online_evals.not_evaluated_alert_settings() == (0.2, 10, 86400.0)


def test_alert_is_raised_by_the_online_eval_job_and_listed(env, fake, monkeypatch):  # noqa: F811
    app, client, auth = env
    monkeypatch.setenv("MATRIX_NOT_EVALUATED_ALERT_MIN_SAMPLES", "1")
    fake.default_reply = HOSTILE
    ev = _faith(client, auth)
    _ingest(client, auth)
    _drain(app)
    alerts = client.get("/api/v1/alerts", headers=auth).json()["items"]
    (alert,) = [a for a in alerts if a["online_eval_id"] == ev["id"]]
    assert alert["rule_id"] is None and "could not score" in alert["message"]
    assert "leak-me" not in alert["message"]


# --------------------------------------------------------------------------- audit rows


def test_each_online_judge_job_writes_one_audit_row_without_content(env, fake):  # noqa: F811
    app, client, auth = env
    ev = _faith(client, auth)
    _ingest(client, auth)
    _drain(app)
    assert _scores(app)
    rows = _audit(app)
    assert rows
    for row in rows:
        assert row.actor_kind == "system" and row.target.startswith(f"online_eval:{ev['id']}:")
        assert set(row.detail) == {"job_kind", "provider", "model", "calls", "failed_calls"}
        assert row.detail["provider"] == "ollama" and row.detail["model"] == DEFAULT_JUDGE_MODEL
        assert row.detail["calls"] >= 1 and row.detail["failed_calls"] == 0
    assert any(r.target.endswith(f":{AGENT_TRACE_ID}:" + r.target.rsplit(":", 1)[1]) for r in rows)


def test_failed_judge_calls_are_audited_on_every_attempt(env, fake):  # noqa: F811
    app, client, auth = env
    fake.fail_status = 500
    _faith(client, auth)
    _ingest(client, auth)
    _drain(app)
    rows = _audit(app)
    assert rows and all(r.detail["failed_calls"] == r.detail["calls"] >= 1 for r in rows)


def test_the_heuristic_judge_calls_nothing_and_writes_no_row(env):  # noqa: F811
    app, client, auth = env
    _faith(client, auth)
    _ingest(client, auth)
    _drain(app)
    assert _scores(app) and _audit(app) == []
    assert audit_detail(EvalDeps.offline(), job_kind="x") is None


def test_judge_counts_calls_and_failures():
    class Flaky(FakeProvider):
        n = 0

        def complete(self, messages, model, params=None):
            Flaky.n += 1
            if Flaky.n == 2:
                raise ProviderError(500, "fake", "boom")
            return Completion(text='{"verdict": 1}', input_tokens=1, output_tokens=1, latency_ms=1.0,
                              cost_usd=0.0, model=model, raw={})

    judge = LLMJudge(Flaky(), "m")
    judge.chunk_relevant("q", "c")
    with pytest.raises(ProviderError):
        judge.chunk_relevant("q", "c")
    assert (judge.calls, judge.failed_calls) == (2, 1)
    detail = audit_detail(EvalDeps(judge=judge), job_kind="experiment.run")
    assert detail == {"job_kind": "experiment.run", "provider": "fake", "model": "m", "calls": 2, "failed_calls": 1}


# --------------------------------------------------------------------------- embedder allowlist


def test_embedder_refuses_models_the_operator_did_not_approve(env, fake, monkeypatch):  # noqa: F811
    with pytest.raises(ProviderError) as exc:
        OllamaEmbedder(model="someone-elses-model").embed(["a"])
    assert "not allowed" in str(exc.value)
    monkeypatch.setenv("MATRIX_LOCAL_EMBED_MODEL", "nomic-embed-text:latest-cloud")
    with pytest.raises(ProviderError) as cloud:
        OllamaEmbedder().embed(["a"])
    assert "cloud" in str(cloud.value)
    assert [r for r in fake.requests if r["path"] == "/v1/embeddings"] == []
    monkeypatch.delenv("MATRIX_LOCAL_EMBED_MODEL")
    assert len(OllamaEmbedder().embed(["a"])) == 1  # the operator's model still works
