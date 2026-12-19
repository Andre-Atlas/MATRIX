"""M1 (ciclo 7): Prometheus `/metrics` of the API and of the worker.

Off without `MATRIX_METRICS_TOKEN` (404 in the API, no port in the worker), 401 with a wrong token, no
high-cardinality label, every metric listed in `docs/metrics.md`."""

from __future__ import annotations

import asyncio
import os
import re
import socket
import time
import urllib.error
import urllib.request
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from matrix_server import metrics, metrics_http
from matrix_server.app import create_app
from matrix_server.config import Settings, example_secret_warnings
from matrix_server.evals.judge import LLMJudge
from matrix_server.evals.metrics import EvalCase, EvalDeps, build_metric, evaluate_case
from matrix_server.evals.providers import Completion
from matrix_server.gateway.router import GatewayRouter
from matrix_server.storage import jobs
from matrix_server.storage.db import Base, init_db, make_engine, make_session_factory, utcnow
from matrix_server.storage.models import AuditLog, Job
from matrix_server.workers import runner

PG_URL = os.environ.get("MATRIX_TEST_DATABASE_URL")
TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}
DOCS = Path(__file__).resolve().parents[2] / "docs" / "metrics.md"
SAMPLE_RE = re.compile(r'^([a-zA-Z_:][a-zA-Z0-9_:]*)(\{([a-zA-Z_][a-zA-Z0-9_]*="(?:[^"\\]|\\.)*",?)*\})? (\S+)$')


def _app(tmp_path, token: str | None = TOKEN):
    return create_app(Settings(database_url=f"sqlite:///{tmp_path}/m.db", admin_token="adm", metrics_token=token))


def _samples(body: str) -> dict[str, float]:
    """`{'name{labels}': value}` of an exposition; every non-comment line must parse."""
    out: dict[str, float] = {}
    for line in body.splitlines():
        if not line or line.startswith("#"):
            assert line.startswith(("# HELP ", "# TYPE ")) or not line, line
            continue
        match = SAMPLE_RE.match(line)
        assert match, f"not a Prometheus sample line: {line!r}"
        key, value = line.rsplit(" ", 1)
        out[key] = float(value)
    return out


# --------------------------------------------------------------------------- access


def test_off_without_token_answers_404(tmp_path):
    client = TestClient(_app(tmp_path, token=None))
    resp = client.get("/metrics", headers=AUTH)
    assert resp.status_code == 404
    assert resp.json() == client.get("/no-such-path").json()


def test_off_route_does_not_exist_for_any_method(tmp_path):
    client = TestClient(_app(tmp_path, token=None))
    for method in ("POST", "PUT", "DELETE"):
        resp = client.request(method, "/metrics")
        assert resp.status_code == 404 and "allow" not in resp.headers


def test_short_token_keeps_it_off(tmp_path):
    client = TestClient(_app(tmp_path, token="short"))
    assert client.get("/metrics", headers={"Authorization": "Bearer short"}).status_code == 404


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Bearer wrong-token-wrong-token-wrong"}, {"Authorization": f"Basic {TOKEN}"},
     {"Authorization": "Bearer"}, {"Authorization": f"Bearer {TOKEN}x"}],
)
def test_wrong_or_missing_token_answers_401(tmp_path, headers):
    resp = TestClient(_app(tmp_path)).get("/metrics", headers=headers)
    assert resp.status_code == 401
    assert resp.headers["www-authenticate"] == "Bearer"
    assert "matrix_" not in resp.text


def test_right_token_serves_the_exposition(tmp_path):
    client = TestClient(_app(tmp_path))
    resp = client.get("/metrics", headers=AUTH)
    assert resp.status_code == 200
    assert resp.headers["content-type"] == metrics.CONTENT_TYPE
    assert resp.headers["cache-control"] == "no-store"
    samples = _samples(resp.text)
    assert "matrix_process_start_time_seconds" in samples
    assert "# TYPE matrix_http_request_duration_seconds histogram" in resp.text
    # The API serves no worker metric and the worker none of the API's.
    assert "matrix_worker_jobs_total" not in resp.text
    assert "matrix_http_requests_total" not in metrics_http.worker_body()


def test_metrics_route_is_not_in_the_openapi_schema(tmp_path):
    schema = TestClient(_app(tmp_path)).get("/openapi.json").json()
    assert "/metrics" not in schema["paths"]


