"""D2 (ciclo 11, AND-140): drift monitors, from the schedule to the alert, on SQLite and PostgreSQL.

A planted drift alerts once, its end is recorded and a second one alerts again; two workers never run a monitor twice; a
deleted or disabled monitor stops; missed runs are not made up for; too little data, a failed run or a silent local model
change no state."""

from __future__ import annotations

import json
import threading
import uuid
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
import sqlalchemy as sa
from fake_ollama import clear_local_env
from fastapi.testclient import TestClient
from migration_helpers import PG_URL, private_pg_schema
from rbac_helpers import api_key_headers, project_with_roles
from sqlalchemy import func, select

from matrix_server import projects as project_ops
from matrix_server import rule_webhooks
from matrix_server.app import create_app
from matrix_server.config import Settings
from matrix_server.domain.spans import Span, SpanKind
from matrix_server.drift import embedding, monitors
from matrix_server.drift.engine import compare
from matrix_server.drift.table import Table
from matrix_server.storage import jobs
from matrix_server.storage.db import utcnow
from matrix_server.storage.models import (
    Alert,
    AuditLog,
    Dataset,
    DriftMonitor,
    DriftMonitorEvent,
    DriftReport,
    Job,
    Rule,
    RuleWebhookDelivery,
)
from matrix_server.vectors.projection import EngineUnavailable
from matrix_server.workers import drift_handlers, online_handlers, run_handlers, runner

runner.load_handler_modules()

URL = "/api/v1/drift/monitors"
REPORTS = "/api/v1/drift/reports"
T0 = datetime(2026, 12, 1, tzinfo=UTC)
WEBHOOK = {"url": "http://127.0.0.1:9099/hook", "secret_ref": "MATRIX_RULE_SECRET_TEST"}


class Env:
    def __init__(self, url: str) -> None:
        self.app = create_app(Settings(database_url=url, span_store="memory"))
        self.client = TestClient(self.app)
        self.factory = self.app.state.session_factory
        self.project_id, self.roles = project_with_roles(self.factory, "one")
        self.other_id, self.other = project_with_roles(self.factory, "two")
        self.admin, self.viewer = self.roles["admin"], self.roles["viewer"]
        self.spans = self.app.state.span_store
        online_handlers.set_span_store(self.spans)

    def call(self, method: str, url: str, status: int, headers=None, **body):
        r = self.client.request(method, url, headers=headers or self.admin, json=body or None)
        assert r.status_code == status, r.text
        return r.json() if r.content else None

    def traces(self, start: datetime, latency: float, n: int = 60, text: str = "qual o prazo do pedido", seed: int = 1) -> None:
        rng = np.random.default_rng(seed)
        self.spans.insert([
            Span(span_id="a" * 16, trace_id=uuid.uuid4().hex, name="chat", kind=SpanKind.LLM, status="ok", model="m",
                 project_id=self.project_id, start_time=start + timedelta(seconds=i),
                 end_time=start + timedelta(seconds=i, milliseconds=float(ms)), input=f"{text} {i}", output="ok")
            for i, ms in enumerate(rng.gamma(20, latency / 20, n))
        ])

    def rule(self, monitor_id: str, min_share: float | None = None, actions=("alert",), name="r", **extra) -> dict:
        drift = {"monitor_id": monitor_id} | ({} if min_share is None else {"min_share": min_share})
        return self.call("POST", "/api/v1/rules", 201, name=name, condition={"drift": drift}, actions=list(actions), **extra)

    def make_due(self) -> None:
        with self.factory() as s, s.begin():
            s.execute(sa.update(Job).where(Job.kind == monitors.TICK_JOB, Job.status == "queued")
                      .values(run_after=utcnow() - timedelta(seconds=5)))

    def tick(self) -> bool:
        """Make the queued runs due and do one."""
        self.make_due()
        return runner.run_once(self.factory, "w", kinds=[monitors.TICK_JOB])

    def get(self, monitor_id: str) -> dict:
        return self.call("GET", f"{URL}/{monitor_id}", 200, self.viewer)

    def alerts(self) -> list[dict]:
        return self.call("GET", "/api/v1/alerts", 200, self.viewer)["items"]

    def count(self, model, *where) -> int:
        with self.factory() as s:
            return s.scalar(select(func.count()).select_from(model).where(*where))


