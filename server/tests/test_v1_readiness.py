"""V1 / audit P-5 and P-8: `/ready` (database), worker liveness file and bounded graceful shutdown."""

from __future__ import annotations

import os
import threading
import time

from fastapi.testclient import TestClient
from sqlalchemy import select

from matrix_server.app import create_app
from matrix_server.config import Settings
from matrix_server.storage import jobs
from matrix_server.storage.models import Job
from matrix_server.workers import health as worker_health
from matrix_server.workers import runner as worker_runner


def _app(tmp_path):
    return create_app(Settings(database_url=f"sqlite:///{tmp_path}/ready.db", span_store="memory"))


def test_ready_reports_the_database(tmp_path):
    app = _app(tmp_path)
    resp = TestClient(app).get("/ready")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ready", "dependencies": {"database": "ok"}}
    app.state.db_engine.dispose()


def test_ready_is_503_when_the_database_is_down_but_health_stays_200(tmp_path):
    app = _app(tmp_path)

    class Broken:
        def execute(self, *_a, **_k):
            raise RuntimeError("password=secret host=db")

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    app.state.session_factory = lambda: Broken()
    client = TestClient(app)
    resp = client.get("/ready")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "unavailable"
    assert body["dependencies"] == {"database": "unavailable"}
    assert "secret" not in resp.text  # no connection detail leaks on a public route
    assert client.get("/health").json() == {"status": "ok"}  # liveness is unchanged


def test_worker_health_check_reads_the_file_age(tmp_path):
    path = tmp_path / "alive"
    assert worker_health.is_alive(path, max_age=30) is False  # never written
    worker_health.touch(path)
    assert worker_health.is_alive(path, max_age=30) is True
    old = time.time() - 120
    os.utime(path, (old, old))
    assert worker_health.is_alive(path, max_age=30) is False


def test_run_forever_writes_the_liveness_file_and_stops_writing_when_a_slot_dies(tmp_path):
    app = _app(tmp_path)
    factory = app.state.session_factory
    path = tmp_path / "alive"
    stop = threading.Event()
    t = threading.Thread(
        target=worker_runner.run_forever,
        kwargs={
            "session_factory": factory, "poll_interval": 0.05, "stop_event": stop, "worker_id": "w",
            "slots": 2, "health_file": path, "health_interval": 0.05,
        },
    )
    t.start()
    try:
        deadline = time.time() + 5
        while not path.exists() and time.time() < deadline:
            time.sleep(0.02)
        assert worker_health.is_alive(path, max_age=5)
    finally:
        stop.set()
        t.join(10)
    assert not t.is_alive()
    app.state.db_engine.dispose()


def test_a_job_past_the_shutdown_grace_keeps_its_lease_while_its_handler_may_still_run(tmp_path, monkeypatch):
    """Since R1 of ciclo 7 (F1-L1): a handler that did not return in `release_wait` keeps its job `running` until
    the lease ends, so no other worker starts it while this process may still run it."""
    app = _app(tmp_path)
    factory = app.state.session_factory
    from rbac_helpers import project_with_roles

    pid, _ = project_with_roles(factory, "V1 shutdown")
    with factory() as s, s.begin():
        job = jobs.enqueue(s, pid, "v1.slow", {})
        job_id = job.id
    started = threading.Event()
    release = threading.Event()

    def slow(_session, _job):
        started.set()
        release.wait(20)

    monkeypatch.setitem(worker_runner.HANDLERS, "v1.slow", slow)
    stop = threading.Event()
    t = threading.Thread(
        target=worker_runner.run_forever,
        kwargs={
            "session_factory": factory, "poll_interval": 0.05, "stop_event": stop, "worker_id": "w",
            "slots": 1, "kinds": ["v1.slow"], "shutdown_grace": 0.3, "release_wait": 0.3,
        },
    )
    t.start()
    try:
        assert started.wait(5)
        stop.set()
        t.join(10)
        assert not t.is_alive()  # returned after the grace, with the handler still running
        with factory() as s:
            row = s.scalars(select(Job).where(Job.id == job_id)).one()
            assert row.status == "running"
            assert row.locked_by == "w" and row.lease_expires_at is not None
            assert row.attempts == 1
    finally:
        release.set()
        time.sleep(0.2)
    # the late handler finishing must not mark the job done (it was flagged lost)
    with factory() as s:
        assert s.scalars(select(Job).where(Job.id == job_id)).one().status == "running"
    app.state.db_engine.dispose()