def test_bearer_scheme_is_case_insensitive_and_compared_whole():
    assert metrics_http.authorized(f"bearer {TOKEN}", TOKEN)
    assert not metrics_http.authorized(f"Bearer {TOKEN[:-1]}", TOKEN)
    assert not metrics_http.authorized(None, TOKEN)


def test_placeholder_token_is_reported():
    warnings = example_secret_warnings(Settings(metrics_token="change-me"))
    assert any("MATRIX_METRICS_TOKEN" in w for w in warnings)


# --------------------------------------------------------------------------- HTTP layer


def test_http_requests_counted_by_route_template_never_by_path(tmp_path):
    client = TestClient(_app(tmp_path))
    created = client.post("/api/v1/admin/projects", json={"name": "demo"}, headers={"Authorization": "Bearer adm"})
    project_id = created.json()["project"]["id"]
    key = created.json()["api_key"]
    before = metrics.HTTP_REQUESTS.value(method="GET", route="/health", status="200")
    client.get("/health")
    client.get("/health")
    client.get(f"/no-such/{project_id}")
    assert client.get(f"/api/v1/projects/{project_id}/members", headers={"Authorization": f"Bearer {key}"}).status_code not in (404, 405)
    body = client.get("/metrics", headers=AUTH).text
    samples = _samples(body)
    assert metrics.HTTP_REQUESTS.value(method="GET", route="/health", status="200") == before + 2
    assert any('route="unmatched",status="404"' in k for k in samples)
    assert any('route="/api/v1/projects/{project_id}/members"' in k for k in samples)
    assert 'matrix_http_request_duration_seconds_count{method="GET",route="/health"}' in samples
    # Nothing that identifies a project, a key or the raw path reaches the exposition.
    assert project_id not in body and key not in body and "demo" not in body


def test_405_counts_as_unmatched(tmp_path):
    client = TestClient(_app(tmp_path))
    before = metrics.HTTP_REQUESTS.value(method="DELETE", route="unmatched", status="405")
    assert client.delete("/health").status_code == 405
    assert metrics.HTTP_REQUESTS.value(method="DELETE", route="unmatched", status="405") == before + 1
    assert metrics.HTTP_REQUESTS.value(method="DELETE", route="/health", status="405") == 0


def test_answers_of_the_body_limit_middleware_are_counted(tmp_path):
    app = create_app(Settings(
        database_url=f"sqlite:///{tmp_path}/m.db", metrics_token=TOKEN, max_body_bytes=100, max_json_body_bytes=100
    ))
    client = TestClient(app)
    before = sum(v for k, v in metrics.HTTP_REQUESTS._values.items() if k[2] == "413")
    assert client.post("/v1/traces", content=b"x" * 500).status_code == 413
    after = sum(v for k, v in metrics.HTTP_REQUESTS._values.items() if k[2] == "413")
    assert after == before + 1


def test_unhandled_exception_counts_as_500(tmp_path):
    app = _app(tmp_path)

    @app.get("/boom-m1")
    def boom():
        raise RuntimeError("boom")

    before = metrics.HTTP_REQUESTS.value(method="GET", route="/boom-m1", status="500")
    TestClient(app, raise_server_exceptions=False).get("/boom-m1")
    assert metrics.HTTP_REQUESTS.value(method="GET", route="/boom-m1", status="500") == before + 1
    assert metrics.HTTP_IN_FLIGHT.value() == 0


# --------------------------------------------------------------------------- job queue


@pytest.fixture(params=["sqlite", "postgres"])
def queue_db(request, tmp_path):
    if request.param == "sqlite":
        eng = make_engine(f"sqlite:///{tmp_path / 'q.db'}")
    else:
        if not PG_URL:
            pytest.skip("MATRIX_TEST_DATABASE_URL not set")
        eng = make_engine(PG_URL)
        Base.metadata.drop_all(eng)
    init_db(eng)
    yield make_session_factory(eng), eng.dialect.name
    if request.param == "postgres":
        Base.metadata.drop_all(eng)
    eng.dispose()


