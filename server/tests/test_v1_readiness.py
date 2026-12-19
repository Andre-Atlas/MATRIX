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


def test_a_job_past_the_shutdown_grace_is_released_for_another_worker(tmp_path, monkeypatch):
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
            "slots": 1, "kinds": ["v1.slow"], "shutdown_grace": 0.3,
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
            assert row.status == "queued"
            assert row.locked_by is None
            assert row.attempts == 0  # the forced release does not spend an attempt
    finally:
        release.set()
        time.sleep(0.2)
    # the late handler finishing must not mark the released job done
    with factory() as s:
        assert s.scalars(select(Job).where(Job.id == job_id)).one().status == "queued"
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