def test_compose_uses_readiness_and_a_worker_healthcheck_with_grace_periods():
    from pathlib import Path

    import yaml

    doc = yaml.safe_load((Path(__file__).resolve().parents[2] / "deploy" / "compose.yaml").read_text())
    services = doc["services"]
    api_test = " ".join(services["api"]["healthcheck"]["test"])
    assert "/ready" in api_test
    for name in ("api", "postgres", "clickhouse", "worker"):
        assert "start_period" in services[name]["healthcheck"], name
    assert "matrix_server.workers.health" in " ".join(services["worker"]["healthcheck"]["test"])
    assert services["worker"]["stop_grace_period"] == "120s"


def test_token_estimate_matches_the_per_character_definition_and_has_an_ascii_fast_path():
    from matrix_server.gateway.tokens import estimate_text_tokens

    def reference(text):
        non_ascii = sum(1 for ch in text if ord(ch) > 127)
        return -(-(len(text) - non_ascii) // 4) + non_ascii

    for text in ["", "abc", "a" * 1001, "olá mundo", "日本語のテキスト" * 5, "emoji 😀 mix é ascii " * 7]:
        assert estimate_text_tokens(text) == (reference(text) if text else 0), text
    big = "x" * 2_000_000
    started = time.perf_counter()
    assert estimate_text_tokens(big) == 500_000
    assert time.perf_counter() - started < 0.05  # the audit measured ~160 ms with the per-character loop


def test_cache_get_computes_the_semantic_key_outside_the_lock(monkeypatch):
    from matrix_server.gateway import cache as cache_module

    cache = cache_module.GatewayCache()
    held: list[bool] = []
    real = cache_module.compute_cache_key

    def spy(*args, **kwargs):
        held.append(cache._lock.locked())
        return real(*args, **kwargs)

    monkeypatch.setattr(cache_module, "compute_cache_key", spy)
    assert cache.get("m", [{"role": "user", "content": "Hello  there"}]) is None
    assert len(held) >= 2 and not any(held)
    cache.set("m", [{"role": "user", "content": "Hello there"}], 0.7, {"usage": {}})
    assert cache.get("m", [{"role": "user", "content": "Hello   there"}], temperature=0.7) is not None  # Z1-L15: case kept


def _rand_vectors(n, dim, seed):
    import random

    rng = random.Random(seed)
    return [[rng.gauss(0, 1) for _ in range(dim)] for _ in range(n)]


def test_numpy_paths_match_the_pure_python_paths(monkeypatch):
    import pytest

    pytest.importorskip("numpy")
    from matrix_server.vectors import projection as proj

    vecs = _rand_vectors(60, 24, 1)
    docs = _rand_vectors(40, 24, 2)
    docs[3] = [0.0] * 24  # zero vector: similarity 0, as in cosine_similarity
    np_pca = proj.project_embeddings(vecs)
    np_km = proj.cluster_embeddings(vecs, k=4)
    np_gap = proj._min_cosine_distances(vecs, docs)
    monkeypatch.setattr(proj, "_numpy", lambda: None)
    py_pca = proj.project_embeddings(vecs)
    py_km = proj.cluster_embeddings(vecs, k=4)
    py_gap = proj._min_cosine_distances(vecs, docs)
    for a, b in zip(np_pca, py_pca, strict=True):
        assert a == pytest.approx(b, abs=1e-4)
    assert np_km[0] == py_km[0]
    for a, b in zip(np_km[1], py_km[1], strict=True):
        assert a == pytest.approx(b, abs=1e-6)
    assert np_gap == pytest.approx(py_gap, abs=1e-9)


def test_numpy_projection_is_fast_at_the_audit_size():
    import pytest

    pytest.importorskip("numpy")
    from matrix_server.vectors import projection as proj

    vecs = _rand_vectors(400, 384, 3)
    started = time.perf_counter()
    proj.project_embeddings(vecs)
    proj.cluster_embeddings(vecs, k=4)
    proj._min_cosine_distances(vecs, vecs)
    assert time.perf_counter() - started < 0.5  # the audit measured 1.6 s in pure Python


# --- Z1-L13: connect_timeout for PostgreSQL, ClickHouse ping in /ready -----------------------------


class _FakeClickHouseStore:
    def __init__(self, up=True, raises=False):
        self.up, self.raises, self.timeouts = up, raises, []

    def ping(self, timeout):
        self.timeouts.append(timeout)
        if self.raises:
            raise OSError("connection refused host=ch password=secret")
        return self.up


def _clickhouse_app(tmp_path, monkeypatch, store):
    import matrix_server.app as app_mod
    from matrix_server.runs.store import MemoryMetricStore

    monkeypatch.setattr(app_mod, "build_span_store", lambda _settings: store)
    monkeypatch.setattr(app_mod, "build_metric_store", lambda _settings: MemoryMetricStore())
    return create_app(Settings(database_url=f"sqlite:///{tmp_path}/ready.db", span_store="clickhouse"))


def test_ready_pings_clickhouse_when_it_is_the_span_store(tmp_path, monkeypatch):
    from matrix_server.app import READY_CLICKHOUSE_TIMEOUT_SECONDS

    store = _FakeClickHouseStore(up=True)
    app = _clickhouse_app(tmp_path, monkeypatch, store)
    resp = TestClient(app).get("/ready")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ready", "dependencies": {"database": "ok", "clickhouse": "ok"}}
    assert store.timeouts == [READY_CLICKHOUSE_TIMEOUT_SECONDS] and 0 < READY_CLICKHOUSE_TIMEOUT_SECONDS < 3
    app.state.db_engine.dispose()


def test_ready_is_503_when_clickhouse_is_down(tmp_path, monkeypatch):
    for store in (_FakeClickHouseStore(up=False), _FakeClickHouseStore(raises=True)):
        app = _clickhouse_app(tmp_path, monkeypatch, store)
        client = TestClient(app)
        resp = client.get("/ready")
        assert resp.status_code == 503
        assert resp.json() == {"status": "unavailable", "dependencies": {"database": "ok", "clickhouse": "unavailable"}}
        assert "secret" not in resp.text
        assert client.get("/health").json() == {"status": "ok"}
        app.state.db_engine.dispose()


def test_memory_span_store_is_not_pinged(tmp_path):
    app = _app(tmp_path)
    assert "clickhouse" not in TestClient(app).get("/ready").json()["dependencies"]
    app.state.db_engine.dispose()


def test_clickhouse_span_store_ping_uses_the_short_timeout_and_never_raises():
    from matrix_server.storage.spans import ClickHouseSpanStore

    class _Client:
        def __init__(self, result):
            self.result, self.calls = result, []

        def ping(self, timeout=None):
            self.calls.append(timeout)
            if isinstance(self.result, Exception):
                raise self.result
            return self.result

    ok = _Client(True)
    assert ClickHouseSpanStore("http://ch:8123", "matrix", client=ok).ping(timeout=1.5) is True and ok.calls == [1.5]
    assert ClickHouseSpanStore("http://ch:8123", "matrix", client=_Client(False)).ping() is False
    assert ClickHouseSpanStore("http://ch:8123", "matrix", client=_Client(RuntimeError("x"))).ping() is False


def test_postgres_engine_gets_a_connect_timeout(monkeypatch):
    import matrix_server.storage.db as db_mod

    seen = []
    monkeypatch.setattr(db_mod, "create_engine", lambda url, **kw: seen.append((url, kw)) or object())
    monkeypatch.setattr(db_mod, "install_idle_ping", lambda *_a, **_k: None)
    db_mod.make_engine("postgresql://u:p@db:5432/matrix")
    db_mod.make_engine("postgresql+psycopg://u:p@db/matrix", pool_size=4)
    assert seen[0][1]["connect_args"]["connect_timeout"] == db_mod.POSTGRES_CONNECT_TIMEOUT_SECONDS
    assert seen[1][1]["connect_args"]["connect_timeout"] == db_mod.POSTGRES_CONNECT_TIMEOUT_SECONDS
    # G1: no ping on every checkout; `install_idle_ping` pings only a connection left idle
    assert seen[1][1]["pool_size"] == 4 and "pool_pre_ping" not in seen[0][1]
    assert 0 < db_mod.POSTGRES_CONNECT_TIMEOUT_SECONDS <= 10
    # a timeout chosen in the URL wins (no connect_timeout override; keepalives still added, Z1 cycle 5)
    db_mod.make_engine("postgresql://u:p@db/matrix?connect_timeout=30")
    assert "connect_timeout" not in seen[2][1]["connect_args"] and "connect_timeout=30" in seen[2][0]


def test_sqlite_engine_has_no_postgres_connect_timeout(tmp_path):
    from matrix_server.storage.db import make_engine

    engine = make_engine(f"sqlite:///{tmp_path}/x.db")
    try:
        with engine.connect() as conn:
            assert conn.exec_driver_sql("select 1").scalar() == 1
    finally:
        engine.dispose()