def test_job_queue_gauges(queue_db):
    factory, dialect = queue_db
    with factory() as s, s.begin():
        ready = jobs.enqueue(s, "p1", "experiment.run", {}).id
        jobs.enqueue(s, "p1", "experiment.run", {})
        jobs.enqueue(s, "p1", "runs.reaper", {}, run_after=utcnow() + timedelta(hours=1))
        jobs.enqueue(s, "p2", "benchmark.run", {})
        jobs.enqueue(s, "p2", "Not A Kind!", {})
    with factory() as s, s.begin():
        s.execute(update(Job).where(Job.id == ready).values(run_after=utcnow() - timedelta(seconds=120)))
    assert jobs.claim(factory, "w1", kinds=["benchmark.run"]) is not None
    body = "\n".join(metrics_http.JobQueueMetrics(factory, dialect).render())
    samples = _samples(body)
    assert samples['matrix_jobs{kind="experiment.run",state="queued"}'] == 2
    assert samples['matrix_jobs{kind="runs.reaper",state="scheduled"}'] == 1
    assert samples['matrix_jobs{kind="benchmark.run",state="running"}'] == 1
    assert samples['matrix_jobs{kind="other",state="queued"}'] == 1
    assert 'matrix_jobs{kind="runs.reaper",state="queued"}' not in samples
    assert samples['matrix_jobs_oldest_queued_age_seconds{kind="experiment.run"}'] >= 119
    assert 'matrix_jobs_oldest_queued_age_seconds{kind="runs.reaper"}' not in samples
    assert "p1" not in body and "p2" not in body


def test_api_scrape_includes_the_job_queue(tmp_path):
    app = _app(tmp_path)
    with app.state.session_factory() as s, s.begin():
        jobs.enqueue(s, "p1", "experiment.run", {})
    samples = _samples(TestClient(app).get("/metrics", headers=AUTH).text)
    assert samples['matrix_jobs{kind="experiment.run",state="queued"}'] == 1


def test_job_queue_failure_leaves_the_rest_of_the_scrape(tmp_path, monkeypatch):
    app = _app(tmp_path)

    def broken(*_a, **_k):
        raise RuntimeError("database gone")

    monkeypatch.setattr(metrics_http, "_queue_snapshot", broken)
    before = metrics.COLLECTOR_ERRORS.value(collector="job_queue")
    resp = TestClient(app).get("/metrics", headers=AUTH)
    assert resp.status_code == 200
    assert "database gone" not in resp.text
    assert "# TYPE matrix_jobs gauge" in resp.text
    assert metrics.COLLECTOR_ERRORS.value(collector="job_queue") == before + 1


def test_last_backup_gauge(queue_db):
    """W1 (ciclo 7): the newest project-less `platform.backup` audit row, and nothing without one."""
    factory, _dialect = queue_db
    gauge = metrics_http.BackupMetrics(factory, _dialect)
    assert "matrix_backup_last_success_timestamp_seconds" not in _samples("\n".join(gauge.render()))
    older, newer = utcnow() - timedelta(days=2), utcnow() - timedelta(hours=3)
    with factory() as s, s.begin():
        s.add(AuditLog(action="platform.backup", actor_kind="system", ts=older, target="20261217T000000Z"))
        s.add(AuditLog(action="platform.backup", actor_kind="system", ts=newer, target="20261219T130000Z"))
        # a project's audit row with the same action never counts as a platform backup
        s.add(AuditLog(action="platform.backup", actor_kind="user", ts=utcnow(), project_id="p1"))
        s.add(AuditLog(action="key.create", actor_kind="user", ts=utcnow(), project_id="p1"))
    samples = _samples("\n".join(gauge.render()))
    assert samples["matrix_backup_last_success_timestamp_seconds"] == pytest.approx(newer.timestamp(), abs=1)


def test_api_scrape_includes_the_last_backup_and_survives_a_failed_read(tmp_path, monkeypatch):
    app = _app(tmp_path)
    with app.state.session_factory() as s, s.begin():
        s.add(AuditLog(action="platform.backup", actor_kind="system", target="20261219T130000Z"))
    client = TestClient(app)
    assert "matrix_backup_last_success_timestamp_seconds" in _samples(client.get("/metrics", headers=AUTH).text)

    def broken(*_a, **_k):
        raise RuntimeError("audit gone")

    monkeypatch.setattr(metrics_http, "_last_backup", broken)
    before = metrics.COLLECTOR_ERRORS.value(collector="backup")
    resp = client.get("/metrics", headers=AUTH)
    assert resp.status_code == 200 and "audit gone" not in resp.text
    assert "matrix_backup_last_success_timestamp_seconds" not in _samples(resp.text)
    assert 'matrix_jobs_oldest_queued_age_seconds' in resp.text  # the rest of the scrape is there
    assert metrics.COLLECTOR_ERRORS.value(collector="backup") == before + 1


