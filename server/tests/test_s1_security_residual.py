"""Ciclo 5, S1 (AND-73): `localhost` on `::1` as a local model endpoint, and a cap of its own for
`online_eval.score` jobs.

Hermetic: DNS is simulated with `set_resolver_for_tests`; the local model server is a throwaway HTTP
server on 127.0.0.1.
"""

from __future__ import annotations

import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient
from otlp_payloads import agent_trace_spans, export_request
from rbac_helpers import owner_project
from sqlalchemy import select, update

from matrix_server import egress, online_evals
from matrix_server.app import create_app
from matrix_server.config import Settings
from matrix_server.egress import (
    EgressError,
    LocalModelSettings,
    check_local_url,
    classify_ip,
    local_model_client,
)
from matrix_server.egress.local_models import parse_local_endpoints
from matrix_server.egress.policy import FORBIDDEN, PRIVATE, EgressSettings, check_url
from matrix_server.online_evals import JOB_KIND
from matrix_server.storage import jobs
from matrix_server.storage.models import Job

ADMIN = {"Authorization": "Bearer adm"}
PROTO = {"Content-Type": "application/x-protobuf"}


@pytest.fixture(autouse=True)
def _reset_seams():
    yield
    egress.set_resolver_for_tests(None)
    egress.set_dialer_for_tests(None)


# --- IP classification ---------------------------------------------------------------------------


@pytest.mark.parametrize("ip", ["::1", "0:0:0:0:0:0:0:1", "::ffff:127.0.0.1", "::ffff:7f00:1", "127.0.0.1"])
def test_loopback_is_private_not_forbidden(ip):
    assert classify_ip(ip) == PRIVATE


@pytest.mark.parametrize(
    "ip",
    [
        "::1%lo0", "::1%1", "fe80::1%lo0", "fe80::1", "::", "::2", "::0.0.0.2", "::ffff:169.254.169.254",
        "::ffff:0.0.0.1", "64:ff9b::a9fe:a9fe", "fd00:ec2::254",
    ],
)
def test_scoped_unspecified_and_metadata_forms_stay_forbidden(ip):
    assert classify_ip(ip) == FORBIDDEN


# --- user URLs (ADR-012): ::1 stays out unless MATRIX_EGRESS_ALLOW_PRIVATE ------------------------


def test_user_url_to_ipv6_loopback_refused_by_default():
    for url, answer in (("http://[::1]/", None), ("http://svc.example.com/", ["::1"])):
        if answer:
            egress.set_resolver_for_tests(lambda h, p, a=answer: a)
        with pytest.raises(EgressError) as exc:
            check_url(url, project_id="p", session=None, purpose="t", settings=EgressSettings(mode="public"))
        assert exc.value.reason == "private_address"


def test_user_url_to_ipv6_loopback_only_with_allow_private():
    target = check_url("http://[::1]/", project_id="p", session=None, purpose="t",
                       settings=EgressSettings(mode="public", allow_private=True))
    assert target.ip == "::1"


@pytest.mark.parametrize("url", ["http://localhost/", "http://[::1%25lo0]/", "http://[fe80::1%25lo0]/"])
def test_user_url_localhost_and_scoped_literals_refused(url):
    with pytest.raises(EgressError) as exc:
        check_url(url, project_id="p", session=None, purpose="t",
                  settings=EgressSettings(mode="public", allow_private=True))
    assert exc.value.reason in ("localhost_not_allowed", "invalid_host")


# --- local model endpoint named localhost ---------------------------------------------------------

LOCALHOST_EPS = parse_local_endpoints("http://localhost:11434")


@pytest.mark.parametrize(
    ("answers", "pinned"),
    [
        (["::1", "127.0.0.1"], "127.0.0.1"),  # macOS order: IPv4 first, where Ollama listens by default
        (["::1"], "::1"),
        (["::1", "fe80::1"], "::1"),  # fe80::1%lo0 in older macOS hosts files: dropped, not fatal
        (["127.0.0.1"], "127.0.0.1"),
        (["::ffff:127.0.0.1"], "::ffff:127.0.0.1"),
    ],
)
def test_localhost_endpoint_resolving_to_loopback_allowed(answers, pinned):
    egress.set_resolver_for_tests(lambda h, p: answers)
    target = check_local_url("http://localhost:11434/api/tags", endpoints=LOCALHOST_EPS, purpose="model")
    assert (target.host, target.ip, target.port) == ("localhost", pinned, 11434)


@pytest.mark.parametrize(
    "answers", [["fe80::1"], ["10.0.0.5"], ["93.184.216.34"], ["169.254.169.254"], ["fd00:ec2::254"], ["::"]]
)
def test_localhost_endpoint_without_loopback_answer_refused(answers):
    egress.set_resolver_for_tests(lambda h, p: answers)
    with pytest.raises(EgressError) as exc:
        check_local_url("http://localhost:11434/api/tags", endpoints=LOCALHOST_EPS, purpose="model")
    assert exc.value.reason == "forbidden_address"


def test_listed_ipv6_loopback_literal_allowed_and_scoped_one_ignored():
    eps = parse_local_endpoints("http://[::1]:11434,http://[::1%25lo0]:11435,http://[fe80::1%25lo0]:11436")
    assert [(e.host, e.port) for e in eps] == [("::1", 11434)]  # entries with a zone id are skipped
    target = check_local_url("http://[::1]:11434/api/chat", endpoints=eps, purpose="model")
    assert target.ip == "::1"
    for url in ("http://[::1%25lo0]:11435/api/tags", "http://[fe80::1%25lo0]:11436/api/tags",
                "http://[::ffff:169.254.169.254]:11434/api/tags", "http://[::2]:11434/api/tags"):
        with pytest.raises(EgressError):
            check_local_url(url, endpoints=eps, purpose="model")