@pytest.fixture(params=["sqlite", "postgres"])
def env(request, tmp_path, monkeypatch):
    if request.param == "postgres" and not PG_URL:
        pytest.skip("MATRIX_TEST_DATABASE_URL not set")
    clear_local_env(monkeypatch)
    schema = private_pg_schema("d2c11") if request.param == "postgres" else nullcontext(f"sqlite:///{tmp_path}/d.db")
    with schema as url:
        e = Env(url)
        try:
            yield e
        finally:
            online_handlers.set_span_store(None)
            e.app.state.db_engine.dispose()


def _config(**more) -> dict:
    """The day of T0 against the last hour, latency only."""
    return {
        "reference": {"type": "traces", "window": {"from": T0.isoformat(), "to": (T0 + timedelta(days=1)).isoformat()}},
        "current": {"type": "traces", "window": {"last_minutes": 60}}, "columns": ["latency_ms"], **more,
    }


@pytest.fixture
def monitor(env):
    """A monitor on the latency, with the reference in place."""
    env.traces(T0, 200)
    return env.call("POST", URL, 201, name="latência", config=_config(), every_minutes=60)


def _now_traces(env, latency: float, **kw) -> None:
    """Only these traces in the current window."""
    with env.spans._lock:
        spans = env.spans._data[env.project_id]
        for trace in [t for t, s in spans.items() if next(iter(s.values())).start_time > T0 + timedelta(days=2)]:
            del spans[trace]
    env.traces(utcnow() - timedelta(minutes=10), latency, **kw)


# --- the state and the alerts ---------------------------------------------------------------------


def test_drift_alerts_once_recovers_and_alerts_again(env, monitor):
    rule = env.rule(monitor["id"])
    assert (monitor["state"], monitor["last_report"], monitor["enabled"]) == (None, None, True)
    _now_traces(env, 200, seed=2)
    assert env.tick()
    seen = env.get(monitor["id"])
    assert seen["state"] == "normal" and seen["last_report"]["summary"]["share"] == 0
    assert seen["events"] == [] and env.alerts() == []  # the first normal run is not a recovery

    _now_traces(env, 900)
    for _ in range(3):  # a drift that lasts
        assert env.tick()
    (alert,) = env.alerts()
    first = env.get(monitor["id"])
    assert first["state"] == "drift" and first["last_report"]["summary"]["drifted_columns"] == ["latency_ms"]
    assert (alert["rule_id"], alert["drift_monitor_id"], alert["trace_id"], alert["resolved_at"]) == (
        rule["id"], monitor["id"], None, None)
    assert "latência" in alert["message"] and "1 of 1 columns drifted (100%): latency_ms" in alert["message"]
    report = env.call("GET", f"{REPORTS}/{alert['drift_report_id']}", 200, env.viewer)
    assert report["monitor_id"] == monitor["id"] and report["columns"][0]["verdict"] == "drift"
    assert report["id"] != first["last_report"]["id"]  # the run that started it, not the last one

    _now_traces(env, 200, seed=3)
    assert env.tick() and env.tick()
    (alert,) = env.alerts()
    assert alert["resolved_at"] is not None
    assert env.get(monitor["id"])["state"] == "normal"

    _now_traces(env, 900, seed=4)
    assert env.tick()
    assert [a["resolved_at"] is None for a in env.alerts()] == [True, False]
    events = env.get(monitor["id"])["events"]
    assert [e["kind"] for e in events if e["rule_id"] == rule["id"]] == ["drift", "recovered", "drift"]
    assert [e["kind"] for e in events if e["rule_id"] is None] == ["drift", "recovered", "drift"]


def test_each_rule_has_its_own_share(env):
    env.traces(T0, 200)
    config = _config(columns=["latency_ms", "output_tokens", "cost_usd", "status"])
    monitor = env.call("POST", URL, 201, config=config, every_minutes=15)
    any_, half = env.rule(monitor["id"], name="any"), env.rule(monitor["id"], 0.6, name="most")
    _now_traces(env, 900)
    assert env.tick()
    share = env.get(monitor["id"])["last_report"]["summary"]["share"]
    assert 0 < share < 0.6
    assert [a["rule_id"] for a in env.alerts()] == [any_["id"]]
    # A rule added while the drift lasts fires at the next run; the one over its limit does not.
    late = env.rule(monitor["id"], share, name="late")
    assert env.tick()
    assert [a["rule_id"] for a in env.alerts()] == [late["id"], any_["id"]]
    assert env.count(DriftMonitorEvent, DriftMonitorEvent.rule_id == half["id"]) == 0


