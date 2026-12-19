"""D1 (ciclo 5, AND-78): the online-eval counts are kept by the worker, the job purge loops, the scan list
leaves `findings` unloaded (R-8).

Invariant: after any sequence of jobs, `online_eval_stats` holds what `count_rows()` computes from `scores` and
`online_eval_not_evaluated`.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from fake_ollama import serve_fake_ollama
from sqlalchemy import event, select, update
from test_online_evals import _create, _drain, _ingest, env  # noqa: F401  (env is a fixture)

from matrix_server.cli import admin
from matrix_server.online_evals import JOB_KIND
from matrix_server.storage import job_retention, online_eval_stats
from matrix_server.storage.db import utcnow
from matrix_server.storage.models import Job, OnlineEval, OnlineEvalNotEvaluated, OnlineEvalStats, SafetyScan
from matrix_server.workers import online_handlers

GOOD = '{"statements": ["a"], "verdict": 1, "reason": "ok"}'


@pytest.fixture
def fake(env, monkeypatch):  # noqa: F811
    with serve_fake_ollama(monkeypatch) as state:
        state.default_reply = GOOD
        yield state


def _pid(app) -> str:
    with app.state.session_factory() as s:
        return s.scalars(select(OnlineEval.project_id)).first()


def _kept(app, pid: str) -> dict[str, tuple[int, int, int]]:
    with app.state.session_factory() as s:
        return {
            r.online_eval_id: (r.scored, r.scored_simulated, r.not_evaluated)
            for r in s.scalars(select(OnlineEvalStats).where(OnlineEvalStats.project_id == pid))
            if r.scored or r.scored_simulated or r.not_evaluated
        }


def _from_rows(app, pid: str) -> dict[str, tuple[int, int, int]]:
    with app.state.session_factory() as s:
        return {
            k: (v["scored"], v["scored_simulated"], v["not_evaluated"])
            for k, v in online_eval_stats.count_rows(s, pid).items()
            if v["scored"] or v["scored_simulated"] or v["not_evaluated"]
        }


def _assert_kept(app) -> dict[str, tuple[int, int, int]]:
    pid = _pid(app)
    kept = _kept(app, pid)
    assert kept == _from_rows(app, pid)
    return kept


def test_the_worker_keeps_the_counts_through_not_evaluated_and_replacement(env, fake):  # noqa: F811
    app, client, auth = env
    faith = _create(client, auth, name="faith", metric="faithfulness", params={}).json()["id"]
    plain = _create(client, auth).json()["id"]  # "contains": no judge
    fake.default_reply = "garbage"
    _ingest(client, auth)
    _drain(app)
    kept = _assert_kept(app)
    assert kept[faith][0] == 0 and kept[faith][2] >= 1
    assert kept[plain][0] >= 1 and kept[plain][2] == 0
    fake.default_reply = GOOD
    # J3: a reingested trace does not make the judge try a not-evaluated span again, so the records and their
    # counts stay as they were.
    _ingest(client, auth)
    _drain(app)
    assert _assert_kept(app) == kept
    items = {i["id"]: i["stats"] for i in client.get("/api/v1/online-evals", headers=auth).json()["items"]}
    assert items[faith]["scored"] == kept[faith][0] == 0 and items[faith]["not_evaluated"] == kept[faith][2]
    assert items[faith]["not_evaluated_rate"] == 1.0
    _ingest(client, auth)  # delivered again: nothing counted twice
    _drain(app)
    assert _assert_kept(app) == kept


def test_heuristic_scores_count_as_simulated(env):  # noqa: F811
    app, client, auth = env
    faith = _create(client, auth, name="faith", metric="faithfulness", params={}).json()["id"]
    _ingest(client, auth)
    _drain(app)
    scored, simulated, _ = _assert_kept(app)[faith]
    assert scored >= 1 and simulated == scored


def test_a_failed_job_counts_once_even_if_its_failure_hook_runs_again(env, fake):  # noqa: F811
    app, client, auth = env
    fake.fail_status = 500
    faith = _create(client, auth, name="faith", metric="faithfulness", params={}).json()["id"]
    _ingest(client, auth)
    with app.state.session_factory() as s, s.begin():
        s.execute(update(Job).where(Job.kind == JOB_KIND).values(max_attempts=1))
    _drain(app)
    before = _assert_kept(app)
    assert before[faith][2] >= 1
    with app.state.session_factory() as s:
        failed = list(s.scalars(select(Job).where(Job.kind == JOB_KIND, Job.status == "failed")))
    for job in failed:  # the record exists: updated, not counted again
        online_handlers.record_failed_online_eval(app.state.session_factory, job)
    assert _assert_kept(app) == before


def test_deleting_an_eval_drops_its_counts(env):  # noqa: F811
    app, client, auth = env
    ev = _create(client, auth).json()["id"]
    _ingest(client, auth)
    _drain(app)
    assert ev in _assert_kept(app)
    assert client.delete(f"/api/v1/online-evals/{ev}", headers=auth).status_code == 204
    with app.state.session_factory() as s:
        assert s.get(OnlineEvalStats, ev) is None


def test_bump_adds_deltas_and_recount_repairs_drift(env):  # noqa: F811
    app, client, auth = env
    ev = _create(client, auth).json()["id"]
    pid = _pid(app)
    with app.state.session_factory() as s, s.begin():
        online_eval_stats.bump(s, pid, ev, scored=2, scored_simulated=1)
        online_eval_stats.bump(s, pid, ev, not_evaluated=3)
        online_eval_stats.bump(s, pid, ev, not_evaluated=-1)
        online_eval_stats.bump(s, pid, ev)  # no delta: no statement
    assert _kept(app, pid) == {ev: (2, 1, 2)}
    with app.state.session_factory() as s, s.begin():  # no such rows: the repair zeroes the counts
        assert online_eval_stats.recount(s, pid) == 0
    assert _kept(app, pid) == {}
    stats = client.get("/api/v1/online-evals", headers=auth).json()["items"][0]["stats"]
    assert stats == {"scored": 0, "scored_simulated": 0, "not_evaluated": 0, "not_evaluated_rate": None}


def test_an_eval_deleted_while_its_job_runs_records_nothing(env):  # noqa: F811
    app, client, auth = env
    _create(client, auth)
    pid = _pid(app)
    with app.state.session_factory() as s:
        assert online_handlers._bump(s, pid, "0" * 32, scored=1) is False  # the counter's FK: no such eval
        assert s.scalars(select(OnlineEvalStats)).all() == []


def test_admin_recount_command(env, monkeypatch, capsys):  # noqa: F811
    app, client, auth = env
    ev = _create(client, auth).json()["id"]
    _ingest(client, auth)
    _drain(app)
    pid = _pid(app)
    expected = _kept(app, pid)
    with app.state.session_factory() as s, s.begin():
        s.execute(update(OnlineEvalStats).values(scored=999))
    monkeypatch.setenv("MATRIX_DATABASE_URL", app.state.settings.database_url)
    admin(["recount-online-eval-stats", "--project", pid])
    assert "recounted: 1" in capsys.readouterr().out
    assert _kept(app, pid) == expected and expected[ev][0] >= 1


# --------------------------------------------------------------------------- job purge (D1)


def _job(s, job_id: str, status: str, *, created_days: float, finished_days: float | None) -> None:
    now = utcnow()
    s.add(Job(
        id=job_id, project_id="p1", kind="test.k", payload={}, status=status, attempts=1, max_attempts=3,
        run_after=now + timedelta(days=1), created_at=now - timedelta(days=created_days),
        finished_at=None if finished_days is None else now - timedelta(days=finished_days),
    ))


def test_purge_loops_until_empty_and_stays_bounded(env):  # noqa: F811
    app, _client, _auth = env
    old = job_retention.DONE_RETENTION.days + 1
    with app.state.session_factory() as s, s.begin():
        for i in range(7):
            _job(s, f"d{i}", "done", created_days=old, finished_days=old)
    with app.state.session_factory() as s, s.begin():
        assert job_retention.purge_until_empty(s, limit=2, max_batches=2) == 4  # bounded per call
    with app.state.session_factory() as s, s.begin():
        assert job_retention.purge_until_empty(s, limit=2) == 3  # then drains
        assert job_retention.purge_until_empty(s, limit=2) == 0


def test_purge_goes_by_end_time_like_before(env):  # noqa: F811
    """`finished_at` when set, else `created_at` (the old `coalesce`), per status retention."""
    app, _client, _auth = env
    done, failed = job_retention.DONE_RETENTION.days, job_retention.FAILED_RETENTION.days
    with app.state.session_factory() as s, s.begin():
        _job(s, "done-created-old-finished-new", "done", created_days=done + 5, finished_days=1)
        _job(s, "done-finished-old", "done", created_days=done + 5, finished_days=done + 1)
        _job(s, "cancelled-no-end-old", "cancelled", created_days=done + 1, finished_days=None)
        _job(s, "cancelled-no-end-new", "cancelled", created_days=1, finished_days=None)
        _job(s, "cancelled-ended-new", "cancelled", created_days=done + 5, finished_days=1)
        _job(s, "failed-mid", "failed", created_days=done + 5, finished_days=done + 1)
        _job(s, "failed-no-end-old", "failed", created_days=failed + 1, finished_days=None)
        _job(s, "running-old", "running", created_days=failed + 5, finished_days=None)
    with app.state.session_factory() as s, s.begin():
        assert job_retention.purge_until_empty(s) == 3
    with app.state.session_factory() as s:
        assert set(s.scalars(select(Job.id).where(Job.kind == "test.k"))) == {
            "done-created-old-finished-new", "cancelled-no-end-new", "cancelled-ended-new", "failed-mid",
            "running-old",
        }


# --------------------------------------------------------------------------- R-8


def test_scan_list_counts_findings_without_loading_them(env):  # noqa: F811
    app, client, auth = env
    _create(client, auth)  # to learn the project id
    project_id = _pid(app)
    findings = [{"probe_id": f"p{i}", "passed": True} for i in range(3)]
    with app.state.session_factory() as s, s.begin():
        s.add(SafetyScan(id="scan-list", project_id=project_id, status="passed", simulated=False, total_probes=3,
                         passed_count=3, failed_count=0, categories_summary={}, findings=findings,
                         config={"name": "x", "probe_ids": ["p0", "p1", "p2", "p3"]}))
    statements: list[str] = []

    def record(_conn, _cursor, statement, *_args) -> None:
        statements.append(statement)

    event.listen(app.state.db_engine, "before_cursor_execute", record)
    try:
        resp = client.get("/api/v1/safety/scans", headers=auth)
    finally:
        event.remove(app.state.db_engine, "before_cursor_execute", record)
    assert resp.status_code == 200, resp.text
    scan = next(x for x in resp.json()["scans"] if x["id"] == "scan-list")
    assert scan["progress"] == {"planned": 4, "done": 3}
    assert "findings" not in scan
    listing = [st for st in statements if "FROM safety_scans" in st and "ORDER BY" in st]
    assert listing and all("safety_scans.findings," not in st and "safety_scans.findings \n" not in st
                           for st in listing), listing
    assert all("json_array_length" in st for st in listing)
    detail = client.get("/api/v1/safety/scans/scan-list", headers=auth).json()
    assert detail["progress"] == {"planned": 4, "done": 3} and len(detail["findings"]) == 3


def test_not_evaluated_rows_are_only_written_by_the_handler():
    """Guard for later writers (J3's re-ingestion, for one): the counts stay right only if every write of
    `scores` (online keys) and `online_eval_not_evaluated` goes through `online_eval_stats.bump`."""
    import pathlib
    import re

    import matrix_server

    root = pathlib.Path(matrix_server.__file__).parent
    write = re.compile(r"(?<!class )OnlineEvalNotEvaluated\(|delete\(OnlineEvalNotEvaluated\)|f\"online:\{")
    writers = sorted(str(p.relative_to(root)) for p in root.rglob("*.py") if write.search(p.read_text()))
    assert writers == ["workers/online_handlers.py"], writers
    assert OnlineEvalNotEvaluated.__tablename__ == "online_eval_not_evaluated"
