"""U1 (ciclo 10, AND-124): the rules' signed `webhook` action, against a fake receiver on this machine.

Signature, retries with every attempt recorded, the final failure, a public destination refused by the egress
policy, and the secret never stored, logged or returned. SQLite, and PostgreSQL when `MATRIX_TEST_DATABASE_URL` is set.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from otlp_payloads import ERROR_TRACE_ID, error_span, export_request, full_request
from rbac_helpers import owner_project
from sqlalchemy import create_engine, select

from matrix_server import egress, rule_webhooks
from matrix_server.app import create_app
from matrix_server.config import Settings
from matrix_server.storage import jobs
from matrix_server.storage.db import Base, utcnow
from matrix_server.storage.models import AuditLog, Job, Rule, RuleWebhookDelivery
from matrix_server.workers import runner

PG_URL = os.environ.get("MATRIX_TEST_DATABASE_URL")
ADMIN = {"Authorization": "Bearer adm"}
SECRET_ENV = "MATRIX_RULE_SECRET_TEST"
SECRET = "s3cr3t-value-of-the-test-receiver"
ROUTING_ENV = "MATRIX_RULE_SECRET_PD"
ROUTING_KEY = "routing-key-0123456789abcdef"

runner.load_handler_modules()


class Receiver:
    """Answers with `statuses` in order (the last one repeats) and keeps what it got."""

    def __init__(self) -> None:
        self.statuses = [200]
        self.location: str | None = None
        self.got: list[tuple[str, dict[str, str], bytes]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers.get("content-length", 0)))
                outer.got.append((self.path, {k.lower(): v for k, v in self.headers.items()}, body))
                code = outer.statuses[min(len(outer.got), len(outer.statuses)) - 1]
                answer = b'{"echo": "receiver body that must not be stored"}'
                self.send_response(code)
                if outer.location:
                    self.send_header("location", outer.location)
                self.send_header("content-length", str(len(answer)))
                self.end_headers()
                self.wfile.write(answer)

            def log_message(self, *args) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def receiver(monkeypatch):
    rec = Receiver()
    monkeypatch.delenv("MATRIX_LOCAL_MODEL_ENDPOINTS", raising=False)
    monkeypatch.setenv("MATRIX_RULE_WEBHOOK_ENDPOINTS", rec.base)
    monkeypatch.setenv(SECRET_ENV, SECRET)
    monkeypatch.setenv("MATRIX_WEB_ORIGIN", "http://localhost:3000/")
    yield rec
    egress.set_resolver_for_tests(None)
    rec.close()


@pytest.fixture(params=["sqlite", "pg"])
def client(request, tmp_path, receiver):
    if request.param == "pg":
        if not PG_URL:
            pytest.skip("MATRIX_TEST_DATABASE_URL not set")
        engine = create_engine(PG_URL)
        Base.metadata.drop_all(engine)
        engine.dispose()
        url = PG_URL
    else:
        url = f"sqlite:///{tmp_path}/m.db"
    app = create_app(Settings(database_url=url, admin_token="adm"))
    yield TestClient(app)
    app.state.db_engine.dispose()


@pytest.fixture
def auth(client):
    return owner_project(client, "one", ADMIN)


def _webhook(receiver, **extra):
    return {"url": f"{receiver.base}/hook", "secret_ref": SECRET_ENV, **extra}


def _rule(client, auth, webhook, name="errors", actions=("webhook",)):
    body = {"name": name, "condition": {"status": "error"}, "actions": list(actions), "webhook": webhook}
    resp = client.post("/api/v1/rules", json=body, headers=auth)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _ingest(client, auth, request=None):
    resp = client.post(
        "/v1/traces",
        content=(request or full_request()).SerializeToString(),
        headers={"Content-Type": "application/x-protobuf", **auth},
    )
    assert resp.status_code == 200, resp.text


def _factory(client):
    return client.app.state.session_factory


def _work(client) -> bool:
    """Make the retry due now and run one attempt."""
    with _factory(client)() as s, s.begin():
        s.execute(sa.update(Job).where(Job.status == "queued").values(run_after=utcnow() - timedelta(seconds=5)))
    return runner.run_once(_factory(client), "w", kinds=[rule_webhooks.RULE_WEBHOOK_JOB])


def _deliveries(client, auth, rule, **params):
    resp = client.get(f"/api/v1/rules/{rule['id']}/deliveries", params=params, headers=auth)
    assert resp.status_code == 200, resp.text
    return resp.json()["items"]


# --- delivery -------------------------------------------------------------------------------------


def test_signed_delivery_once_per_trace(client, auth, receiver):
    rule = _rule(client, auth, _webhook(receiver))
    assert rule["webhook"] == {"url": f"{receiver.base}/hook", "secret_ref": SECRET_ENV, "template": "generic"}
    _ingest(client, auth)
    _ingest(client, auth)  # the same trace again: no second delivery
    queued = _deliveries(client, auth, rule)
    assert [(d["trace_id"], d["status"], d["attempts"]) for d in queued] == [(ERROR_TRACE_ID, "queued", 0)]

    assert _work(client) and not _work(client)
    ((path, headers, body),) = receiver.got
    assert path == "/hook"
    expected = hmac.new(SECRET.encode(), f"{headers['x-matrix-timestamp']}.".encode() + body, hashlib.sha256)
    assert headers["x-matrix-signature"] == f"sha256={expected.hexdigest()}"
    assert abs(datetime.now(UTC).timestamp() - int(headers["x-matrix-timestamp"])) < 60
    payload = json.loads(body)
    assert payload["event"] == headers["x-matrix-event"] == "rule.fired"
    assert payload["delivery_id"] == headers["x-matrix-delivery"] == queued[0]["id"]
    assert payload["rule"] == {"id": rule["id"], "name": "errors"}
    assert payload["trace_id"] == ERROR_TRACE_ID and payload["reason"] == "status error"
    assert payload["link"] == f"http://localhost:3000/traces/{ERROR_TRACE_ID}"

    (done,) = _deliveries(client, auth, rule)
    assert done["status"] == "delivered" and done["delivered_at"] and done["last_error"] is None
    (attempt,) = done["attempt_log"]
    assert (attempt["attempt"], attempt["status_code"], attempt["error"]) == (1, 200, None)


def test_score_rule_delivers_in_the_same_transaction(client, auth, receiver):
    body = {
        "name": "faith", "condition": {"score_name": "faithfulness", "op": "<", "value": 0.7},
        "actions": ["webhook"], "webhook": _webhook(receiver),
    }
    rule = client.post("/api/v1/rules", json=body, headers=auth).json()
    _ingest(client, auth)
    score = {"trace_id": ERROR_TRACE_ID, "name": "faithfulness", "value": 0.4, "source": "llm"}
    assert client.post("/api/v1/scores", json=score, headers=auth).status_code == 201
    assert _work(client)
    assert json.loads(receiver.got[0][2])["reason"] == "faithfulness=0.4 < 0.7"
    assert _deliveries(client, auth, rule)[0]["status"] == "delivered"


def test_retries_then_delivers_with_every_attempt_recorded(client, auth, receiver):
    receiver.statuses = [500, 503, 204]
    rule = _rule(client, auth, _webhook(receiver))
    _ingest(client, auth)
    assert _work(client)
    (row,) = _deliveries(client, auth, rule)
    assert (row["status"], row["last_error"]) == ("queued", "http:500")
    with _factory(client)() as s:
        job = s.scalars(select(Job).where(Job.kind == rule_webhooks.RULE_WEBHOOK_JOB)).one()
        assert job.status == "queued" and job.max_attempts == 5 and job.run_after is not None  # backoff of the queue
    assert _work(client) and _work(client) and not _work(client)
    (row,) = _deliveries(client, auth, rule)
    assert row["status"] == "delivered" and row["attempts"] == 3
    assert [(a["attempt"], a["status_code"], a["error"]) for a in row["attempt_log"]] == [
        (1, 500, "http:500"), (2, 503, "http:503"), (3, 204, None),
    ]
    assert len({body for _, _, body in receiver.got}) == 1  # the same body every time: a receiver can drop repeats


def test_final_failure_is_recorded_after_five_attempts(client, auth, receiver):
    receiver.statuses = [500]
    rule = _rule(client, auth, _webhook(receiver))
    _ingest(client, auth)
    for _ in range(5):
        assert _work(client)
    assert not _work(client)
    (row,) = _deliveries(client, auth, rule, status="failed")
    assert row["attempts"] == 5 and len(row["attempt_log"]) == 5 and row["last_error"] == "http:500"
    assert _deliveries(client, auth, rule, status="delivered") == []
    assert len(receiver.got) == 5


def test_receiver_down_is_retried(client, auth, receiver):
    rule = _rule(client, auth, _webhook(receiver))
    _ingest(client, auth)
    receiver.close()
    assert _work(client)
    (row,) = _deliveries(client, auth, rule)
    assert (row["status"], row["last_error"]) == ("queued", "egress:connection_error")


def test_worker_lost_on_the_last_attempt_settles_the_delivery(client, auth, receiver):
    rule = _rule(client, auth, _webhook(receiver))
    _ingest(client, auth)
    past = utcnow() - timedelta(hours=1)
    with _factory(client)() as s, s.begin():
        s.execute(
            sa.update(Job).where(Job.kind == rule_webhooks.RULE_WEBHOOK_JOB).values(
                status="running", attempts=5, locked_by="dead", locked_at=past,
                lease_expires_at=past + timedelta(seconds=1),
            )
        )
    _work(client)
    (row,) = _deliveries(client, auth, rule)
    assert (row["status"], row["last_error"]) == ("failed", "worker_stopped") and receiver.got == []


def test_deleting_the_rule_drops_its_queued_delivery(client, auth, receiver):
    rule = _rule(client, auth, _webhook(receiver))
    _ingest(client, auth)
    assert client.delete(f"/api/v1/rules/{rule['id']}", headers=auth).status_code == 204
    assert _work(client)
    assert receiver.got == []
    with _factory(client)() as s:
        assert s.scalars(select(RuleWebhookDelivery)).all() == []


def test_full_queue_records_the_match_as_skipped(client, auth, receiver, monkeypatch):
    monkeypatch.setattr(rule_webhooks, "MAX_OPEN_DELIVERIES_PER_PROJECT", 1)
    rule = _rule(client, auth, _webhook(receiver))
    _ingest(client, auth)
    other = error_span()
    other.trace_id = bytes.fromhex("ab" * 16)
    _ingest(client, auth, export_request([other]))
    rows = _deliveries(client, auth, rule)
    assert [(r["trace_id"], r["status"], r["last_error"]) for r in rows] == [
        ("ab" * 16, "skipped", "queue_full"), (ERROR_TRACE_ID, "queued", None),
    ]
    assert _work(client) and not _work(client)
    assert len(receiver.got) == 1


# --- destination ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "https://hooks.slack.com/services/T0/B0/x",
        "https://events.pagerduty.com/v2/enqueue",
        "http://93.184.216.34/hook",
        "http://127.0.0.1:1/hook",  # local, but not a receiver the operator listed
        "http://169.254.169.254/latest",
    ],
)
def test_rule_refuses_a_destination_that_is_not_a_listed_receiver(client, auth, url):
    # The project's own allowlist opens nothing here.
    client.post("/api/v1/egress-hosts", json={"host": "hooks.slack.com"}, headers=auth)
    body = {
        "name": "x", "condition": {"status": "error"}, "actions": ["webhook"],
        "webhook": {"url": url, "secret_ref": SECRET_ENV, "template": "slack"},
    }
    resp = client.post("/api/v1/rules", json=body, headers=auth)
    assert resp.status_code == 422 and "MATRIX_RULE_WEBHOOK_ENDPOINTS" in resp.json()["detail"]
    assert url not in resp.text


@pytest.mark.parametrize(("ip", "reason"), [
    ("93.184.216.34", "egress:public_address"),
    ("169.254.169.254", "egress:forbidden_address"),
])
def test_listed_name_that_resolves_outside_is_refused_by_the_egress(client, auth, receiver, monkeypatch, ip, reason):
    monkeypatch.setenv("MATRIX_RULE_WEBHOOK_ENDPOINTS", "http://receiver.test:9099")
    egress.set_resolver_for_tests(lambda host, port: [ip])
    rule = _rule(client, auth, {"url": "http://receiver.test:9099/hook", "secret_ref": SECRET_ENV})
    _ingest(client, auth)
    assert _work(client) and not _work(client)  # refused for good, not retried
    (row,) = _deliveries(client, auth, rule)
    assert (row["status"], row["last_error"], row["attempts"]) == ("failed", reason, 1)
    with _factory(client)() as s:
        detail = s.scalars(select(AuditLog.detail).where(AuditLog.action == "egress.request")).all()
    assert [d["purpose"] for d in detail] == ["rule_webhook"]


def test_receiver_removed_from_the_list_after_the_rule_was_created(client, auth, receiver, monkeypatch):
    rule = _rule(client, auth, _webhook(receiver))
    _ingest(client, auth)
    monkeypatch.setenv("MATRIX_RULE_WEBHOOK_ENDPOINTS", "")
    assert _work(client)
    (row,) = _deliveries(client, auth, rule)
    assert (row["status"], row["last_error"]) == ("failed", "egress:local_endpoint_not_allowed")
    assert receiver.got == []


def test_redirect_is_not_followed(client, auth, receiver):
    receiver.statuses, receiver.location = [307], f"{receiver.base}/elsewhere"
    rule = _rule(client, auth, _webhook(receiver))
    _ingest(client, auth)
    assert _work(client) and not _work(client)
    assert _deliveries(client, auth, rule)[0]["last_error"] == "egress:too_many_redirects"
    assert [path for path, _, _ in receiver.got] == ["/hook"]


def test_model_server_is_never_a_receiver(receiver, monkeypatch):
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", receiver.base)
    assert egress.LocalWebhookSettings().endpoints() == ()
    with pytest.raises(rule_webhooks.RuleWebhookError):
        rule_webhooks.validate_webhook(_webhook(receiver))


def test_client_only_posts(receiver):
    client = egress.local_webhook_client(project_id="p", session_factory=lambda: None)
    client._audit = lambda *a, **k: None
    with pytest.raises(egress.EgressError) as exc:
        client.get(f"{receiver.base}/hook")
    assert exc.value.reason == "method_not_allowed"


# --- secrets --------------------------------------------------------------------------------------


def test_secret_is_never_stored_logged_or_returned(client, auth, receiver, monkeypatch, caplog):
    monkeypatch.setenv(ROUTING_ENV, ROUTING_KEY)
    receiver.statuses = [500]
    rule = _rule(client, auth, _webhook(receiver, template="pagerduty", routing_key_ref=ROUTING_ENV))
    with caplog.at_level(logging.DEBUG):
        _ingest(client, auth)
        for _ in range(5):
            assert _work(client)
    assert json.loads(receiver.got[0][2])["routing_key"] == ROUTING_KEY  # only on the wire
    out = json.dumps(_deliveries(client, auth, rule)) + client.get("/api/v1/rules", headers=auth).text
    with client.app.state.db_engine.connect() as conn:
        stored = "\n".join(
            repr(tuple(row)) for table in Base.metadata.sorted_tables for row in conn.execute(sa.select(table))
        )
    for text in (caplog.text, out, stored):
        assert SECRET not in text and ROUTING_KEY not in text
    assert "receiver body" not in stored and SECRET_ENV in stored


@pytest.mark.parametrize("value", [None, "", "short"])
def test_unset_or_short_secret_fails_without_sending(client, auth, receiver, monkeypatch, value):
    rule = _rule(client, auth, _webhook(receiver))
    _ingest(client, auth)
    if value is None:
        monkeypatch.delenv(SECRET_ENV)
    else:
        monkeypatch.setenv(SECRET_ENV, value)
    assert _work(client) and not _work(client)
    (row,) = _deliveries(client, auth, rule)
    assert (row["status"], row["last_error"]) == ("failed", "secret_unset") and receiver.got == []


# --- configuration --------------------------------------------------------------------------------


def test_invalid_configuration_is_refused_without_echoing_it(client, auth, receiver):
    ok = {"name": "x", "condition": {"status": "error"}, "actions": ["webhook"], "webhook": _webhook(receiver)}
    base = receiver.base
    bad = [
        {k: v for k, v in ok.items() if k != "webhook"},
        {**ok, "actions": ["alert"]},  # configuration without the action
        {**ok, "webhook": "http://x"},
        {**ok, "webhook": _webhook(receiver, secret="pasted-secret")},
        {**ok, "webhook": _webhook(receiver, secret_ref="pasted-secret")},
        {**ok, "webhook": _webhook(receiver, secret_ref="MATRIX_SECRET_KEY")},
        {**ok, "webhook": _webhook(receiver, secret_ref="MATRIX_RULE_SECRET_A\n")},
        {**ok, "webhook": {"url": f"{base}/hook"}},
        {**ok, "webhook": {"secret_ref": SECRET_ENV}},
        {**ok, "webhook": _webhook(receiver, template="teams")},
        {**ok, "webhook": _webhook(receiver, template=["slack"])},
        {**ok, "webhook": _webhook(receiver, template="pagerduty")},
        {**ok, "webhook": _webhook(receiver, routing_key_ref=ROUTING_ENV)},
        {**ok, "webhook": _webhook(receiver, url=f"{base}/hook?token=pasted-secret")},
        {**ok, "webhook": _webhook(receiver, url=f"{base}/hook#pasted-secret")},
        {**ok, "webhook": _webhook(receiver, url=f"http://u:pasted-secret@127.0.0.1:{receiver.port}/hook")},
        {**ok, "webhook": _webhook(receiver, url="ftp://127.0.0.1/hook")},
    ]
    for body in bad:
        resp = client.post("/api/v1/rules", json=body, headers=auth)
        assert resp.status_code == 422, body
        assert "pasted-secret" not in resp.text
    assert client.post("/api/v1/rules", json=ok, headers=auth).status_code == 201


def test_deliveries_are_isolated_paged_and_readable_by_viewers(client, auth, receiver):
    rule = _rule(client, auth, _webhook(receiver))
    for i in range(1, 4):
        span = error_span()
        span.trace_id = bytes.fromhex(f"{i:032x}")
        _ingest(client, auth, export_request([span]))
    path = f"/api/v1/rules/{rule['id']}/deliveries"
    first = client.get(path, params={"limit": 2}, headers=auth).json()
    rest = client.get(path, params={"limit": 2, "cursor": first["next_cursor"]}, headers=auth).json()
    assert [d["trace_id"] for d in first["items"] + rest["items"]] == [f"{i:032x}" for i in (3, 2, 1)]
    assert rest["next_cursor"] is None
    other = owner_project(client, "two", ADMIN)
    assert client.get(path, headers=other).status_code == 404
    assert client.get(path).status_code == 401
    assert client.get("/api/v1/rules/nope/deliveries", headers=auth).status_code == 404
    assert client.get(path, params={"status": "bogus"}, headers=auth).status_code == 422


def test_existing_rules_and_other_actions_are_unchanged(client, auth, receiver):
    rule = client.post(
        "/api/v1/rules", json={"name": "a", "condition": {"status": "error"}, "actions": ["alert"]}, headers=auth
    ).json()
    assert rule["webhook"] is None
    with _factory(client)() as s:
        assert s.scalar(select(sa.func.count()).select_from(Rule).where(Rule.webhook.is_(sa.null()))) == 1
    both = _rule(client, auth, _webhook(receiver), name="both", actions=("annotate", "alert", "webhook"))
    _ingest(client, auth)
    assert len(client.get("/api/v1/alerts", headers=auth).json()["items"]) == 2
    assert len(_deliveries(client, auth, both)) == 1


def test_concurrent_match_of_one_trace_queues_one_delivery(client, auth, receiver, monkeypatch):
    """The loser of the race on (rule, trace) neither fails nor undoes the other writes of its transaction."""
    rule = _rule(client, auth, _webhook(receiver))
    _ingest(client, auth)
    with _factory(client)() as s:
        row = s.get(Rule, rule["id"])
        calls = []

        class Blind:  # the first look-up misses the row the other transaction has just committed
            def first(self):
                return None

        scalars = s.scalars

        def once(*a, **k):
            calls.append(1)
            return Blind() if len(calls) == 1 else scalars(*a, **k)

        monkeypatch.setattr(s, "scalars", once)
        row.name = "renamed"
        rule_webhooks.enqueue_delivery(s, row, row.project_id, ERROR_TRACE_ID, "again")
        s.commit()
        assert jobs.open_job_count(s, row.project_id, frozenset({rule_webhooks.RULE_WEBHOOK_JOB})) == 1
        assert row.name == "renamed"
    assert len(_deliveries(client, auth, rule)) == 1


# --- templates ------------------------------------------------------------------------------------


_ARGS = {
    "delivery_id": "d1", "project_id": "p1", "rule_id": "r1", "rule_name": "<!channel> & co", "trace_id": "a/b",
    "reason": "score < 1", "fired_at": datetime(2026, 12, 24, 3, 0, tzinfo=UTC), "web_origin": "http://localhost:3000",
}


def test_slack_template_escapes_control_characters():
    body = rule_webhooks.build_payload("slack", **_ARGS)
    assert set(body) == {"text", "blocks"}
    assert "<!channel>" not in json.dumps(body) and "&lt;!channel&gt; &amp; co" in body["text"]
    text = body["blocks"][0]["text"]
    assert text["type"] == "mrkdwn" and "<http://localhost:3000/traces/a%2Fb|Trace a/b>" in text["text"]


def test_pagerduty_template_is_events_api_v2():
    body = rule_webhooks.build_payload("pagerduty", routing_key="k", **_ARGS)
    assert (body["routing_key"], body["event_action"], body["dedup_key"]) == ("k", "trigger", "matrix-r1-a/b")
    assert set(body["payload"]) >= {"summary", "source", "severity", "timestamp"}
    assert body["payload"]["timestamp"] == "2026-12-24T03:00:00Z"
    assert body["links"] == [{"href": "http://localhost:3000/traces/a%2Fb", "text": "Trace"}]