def test_too_little_data_or_a_failed_run_changes_nothing(env, monitor, monkeypatch):
    env.rule(monitor["id"])
    _now_traces(env, 900)
    assert env.tick()
    _now_traces(env, 200, n=3)  # no verdict: not a recovery
    assert env.tick()
    seen = env.get(monitor["id"])
    assert seen["state"] == "drift" and seen["last_report"]["summary"]["verdict"] == "insufficient_data"
    monkeypatch.setattr(drift_handlers, "run_config", lambda *a: 1 / 0)
    for _ in range(monitors.TICK_ATTEMPTS):
        assert env.tick()
    seen = env.get(monitor["id"])
    assert (seen["state"], seen["last_report"]["status"]) == ("drift", "failed")
    assert "ZeroDivisionError" not in seen["last_report"]["error"] and seen["next_run_at"] is not None
    monkeypatch.undo()
    _now_traces(env, 900, seed=5)
    assert env.tick()
    assert len(env.alerts()) == 1 and env.alerts()[0]["resolved_at"] is None


def test_a_drifted_column_without_data_is_not_a_recovery(env):
    """The other column was fine, so the run had a verdict, "recovered", and the same drift alerted again later."""
    def now(model: str | None, unknown: int = 0) -> None:
        _now_traces(env, 200, seed=2)
        with env.spans._lock:
            spans = [next(iter(s.values())) for s in env.spans._data[env.project_id].values()]
            for i, span in enumerate(s for s in spans if s.start_time > T0 + timedelta(days=2)):
                span.model = None if i < unknown else model

    env.traces(T0, 200)
    monitor = env.call("POST", URL, 201, config=_config(columns=["latency_ms", "model"]), every_minutes=60)
    env.rule(monitor["id"])
    now("other")
    assert env.tick()
    assert env.get(monitor["id"])["last_report"]["summary"]["drifted_columns"] == ["model"]

    now("other", unknown=57)  # nearly no trace says its model: nothing shows that the drift is over
    assert env.tick()
    seen = env.get(monitor["id"])
    summary = seen["last_report"]["summary"]
    assert (summary["share"], summary["insufficient_data"]) == (0, 1)
    assert seen["state"] == "drift" and env.alerts()[0]["resolved_at"] is None

    now("m")
    assert env.tick()
    assert env.get(monitor["id"])["state"] == "normal" and env.alerts()[0]["resolved_at"] is not None


def test_a_source_that_is_gone_fails_the_report_and_not_the_monitor(env):
    ds = env.call("POST", "/api/v1/datasets", 201, env.roles["member"], name="d")["id"]
    golden = {"type": "golden_dataset", "ref": ds}
    monitor = env.call("POST", URL, 201, config={"reference": golden, "current": golden}, every_minutes=60)
    with env.factory() as s, s.begin():
        s.execute(sa.delete(Dataset))
    assert env.tick()
    seen = env.get(monitor["id"])
    assert seen["last_report"]["status"] == "failed" and "dataset not found" in seen["last_report"]["error"]
    assert seen["next_run_at"] is not None and seen["state"] is None
    assert env.count(Job, Job.kind == monitors.TICK_JOB, Job.status == "failed") == 0


def test_webhook_of_a_drift_rule(env, monitor, monkeypatch):
    rule = env.rule(monitor["id"], actions=("webhook",), webhook=WEBHOOK)
    _now_traces(env, 900)
    assert env.tick() and env.tick()
    (row,) = env.call("GET", f"/api/v1/rules/{rule['id']}/deliveries", 200, env.viewer)["items"]
    assert row["trace_id"] is None and row["drift_report_id"] and row["status"] == "queued"
    assert env.alerts() == []
    with env.factory() as s:
        delivery = s.get(RuleWebhookDelivery, row["id"])
        fields = {"delivery_id": delivery.id, "project_id": "p", "rule_id": "r", "rule_name": "n", "trace_id": None,
                      "reason": delivery.reason, "fired_at": delivery.created_at, "web_origin": "http://localhost:3000",
                      "drift_report_id": delivery.drift_report_id}
    link = f"http://localhost:3000/drift/{row['drift_report_id']}"
    generic = rule_webhooks.build_payload("generic", **fields)
    assert (generic["trace_id"], generic["drift_report_id"], generic["link"]) == (None, row["drift_report_id"], link)
    assert link in json.dumps(rule_webhooks.build_payload("slack", **fields))
    pager = rule_webhooks.build_payload("pagerduty", **fields)
    assert pager["dedup_key"] == f"matrix-r-{row['drift_report_id']}" and pager["links"][0]["href"] == link