# --------------------------------------------------------------------------- gateway and judge


def test_gateway_requests_and_cache_hits():
    gw = GatewayRouter(session_factory=None)
    msgs = [{"role": "user", "content": "m1 metrics"}]
    before = metrics.GATEWAY_REQUESTS.value(endpoint="chat", provider="mock", outcome="direct")
    asyncio.run(gw.route_chat_completion("p", "mock-model", msgs, provider="mock", temperature=0))
    assert metrics.GATEWAY_REQUESTS.value(endpoint="chat", provider="mock", outcome="direct") == before + 1
    hits = sum(v for k, v in metrics.GATEWAY_REQUESTS._values.items() if k[2] == "cache_hit")
    asyncio.run(gw.route_chat_completion("p", "mock-model", msgs, provider="mock", temperature=0))
    assert sum(v for k, v in metrics.GATEWAY_REQUESTS._values.items() if k[2] == "cache_hit") == hits + 1
    assert metrics.GATEWAY_DURATION.count(endpoint="chat", outcome="direct") >= 1


def test_record_gateway_log_bounds_every_label():
    before = metrics.GATEWAY_ATTEMPT_ERRORS.value(endpoint="other", provider="other")
    metrics.record_gateway_log("/x/custom", "p123:secret-provider", "ATTEMPT_ERROR", 10)
    assert metrics.GATEWAY_ATTEMPT_ERRORS.value(endpoint="other", provider="other") == before + 1
    metrics.record_gateway_log("/api/v1/gateway/embeddings", "openai", "WEIRD", 5)
    assert metrics.GATEWAY_REQUESTS.value(endpoint="embeddings", provider="openai", outcome="other") >= 1


class _Scripted:
    """Judge provider answering from a list (an exception is raised)."""

    def __init__(self, answers):
        self.answers = list(answers)

    def complete(self, messages, model, params=None):
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return Completion(text=answer, input_tokens=1, output_tokens=1, latency_ms=1.0, cost_usd=0.0, model=model)


def test_judge_calls_and_not_evaluated():
    other_calls = lambda outcome: metrics.JUDGE_CALLS.value(provider="other", outcome=outcome)
    ok0, parse0, err0 = other_calls("ok"), other_calls("parse_error"), other_calls("provider_error")
    judge = LLMJudge(_Scripted(["not json", '{"score": 4, "reason": "fine"}']), "m", parse_retries=1)
    judge.rate("criteria", "in", "out")
    assert (other_calls("ok"), other_calls("parse_error")) == (ok0 + 1, parse0 + 1)
    with pytest.raises(RuntimeError):
        LLMJudge(_Scripted([RuntimeError("down")]), "m").rate("c", "i", "o")
    assert other_calls("provider_error") == err0 + 1
    assert metrics.JUDGE_DURATION.count(provider="other") >= 3

    g_eval = build_metric({"type": "g_eval", "params": {"criteria": "is it good"}})
    before = metrics.JUDGE_NOT_EVALUATED.value(metric="g_eval", reason="parse_error")

    deps = EvalDeps(judge=LLMJudge(_Scripted(["no json here"]), "m"))
    result = evaluate_case([g_eval], EvalCase(input={"question": "q"}, output="answer"), deps)
    assert result[g_eval.name].details.get("not_evaluated") is True
    assert metrics.JUDGE_NOT_EVALUATED.value(metric="g_eval", reason="parse_error") == before + 1


# --------------------------------------------------------------------------- worker


@pytest.fixture
def factory(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path / 'w.db'}")
    init_db(eng)
    yield make_session_factory(eng)
    eng.dispose()


