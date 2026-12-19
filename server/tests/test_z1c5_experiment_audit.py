"""Z1 of cycle 5 (AND-83): an experiment that fails after calling the judge keeps its `judge.calls` audit row
(written in a side session: the run's own transaction is rolled back)."""

from __future__ import annotations

from sqlalchemy import select
from test_e2_experiments_judge import FAITH, _good_judge, _one_variant, fake  # noqa: F401  (fake is a fixture)
from test_experiments import _create, _drain, _get, db_url, env  # noqa: F401  (db_url and env are fixtures)

from matrix_server.evals import runner as eval_runner
from matrix_server.storage.models import AuditLog


def _audit(env):  # noqa: F811
    with env["client"].app.state.session_factory() as s:
        return list(s.scalars(select(AuditLog).where(AuditLog.action == "judge.calls")))


def test_failed_experiment_keeps_the_judge_audit_row(env, fake, monkeypatch):  # noqa: F811
    _good_judge(fake)

    def broken(*args, **kwargs):
        raise RuntimeError("summary failed")

    monkeypatch.setattr(eval_runner, "summarize", broken)
    resp = _create(env, variants=_one_variant(), metrics=FAITH)
    assert resp.status_code == 201, resp.text
    exp_id = resp.json()["id"]
    _drain(env)
    body = _get(env, exp_id)
    assert body["experiment"]["status"] == "queued"  # waits for its retry; the attempt stored nothing
    assert body["experiment"]["error"] == "internal error: RuntimeError" and body["results"] == []
    (row,) = [r for r in _audit(env) if r.target == f"experiment:{exp_id}"]
    assert row.detail["job_kind"] == "experiment.run" and row.detail["calls"] == len(fake.chats()) > 0


def test_heuristic_experiment_failure_writes_no_audit_row(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(eval_runner, "summarize", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    resp = _create(env, variants=_one_variant(), metrics=FAITH)
    assert resp.status_code == 201
    _drain(env)
    assert _audit(env) == []