# --- the schedule ---------------------------------------------------------------------------------


def _open_ticks(env) -> int:
    return env.count(Job, Job.kind == monitors.TICK_JOB, Job.status.in_(jobs.OPEN_STATUSES))


def test_missed_runs_are_not_made_up_for(env, monitor):
    _now_traces(env, 200, seed=2)
    with env.factory() as s, s.begin():  # asleep for two days
        s.execute(sa.update(Job).values(run_after=utcnow() - timedelta(days=2)))
    assert runner.run_once(env.factory, "w") and not runner.run_once(env.factory, "w")
    assert env.count(DriftReport) == 1 and _open_ticks(env) == 1
    due = datetime.fromisoformat(env.get(monitor["id"])["next_run_at"])
    assert timedelta(minutes=58) < due - utcnow() <= timedelta(minutes=61)


def test_two_workers_run_a_monitor_once(env, monitor):
    env.rule(monitor["id"])
    _now_traces(env, 900)
    env.make_due()
    barrier = threading.Barrier(2)

    def work(name: str) -> None:
        barrier.wait()
        runner.run_once(env.factory, name, kinds=[monitors.TICK_JOB])

    threads = [threading.Thread(target=work, args=(f"w{i}",)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert env.count(DriftReport) == 1 and len(env.alerts()) == 1 and _open_ticks(env) == 1


def test_a_second_tick_of_the_same_monitor_does_nothing(env, monitor):
    _now_traces(env, 200, seed=2)
    with env.factory() as s, s.begin():
        stray = jobs.enqueue(s, env.project_id, monitors.TICK_JOB, {"monitor_id": monitor["id"]}).id
    while env.tick():
        with env.factory() as s:
            if s.get(Job, stray).status == "done":
                break
    assert env.count(DriftReport, DriftReport.id == stray) == 0
    assert _open_ticks(env) == 1


def test_a_run_whose_lease_was_lost_leaves_no_trace(env, monitor, monkeypatch):
    env.rule(monitor["id"])
    _now_traces(env, 900)
    real = monitors.finish_run

    def stolen(session, job, *args, **kwargs):
        with env.factory() as s, s.begin():  # another worker claims the job just before this one ends
            s.execute(sa.update(Job).where(Job.id == job.id).values(locked_by="other", attempts=Job.attempts + 1))
        real(session, job, *args, **kwargs)

    monkeypatch.setattr(monitors, "finish_run", stolen)
    assert env.tick()
    assert env.alerts() == [] and env.count(DriftMonitorEvent) == 0 and _open_ticks(env) == 1
    assert env.get(monitor["id"])["last_report"] is None


def test_deleted_monitor_stops_and_its_rules_are_turned_off(env, monitor):
    rule, other = env.rule(monitor["id"]), None
    keep = env.call("POST", URL, 201, name="k", config=_config(), every_minutes=60)
    other = env.rule(keep["id"], name="other")
    _now_traces(env, 900)
    assert env.tick() and env.tick()
    assert len(env.alerts()) == 2
    env.call("DELETE", f"{URL}/{monitor['id']}", 204)
    env.call("GET", f"{URL}/{monitor['id']}", 404, env.viewer)
    assert _open_ticks(env) == 1  # the other monitor's
    assert env.count(DriftReport, DriftReport.monitor_id == monitor["id"]) == 0
    assert sorted((a["drift_monitor_id"] or "", a["drift_report_id"] is None) for a in env.alerts()) == [
        ("", True), (keep["id"], False)]
    rules = {r["id"]: r["enabled"] for r in env.call("GET", "/api/v1/rules", 200)["items"]}
    assert rules == {rule["id"]: False, other["id"]: True}


def test_monitor_deleted_during_its_run(env, monitor, monkeypatch):
    env.rule(monitor["id"])
    _now_traces(env, 900)
    real = drift_handlers.run_config

    def slow(*args):
        out = real(*args)
        env.call("DELETE", f"{URL}/{monitor['id']}", 204)
        return out

    monkeypatch.setattr(drift_handlers, "run_config", slow)
    assert env.tick() and not env.tick()
    assert env.alerts() == [] and env.count(DriftReport) == 0 and _open_ticks(env) == 0


def test_worker_that_wakes_up_after_its_run_was_settled(env, monitor, monkeypatch):
    """The computer slept past the lease on the last attempt: the report another worker closed stays closed."""
    _now_traces(env, 200, seed=2)
    real = drift_handlers._open_report

    def asleep(session, job, *args):
        past = utcnow() - timedelta(hours=1)
        with env.factory() as s, s.begin():
            s.execute(sa.update(Job).where(Job.id == job.id).values(
                attempts=job.max_attempts, locked_at=past, lease_expires_at=past + timedelta(seconds=1)))
        job.attempts = job.max_attempts
        monkeypatch.setattr(drift_handlers, "_open_report", real)
        runner.run_once(env.factory, "awake", kinds=["none"])
        real(session, job, *args)

    monkeypatch.setattr(drift_handlers, "_open_report", asleep)
    assert env.tick()
    assert env.count(DriftReport, DriftReport.status == "running") == 0
    assert env.count(Job, Job.kind == monitors.TICK_JOB, Job.status == "failed") == 1 and _open_ticks(env) == 1


def test_cancelled_between_two_attempts_closes_the_report(env, monitor, monkeypatch):
    _now_traces(env, 200, seed=2)
    monkeypatch.setattr(drift_handlers, "run_config", lambda *a: 1 / 0)
    assert env.tick()
    assert env.count(DriftReport, DriftReport.status == "queued") == 1
    env.call("PATCH", f"{URL}/{monitor['id']}", 200, enabled=False)
    (report,) = env.call("GET", f"{REPORTS}?monitor_id={monitor['id']}", 200)["items"]
    assert (report["status"], report["error"]) == ("failed", monitors.STOPPED_MESSAGE)


def test_config_changed_during_a_run_does_not_judge_the_new_one(env, monitor, monkeypatch):
    env.rule(monitor["id"])
    _now_traces(env, 900)
    real = drift_handlers.run_config

    def slow(*args):
        out = real(*args)
        env.call("PATCH", f"{URL}/{monitor['id']}", 200, config=_config(alpha=0.01))
        return out

    monkeypatch.setattr(drift_handlers, "run_config", slow)
    assert env.tick()
    monkeypatch.undo()
    seen = env.get(monitor["id"])
    assert seen["state"] is None and env.alerts() == [] and _open_ticks(env) == 1
    # The new one runs at once, not an interval later.
    assert runner.run_once(env.factory, "w", kinds=[monitors.TICK_JOB]) and len(env.alerts()) == 1


def test_turning_off_and_on_and_changing_the_interval(env, monitor):
    _now_traces(env, 200, seed=2)
    assert env.tick()
    off = env.call("PATCH", f"{URL}/{monitor['id']}", 200, enabled=False)
    assert (off["enabled"], off["next_run_at"]) == (False, None) and _open_ticks(env) == 0
    assert not env.tick()
    # Off, a change of settings queues nothing.
    env.call("PATCH", f"{URL}/{monitor['id']}", 200, every_minutes=30)
    assert _open_ticks(env) == 0
    on = env.call("PATCH", f"{URL}/{monitor['id']}", 200, enabled=True)
    assert datetime.fromisoformat(on["next_run_at"]) <= utcnow() + timedelta(seconds=5)
    assert runner.run_once(env.factory, "w", kinds=[monitors.TICK_JOB])
    later = env.call("PATCH", f"{URL}/{monitor['id']}", 200, every_minutes=600, name="novo")
    due = datetime.fromisoformat(later["next_run_at"]) - utcnow()
    assert timedelta(minutes=595) < due < timedelta(minutes=601) and later["name"] == "novo"
    assert _open_ticks(env) == 1


def test_lost_schedule_is_armed_again(env, monitor):
    with env.factory() as s, s.begin():
        s.execute(sa.delete(Job))
        s.add(DriftMonitor(project_id=env.project_id, name="off", config=_config(), every_minutes=60, enabled=False))
    assert monitors.rearm_lost(env.factory) == 1 and monitors.rearm_lost(env.factory) == 0
    assert _open_ticks(env) == 1
    with env.factory() as s, s.begin():
        s.execute(sa.delete(Job))
        run_handlers.service.ensure_reaper_scheduled(s)
    assert runner.run_once(env.factory, "w", kinds=[run_handlers.service.REAPER_KIND])
    assert _open_ticks(env) == 1


def test_old_reports_are_pruned(env, monitor, monkeypatch):
    monkeypatch.setattr(monitors, "REPORTS_KEPT", 2)
    env.rule(monitor["id"])
    _now_traces(env, 900)
    for _ in range(5):
        assert env.tick()
    alerted = env.alerts()[0]["drift_report_id"]
    kept = env.call("GET", f"{REPORTS}?monitor_id={monitor['id']}", 200, env.viewer)
    assert kept["total"] == 3 and kept["items"][-1]["id"] == alerted  # the newest two and the one the alert links to
    with env.factory() as s, s.begin():
        s.execute(sa.update(DriftReport).where(DriftReport.id == alerted)
                  .values(created_at=utcnow() - monitors.ALERTED_REPORT_RETENTION - timedelta(days=1)))
    assert env.tick()
    assert env.count(DriftReport) == 2 and env.alerts()[0]["drift_report_id"] is None


# --- the API --------------------------------------------------------------------------------------


def test_roles_isolation_and_lists(env, monitor):
    body = {"config": _config(), "every_minutes": 60}
    for headers in (env.roles["member"], env.viewer, api_key_headers(env.factory, env.project_id)):
        env.call("POST", URL, 403, headers, **body)
        env.call("PATCH", f"{URL}/{monitor['id']}", 403, headers, enabled=False)
        env.call("DELETE", f"{URL}/{monitor['id']}", 403, headers)
    assert [m["id"] for m in env.call("GET", URL, 200, env.viewer)["items"]] == [monitor["id"]]
    for method, more in (("GET", {}), ("PATCH", {"enabled": False}), ("DELETE", {})):
        env.call(method, f"{URL}/{monitor['id']}", 404, env.other["admin"], **more)
    env.call("GET", f"{URL}/a%00b", 404)
    assert env.call("GET", URL, 200, env.other["viewer"])["items"] == []
    _now_traces(env, 200, seed=2)
    assert env.tick()
    # The list of reports keeps to the ones people asked for.
    assert env.call("GET", REPORTS, 200, env.viewer)["total"] == 0
    assert env.call("GET", f"{REPORTS}?monitor_id={monitor['id']}", 200, env.viewer)["total"] == 1
    assert env.call("GET", f"{REPORTS}?monitor_id={monitor['id']}", 200, env.other["viewer"])["total"] == 0


@pytest.mark.parametrize("change", [
    {"every_minutes": 14}, {"every_minutes": 10_081}, {"surprise": 1}, {"name": "a\x00b"},
    {"config": {**_config(), "current": {"type": "traces", "window": {"last_minutes": 5}}}},
    {"config": {**_config(), "current": {"type": "traces", "window": {"from": T0.isoformat()}}}},  # it would grow
    {"config": {**_config(), "reference": {"type": "golden_dataset", "ref": "nope"}}},
])
def test_invalid_monitors(env, monitor, change):
    status = 404 if "nope" in json.dumps(change) else 422
    env.call("POST", URL, status, **{"config": _config(), "every_minutes": 60, **change})
    env.call("PATCH", f"{URL}/{monitor['id']}", status, **change)
    env.call("PATCH", f"{URL}/{monitor['id']}", 422, name=None)
    assert env.get(monitor["id"])["config"] == monitor["config"]


def test_limit_of_monitors(env, monitor, monkeypatch):
    monkeypatch.setattr(monitors, "MAX_MONITORS_PER_PROJECT", 1)
    env.call("POST", URL, 409, config=_config(), every_minutes=60)


@pytest.mark.parametrize(("condition", "actions", "text"), [
    ({"drift": {"monitor_id": "nope"}}, ["alert"], "does not exist"),
    ({"drift": {"monitor_id": "a\x00"}}, ["alert"], "does not exist"),
    ({"drift": {"monitor_id": "M", "min_share": 1.1}}, ["alert"], "between 0 and 1"),
    ({"drift": {"monitor_id": "M", "extra": 1}}, ["alert"], "monitor_id, min_share"),
    ({"drift": {"monitor_id": "M"}, "status": "error"}, ["alert"], "cannot be combined"),
    ({"drift": {"monitor_id": "M"}}, ["alert", "annotate"], "no trace"),
])
def test_invalid_drift_rules(env, monitor, condition, actions, text):
    if condition["drift"]["monitor_id"] == "M":
        condition = {**condition, "drift": {**condition["drift"], "monitor_id": monitor["id"]}}
    r = env.call("POST", "/api/v1/rules", 422, name="r", condition=condition, actions=actions)
    assert text in r["detail"]


def test_rule_on_a_monitor_of_another_project(env, monitor):
    env.call("POST", "/api/v1/rules", 422, env.other["admin"], name="r", actions=["alert"],
             condition={"drift": {"monitor_id": monitor["id"]}})


@pytest.mark.parametrize("env", ["postgres"], indirect=True)  # row locks
def test_deleting_the_project_while_other_jobs_finish_does_not_deadlock(env):
    """A handler writes its rows first and its job row last: `delete_project` must not hold the job and wait for them."""
    with env.factory() as s, s.begin():
        s.add(Alert(id="a1", project_id=env.project_id, message="m"))
        job = jobs.enqueue(s, env.project_id, "online_eval.score", {}).id
    handler = env.factory()
    handler.execute(sa.update(Alert).values(message="n"))
    failed: list[Exception] = []

    def delete_project() -> None:
        try:
            with env.factory() as s, s.begin():
                project_ops.delete_project(s, env.project_id)
        except Exception as exc:  # noqa: BLE001 - asserted below
            failed.append(exc)

    thread = threading.Thread(target=delete_project)
    thread.start()
    thread.join(0.5)  # now it waits for the alert
    assert thread.is_alive()
    handler.execute(sa.text("SET LOCAL lock_timeout = '3s'"))
    handler.execute(sa.update(Job).where(Job.id == job).values(status="done"))
    handler.commit()
    handler.close()
    thread.join(20)
    assert failed == [] and env.count(Alert) == 0


def test_deleting_the_project_takes_everything(env, monitor):
    env.rule(monitor["id"])
    _now_traces(env, 900)
    assert env.tick()
    with env.factory() as s, s.begin():
        project_ops.delete_project(s, env.project_id)
    for model in (DriftMonitor, DriftMonitorEvent, DriftReport, Alert, Rule):
        assert env.count(model) == 0
    assert env.count(Job, Job.kind == monitors.TICK_JOB) == 0


# --- embeddings -----------------------------------------------------------------------------------


def _topic_vectors(texts: list[str], **_) -> list[list[float]]:
    """Texts about "gato" point one way and the others another, with a little noise of their own."""
    rng = np.random.default_rng(len(texts))
    base = np.array([[0.0, 1.0] if "gato" in t else [1.0, 0.0] for t in texts])
    return np.hstack([base, rng.normal(0, 0.05, (len(texts), 6))]).tolist()


def test_embedding_drift_of_a_text_monitor(env, monkeypatch):
    # Same length and vocabulary shape on both sides, so only the meaning changes. "oov" would notice the new word.
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", "http://127.0.0.1:11434")
    monkeypatch.setattr(drift_handlers, "embed_texts_ollama", _topic_vectors)
    env.traces(T0, 200, text="fale do bule azul")
    env.traces(T0 + timedelta(hours=1), 200, n=3, text="fale do gato azul")
    monitor = env.call("POST", URL, 201, config=_config(columns=["input"]), every_minutes=60)
    env.rule(monitor["id"])
    _now_traces(env, 200, text="fale do bule azul")
    assert env.tick()
    assert env.get(monitor["id"])["last_report"]["summary"]["embedding"] == {
        "status": "ok", "model": "all-minilm", "drifted_columns": []}
    _now_traces(env, 200, text="fale do gato azul")
    assert env.tick()
    seen = env.get(monitor["id"])
    assert seen["state"] == "drift" and seen["last_report"]["summary"]["embedding"]["drifted_columns"] == ["input"]
    report = env.call("GET", f"{REPORTS}/{seen['last_report']['id']}", 200)
    found = report["text"]["input"]["embedding"]
    assert found["verdict"] == "drift" and found["jsd"] > 0.5 and found["centroid_drift"] > 0.3 and found["psi"] > 0.2
    assert "embedding" in report["columns"][0]["reason"] and report["config"]["embedding"] is True

    # The model stops answering: the drift it saw is not over, and nothing is invented.
    def down(*_, **__):
        raise EngineUnavailable("no answer")

    monkeypatch.setattr(drift_handlers, "embed_texts_ollama", down)
    _now_traces(env, 200, text="fale do bule azul")
    assert env.tick()
    seen = env.get(monitor["id"])
    assert seen["last_report"]["summary"]["embedding"]["status"] == "unavailable"
    assert seen["last_report"]["summary"]["share"] == 0 and seen["state"] == "drift"
    monkeypatch.setattr(drift_handlers, "embed_texts_ollama", _topic_vectors)
    assert env.tick() and env.get(monitor["id"])["state"] == "normal"
    assert env.alerts()[0]["resolved_at"] is not None


def test_embeddings_through_the_local_server_leave_one_audit_row(env, monkeypatch):
    from fake_ollama import serve_fake_ollama

    env.traces(T0, 200)
    monitor = env.call("POST", URL, 201, config=_config(columns=["input"]), every_minutes=60)
    _now_traces(env, 200)
    with serve_fake_ollama(monkeypatch) as fake:
        assert env.tick()
    calls = [r for r in fake.requests if r["path"] == "/v1/embeddings"]
    assert sum(len(c["body"]["input"]) for c in calls) == 120 and calls[0]["body"]["model"] == "all-minilm"
    assert env.get(monitor["id"])["last_report"]["summary"]["embedding"]["status"] == "ok"
    with env.factory() as s:
        rows = s.scalars(select(AuditLog).where(AuditLog.action.in_(("vectors.embed", "egress.request")))).all()
        assert [(r.action, r.detail["requests"]) for r in rows] == [("vectors.embed", len(calls))]


def test_no_local_model_or_no_text(env, monitor):
    text = env.call("POST", URL, 201, name="t", config=_config(columns=["input"]), every_minutes=60)
    _now_traces(env, 200, seed=2)
    assert env.tick() and env.tick()
    status = {m["id"]: m["last_report"]["summary"]["embedding"]["status"]
              for m in env.call("GET", URL, 200, env.viewer)["items"]}
    assert status == {monitor["id"]: "no_text", text["id"]: "not_configured"}
    assert env.get(text["id"])["state"] == "normal"


def test_equal_texts_rarely_show_embedding_drift():
    """Two samples of the same topics: the guards keep the false alarms of an unattended monitor low."""
    rng = np.random.default_rng(7)
    topics = rng.normal(0, 1, (6, 32))

    def embed(texts: list[str]) -> list[list[float]]:
        return (topics[rng.integers(0, 6, len(texts))] + rng.normal(0, 0.4, (len(texts), 32))).tolist()

    texts = [f"t{i}" for i in range(60)]
    drifted = sum(embedding.compare_texts(texts, texts, embed, 0.05)["verdict"] == "drift" for _ in range(200))
    assert drifted <= 10  # 5%


def test_only_the_first_text_columns_are_embedded(monkeypatch):
    from matrix_server.drift.config import DriftConfig

    names = [f"c{i}" for i in range(6)]
    table = Table({n: [f"uma frase qualquer número {i}" for i in range(40)] for n in names}, 40, 40, [])
    config = DriftConfig.model_construct(**{**drift_handlers._DEFAULTS, "text_columns": names})
    summary, result = compare(table, table, config)
    embedding.add(summary, result, table, table, alpha=0.05, embed=_topic_vectors, model="m")
    assert [n for n in names if "embedding" in result["text"][n]] == names[: embedding.MAX_TEXT_COLUMNS]
    assert any("only the first 4 of 6" in w for w in result["warnings"])