def test_worker_job_outcomes_and_slots(factory, monkeypatch):
    monkeypatch.setattr(runner, "HANDLERS", {})
    seen_busy: list[dict] = []

    @runner.register("mtest.ok")
    def ok(session, job):
        seen_busy.append(runner.busy_slots_by_lane())

    @runner.register("mtest.bad")
    def bad(session, job):
        raise RuntimeError("nope")

    with factory() as s, s.begin():
        jobs.enqueue(s, "p", "mtest.ok", {})
        jobs.enqueue(s, "p", "mtest.bad", {}, max_attempts=2)
    done0 = metrics.WORKER_JOBS.value(kind="mtest.ok", outcome="done")
    retry0 = metrics.WORKER_JOBS.value(kind="mtest.bad", outcome="retry")
    failed0 = metrics.WORKER_JOBS.value(kind="mtest.bad", outcome="failed")
    assert runner.run_once(factory, "w/0", kinds=["mtest.ok"])
    assert seen_busy == [{"general": 1, "system": 0}]
    assert runner.busy_slots_by_lane() == {"general": 0, "system": 0}
    assert metrics.WORKER_JOBS.value(kind="mtest.ok", outcome="done") == done0 + 1
    assert metrics.WORKER_JOB_DURATION.count(kind="mtest.ok") >= 1

    assert runner.run_once(factory, "w/0", kinds=["mtest.bad"])
    assert metrics.WORKER_JOBS.value(kind="mtest.bad", outcome="retry") == retry0 + 1
    with factory() as s, s.begin():
        s.execute(update(Job).values(run_after=utcnow() - timedelta(seconds=1)))
    assert runner.run_once(factory, "w/0", kinds=["mtest.bad"])
    assert metrics.WORKER_JOBS.value(kind="mtest.bad", outcome="failed") == failed0 + 1

    body = metrics_http.worker_body()
    assert 'matrix_worker_slots_busy{lane="general"} 0' in body
    _samples(body)


def test_worker_slots_gauge_follows_run_forever(factory, monkeypatch):
    import threading

    monkeypatch.setattr(runner, "HANDLERS", {})
    stop = threading.Event()
    stop.set()
    runner.run_forever(factory, stop_event=stop, slots=3, system_slot=True, poll_interval=0.01)
    assert metrics.WORKER_SLOTS.value(lane="general") == 3
    assert metrics.WORKER_SLOTS.value(lane="system") == 1