def test_localhost_endpoint_keeps_admin_paths_and_other_names_out():
    egress.set_resolver_for_tests(lambda h, p: ["::1", "127.0.0.1"])
    for url, reason in (
        ("http://localhost:11434/api/pull", "local_path_not_allowed"),
        ("http://evil.localhost:11434/api/tags", "localhost_not_allowed"),
        ("http://localhost:11435/api/tags", "local_endpoint_not_allowed"),
    ):
        with pytest.raises(EgressError) as exc:
            check_local_url(url, endpoints=LOCALHOST_EPS, purpose="model")
        assert exc.value.reason == reason


class _Tags(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        body = json.dumps({"models": [{"name": "qwen2.5:1.5b"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _serve(server):
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_localhost_endpoint_reaches_ipv4_server_when_resolver_lists_ipv6_first():
    srv = _serve(ThreadingHTTPServer(("127.0.0.1", 0), _Tags))
    try:
        port = srv.server_address[1]
        egress.set_resolver_for_tests(lambda h, p: ["::1", "127.0.0.1"])
        client = local_model_client(
            purpose="model", settings=LocalModelSettings(local_model_endpoints=f"http://localhost:{port}")
        )
        resp = client.get(f"http://localhost:{port}/api/tags")
        assert resp.status_code == 200 and resp.json()["models"][0]["name"] == "qwen2.5:1.5b"
    finally:
        srv.shutdown()
        srv.server_close()


# A live connection to a server listening only on ::1 is not run here: CI runners may lack IPv6
# loopback and `check_skips` refuses an unlisted skip. The pinning to ::1 is covered above; the
# real case (Ollama behind `localhost` on macOS) is checked on the Mac (AND-73 note).


# --- online_eval.score cap ------------------------------------------------------------------------


@pytest.fixture
def capped(tmp_path):
    app = create_app(
        Settings(database_url=f"sqlite:///{tmp_path}/s1.db", admin_token="adm",
                 max_open_online_eval_jobs_per_project=3)
    )
    online_evals.invalidate_cache()
    client = TestClient(app)
    try:
        yield app, client, owner_project(client, "one", ADMIN)
    finally:
        online_evals.invalidate_cache()
        app.state.db_engine.dispose()


def _scoring_jobs(app, status=None):
    with app.state.session_factory() as s:
        q = select(Job).where(Job.kind == JOB_KIND)
        if status:
            q = q.where(Job.status == status)
        return list(s.scalars(q))


def _ingest_traces(client, auth, n):
    spans = [s for _ in range(n) for s in agent_trace_spans(uuid.uuid4().hex)]
    resp = client.post("/v1/traces", content=export_request(spans).SerializeToString(), headers={**PROTO, **auth})
    assert resp.status_code == 200  # ingestion never fails because of the cap


def test_online_eval_jobs_capped_per_project_without_blocking_ingest_or_quota(capped, caplog):
    app, client, auth = capped
    assert client.post("/api/v1/online-evals", headers=auth,
                       json={"name": "q", "metric": "contains", "params": {"value": "x"},
                             "sampling_rate": 1.0}).status_code == 201
    with caplog.at_level("WARNING", logger="matrix_server.online_evals"):
        _ingest_traces(client, auth, 5)
    assert len(_scoring_jobs(app)) == 3
    warnings = [r.getMessage() for r in caplog.records if "scoring cap" in r.getMessage()]
    assert warnings == ["online eval scoring cap reached: skipped 2 sampled span(s) (cap 3 open jobs)"]
    project_id = _scoring_jobs(app)[0].project_id

    # Still at the cap: a new batch adds nothing, and ingestion still answers 200.
    _ingest_traces(client, auth, 2)
    assert len(_scoring_jobs(app)) == 3

    # The user job quota (QUOTA_KINDS) does not see the scoring backlog.
    with app.state.session_factory() as s:
        assert jobs.open_job_count(s, project_id) == 0
        jobs.enqueue(s, project_id, "benchmark.run", {}, quota=1)
        s.commit()

    # Once the worker finishes scoring jobs, there is room again.
    with app.state.session_factory() as s, s.begin():
        s.execute(update(Job).where(Job.kind == JOB_KIND).values(status="succeeded"))
    _ingest_traces(client, auth, 5)
    assert len(_scoring_jobs(app, "queued")) == 3


def test_online_eval_cap_is_per_project(capped):
    app, client, auth = capped
    other = owner_project(client, "two", ADMIN)
    body = {"name": "q", "metric": "contains", "params": {"value": "x"}, "sampling_rate": 1.0}
    assert client.post("/api/v1/online-evals", headers=auth, json=body).status_code == 201
    assert client.post("/api/v1/online-evals", headers=other, json=body).status_code == 201
    _ingest_traces(client, auth, 5)
    _ingest_traces(client, other, 2)
    per_project: dict[str, int] = {}
    for job in _scoring_jobs(app):
        per_project[job.project_id] = per_project.get(job.project_id, 0) + 1
    assert sorted(per_project.values()) == [2, 3]
    with app.state.session_factory() as s:
        assert {pid: jobs.open_job_count(s, pid, frozenset({JOB_KIND})) for pid in per_project} == per_project


def test_online_eval_cap_setting_is_bounded():
    with pytest.raises(ValueError):
        Settings(max_open_online_eval_jobs_per_project=0)
    assert Settings().max_open_online_eval_jobs_per_project == online_evals.DEFAULT_MAX_OPEN_JOBS