def _get(url, headers=None, method="GET"):
    req = urllib.request.Request(url, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, dict(resp.headers), resp.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read().decode()


def test_worker_server_off_without_token():
    assert metrics_http.start_worker_server(None, "127.0.0.1", 0) is None
    assert metrics_http.start_worker_server("short", "127.0.0.1", 0) is None


def test_worker_server_requires_the_token():
    server = metrics_http.start_worker_server(TOKEN, "127.0.0.1", 0)
    assert server is not None
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        status, headers, _ = _get(f"{base}/metrics")
        assert status == 401 and headers["WWW-Authenticate"] == "Bearer"
        assert _get(f"{base}/metrics", {"Authorization": "Bearer nope-nope-nope-nope"})[0] == 401
        status, headers, body = _get(f"{base}/metrics", AUTH)
        assert status == 200 and headers["Content-Type"] == metrics.CONTENT_TYPE
        assert "matrix_worker_slots" in body and "matrix_http_requests_total" not in body
        _samples(body)
        assert _get(f"{base}/other", AUTH)[0] == 404
        assert _get(f"{base}/metrics", AUTH, method="POST")[0] == 405
    finally:
        server.shutdown()
        server.server_close()


def test_worker_server_caps_concurrent_connections():
    server = metrics_http.start_worker_server(TOKEN, "127.0.0.1", 0)
    assert server is not None
    port = server.server_address[1]
    idle = [socket.create_connection(("127.0.0.1", port)) for _ in range(metrics_http.WORKER_MAX_CONNECTIONS)]
    try:
        time.sleep(0.3)
        extra = socket.create_connection(("127.0.0.1", port))
        extra.settimeout(3)
        extra.sendall(b"GET /metrics HTTP/1.0\r\n\r\n")
        try:
            data = extra.recv(100)
        except (ConnectionResetError, TimeoutError):
            data = b""
        extra.close()
        assert data == b""  # closed without an answer: every slot is held by the idle clients
    finally:
        for conn in idle:
            conn.close()
    deadline = time.monotonic() + 5
    status = None
    while time.monotonic() < deadline:
        try:
            status = _get(f"http://127.0.0.1:{port}/metrics", AUTH)[0]
            break
        except (urllib.error.URLError, ConnectionError):
            time.sleep(0.1)
    server.shutdown()
    server.server_close()
    assert status == 200


# --------------------------------------------------------------------------- registry rules and docs


def test_forbidden_and_invalid_labels_are_refused():
    for label in ("project_id", "model", "key", "user_id", "path"):
        with pytest.raises(ValueError):
            metrics.Counter("matrix_test_total", "x", (label,))
    with pytest.raises(ValueError):
        metrics.Counter("matrix_test", "counters end in _total")
    with pytest.raises(ValueError):
        metrics.Histogram("matrix_test_h", "x", ("le",))


def test_series_are_capped():
    counter = metrics.Counter("matrix_cap_total", "x", ("kind",))
    for i in range(metrics.MAX_SERIES + 50):
        counter.inc(kind=f"k{i}")
    assert len(counter._values) == metrics.MAX_SERIES + 1
    assert counter.value(kind="other") == 50


def test_overflow_keeps_the_status_so_errors_stay_visible():
    counter = metrics.Counter("matrix_cap2_total", "x", ("route", "status"), keep_on_overflow=("status",))
    for i in range(metrics.MAX_SERIES):
        counter.inc(route=f"/r{i}", status="404")
    counter.inc(route="/api/v1/runs/{run_id}", status="500")
    assert counter.value(route="other", status="500") == 1
    assert metrics.HTTP_REQUESTS.keep_on_overflow == ("method", "status")


def test_recorders_never_raise(monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError("bug")

    monkeypatch.setattr(metrics.GATEWAY_REQUESTS, "inc", broken)
    metrics.record_gateway_log("/api/v1/gateway/chat/completions", "mock", "DIRECT", 1.0)  # does not raise
    monkeypatch.setattr(metrics.WORKER_JOBS, "inc", broken)
    runner._count_job("x.y", "done")


def test_histogram_buckets_are_cumulative():
    hist = metrics.Histogram("matrix_h_seconds", "x", buckets=(1.0, 2.0))
    for value in (0.5, 1.5, 1.7, 9):
        hist.observe(value)
    lines = hist.render()
    assert 'matrix_h_seconds_bucket{le="1"} 1' in lines
    assert 'matrix_h_seconds_bucket{le="2"} 3' in lines
    assert 'matrix_h_seconds_bucket{le="+Inf"} 4' in lines
    assert "matrix_h_seconds_count 4" in lines and "matrix_h_seconds_sum 12.7" in lines


def test_label_values_are_escaped():
    gauge = metrics.Gauge("matrix_esc", "x", ("lane",))
    gauge.set(1, lane='a"b\\c\nd')
    assert gauge.render()[-1] == 'matrix_esc{lane="a\\"b\\\\c\\nd"} 1'


def test_job_kind_label():
    assert metrics.job_kind_label("online_eval.score") == "online_eval.score"
    for bad in ("", "x", "Proj.Run", "a.b c", "a." + "b" * 40, None):
        assert metrics.job_kind_label(bad) == "other"
    seen: set[str] = set()
    labels = {metrics.job_kind_label(f"k.n{i}", seen) for i in range(metrics.MAX_JOB_KINDS + 5)}
    assert "other" in labels and len(labels) == metrics.MAX_JOB_KINDS + 1


def _documented() -> dict[str, set[str]]:
    rows: dict[str, set[str]] = {}
    for line in DOCS.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 3 and cells[0].startswith("`matrix_"):
            rows[cells[0].strip("`")] = set(re.findall(r"`([a-z_]+)`", cells[2]))
    return rows


def test_every_metric_is_documented_with_its_labels(tmp_path):
    documented = _documented()
    queue = metrics_http.JobQueueMetrics(None, "sqlite")
    backup = metrics_http.BackupMetrics(None, "sqlite")
    served: list[metrics.Metric] = [
        *metrics.COMMON.metrics(), *metrics.API.metrics(), *metrics.WORKER.metrics(), *queue.metrics(),
        *backup.metrics(),
    ]
    assert {m.name for m in served} == set(documented)
    for metric in served:
        assert documented[metric.name] == set(metric.labelnames), metric.name
        assert not set(metric.labelnames) & metrics.FORBIDDEN_LABELS
