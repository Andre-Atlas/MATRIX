"""O1 (ciclo 8): queued OTLP ingestion (`MATRIX_OTLP_INGEST_MODE=queued`).

The default mode is unchanged (the ingest route tests cover it); in queued mode `POST /v1/traces` answers
once the batch is in a bounded in-memory queue, a full queue answers 503 with `Retry-After`, a writer thread
stores the queue by size or by time and then runs the ingestion hooks, a failing write is retried and then
dropped and counted, a normal stop drains the queue, and the queue shows in `/metrics`."""

from __future__ import annotations

import os
import threading
import time
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from otlp_payloads import AGENT_TRACE_ID, full_request

from matrix_server import metrics
from matrix_server.api import ingest
from matrix_server.app import build_otlp_queue, create_app
from matrix_server.auth import Role, project_of
from matrix_server.config import Settings
from matrix_server.ingest.queue import QueueFull, SpanQueue
from matrix_server.storage.spans import ClickHouseSpanStore, MemorySpanStore, build_span_store

PB = {"content-type": "application/x-protobuf"}
BODY = full_request().SerializeToString()
FULL_REQUEST_SPANS = 7  # spans of `full_request()` that pass validation
CLICKHOUSE_URL = os.environ.get("MATRIX_TEST_CLICKHOUSE_URL")


class RecordingStore:
    """Records inserts; `gate` (when set) holds every insert until released; `fail` inserts raise."""

    def __init__(self, *, fail: int = 0, gate: threading.Event | None = None) -> None:
        self.inserts: list[list] = []
        self.calls = 0
        self.fail = fail
        self.gate = gate
        self.lock = threading.Lock()

    def insert(self, spans):
        if self.gate is not None:
            assert self.gate.wait(10)
        with self.lock:
            self.calls += 1
            if self.fail:
                self.fail -= 1
                raise ConnectionError("down")
            self.inserts.append(list(spans))

    @property
    def written(self) -> int:
        with self.lock:
            return sum(len(batch) for batch in self.inserts)


def _wait(predicate, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "condition not met in time"
        time.sleep(0.01)


def _queue(store, **kw) -> SpanQueue:
    options = {"max_spans": 100, "flush_spans": 10, "flush_interval": 60.0, "retry_delays": (0.0, 0.0)}
    return SpanQueue(store, **{**options, **kw})


# --------------------------------------------------------------------------- the queue


def test_flush_by_size_writes_in_arrival_order_then_runs_hooks():
    store = RecordingStore()
    seen: list[tuple[str, list]] = []
    q = _queue(store, on_written=lambda p, s: seen.append((p, s))).start()
    q.offer("p1", ["a"] * 4)
    q.offer("p2", ["b"] * 6)  # 10 spans: flush now, not in a minute
    _wait(lambda: len(seen) == 2)
    assert store.inserts == [["a"] * 4 + ["b"] * 6]
    assert seen == [("p1", ["a"] * 4), ("p2", ["b"] * 6)]
    assert q.depth == 0
    assert q.close(1) == 0


def test_flush_by_time():
    store = RecordingStore()
    q = _queue(store, flush_interval=0.05).start()
    q.offer("p1", ["a"])
    _wait(lambda: store.written == 1, timeout=2)
    q.close(1)


def test_one_flush_takes_at_most_flush_spans_but_always_one_batch():
    gate = threading.Event()
    store = RecordingStore(gate=gate)
    q = _queue(store, flush_spans=5, flush_interval=0.01).start()
    q.offer("p", ["x"] * 3)
    _wait(lambda: q.depth == 3 and not q._batches)  # first flush taken, held by the gate
    q.offer("p", ["y"] * 3)
    q.offer("p", ["z"] * 7)  # larger than flush_spans on its own
    gate.set()
    _wait(lambda: store.written == 13)
    assert [len(b) for b in store.inserts] == [3, 3, 7]
    q.close(1)


def test_full_queue_refuses_the_whole_batch_and_counts_it():
    gate = threading.Event()
    store = RecordingStore(gate=gate)
    q = _queue(store, max_spans=10, flush_spans=10).start()
    before = metrics.OTLP_QUEUE_REJECTED.value()
    q.offer("p", ["a"] * 8)
    with pytest.raises(QueueFull):
        q.offer("p", ["b"] * 3)  # 11 > 10: nothing of it is queued
    assert q.depth == 8
    assert metrics.OTLP_QUEUE_REJECTED.value() == before + 3
    assert metrics.OTLP_QUEUE_SPANS.value() == 8
    assert metrics.OTLP_QUEUE_CAPACITY.value() == 10
    q.offer("p", ["c"] * 2)  # still fits exactly
    gate.set()
    _wait(lambda: store.written == 10)
    q.close(1)


def test_spans_being_written_still_take_room():
    gate = threading.Event()
    store = RecordingStore(gate=gate)
    q = _queue(store, max_spans=10, flush_spans=5, flush_interval=0.01).start()
    q.offer("p", ["a"] * 6)
    _wait(lambda: not q._batches)  # taken by the writer, held by the gate
    with pytest.raises(QueueFull):
        q.offer("p", ["b"] * 5)
    gate.set()
    _wait(lambda: q.depth == 0)
    q.offer("p", ["b"] * 5)
    q.close(1)


def test_failed_write_is_retried_and_hooks_run_once():
    store = RecordingStore(fail=2)
    seen = []
    q = _queue(store, flush_interval=0.01, retry_delays=(0.0, 0.0, 0.0), on_written=lambda p, s: seen.append(p))
    before = metrics.OTLP_QUEUE_FLUSHES.value(outcome="error")
    q.start().offer("p", ["a"])
    _wait(lambda: seen == ["p"])
    assert store.calls == 3 and store.written == 1
    assert metrics.OTLP_QUEUE_FLUSHES.value(outcome="error") == before + 2
    q.close(1)


def test_write_that_keeps_failing_is_dropped_and_counted():
    store = RecordingStore(fail=100)
    seen = []
    q = _queue(store, flush_interval=0.01, retry_delays=(0.0, 0.0), on_written=lambda p, s: seen.append(p))
    before = metrics.OTLP_QUEUE_DROPPED.value(reason="store_error")
    q.start().offer("p", ["a"] * 4)
    _wait(lambda: metrics.OTLP_QUEUE_DROPPED.value(reason="store_error") == before + 4)
    assert store.calls == 3  # first attempt and two retries
    assert seen == [] and q.depth == 0
    store.fail = 0
    q.offer("p", ["b"])  # the writer goes on after a drop
    _wait(lambda: store.written == 1)
    q.close(1)


def test_a_failing_hook_does_not_stop_the_writer():
    store = RecordingStore()

    def hook(project_id, spans):
        raise RuntimeError("boom")

    q = _queue(store, flush_interval=0.01, on_written=hook).start()
    q.offer("p", ["a"])
    q.offer("p", ["b"])
    _wait(lambda: store.written == 2)
    q.offer("p", ["c"])
    _wait(lambda: store.written == 3)
    q.close(1)


def test_close_drains_what_is_queued_and_refuses_new_batches():
    store = RecordingStore()
    q = _queue(store).start()  # flush interval of a minute: only the close writes
    q.offer("p", ["a"] * 3)
    assert q.close(5) == 0
    assert store.written == 3
    with pytest.raises(QueueFull):
        q.offer("p", ["b"])


def test_close_drops_what_the_deadline_leaves():
    store = RecordingStore(fail=1000)
    q = _queue(store, retry_delays=(0.05,) * 1000).start()
    q.offer("p", ["a"] * 2)
    before = metrics.OTLP_QUEUE_DROPPED.value(reason="shutdown")
    started = time.monotonic()
    q.close(0.2)
    assert time.monotonic() - started < 2
    assert metrics.OTLP_QUEUE_DROPPED.value(reason="shutdown") == before + 2


def test_queue_rejects_bad_sizes():
    with pytest.raises(ValueError):
        SpanQueue(RecordingStore(), max_spans=0, flush_spans=1, flush_interval=1)
    with pytest.raises(ValueError):
        SpanQueue(RecordingStore(), max_spans=1, flush_spans=1, flush_interval=0)


# --------------------------------------------------------------------------- the route


@pytest.fixture
def hooks():
    saved = list(ingest.on_spans_ingested)
    ingest.on_spans_ingested.clear()
    yield ingest.on_spans_ingested
    ingest.on_spans_ingested[:] = saved


def _route_app(store, queue: SpanQueue | None) -> FastAPI:
    app = FastAPI()
    app.include_router(ingest.router)
    app.state.settings = Settings(max_body_bytes=200_000, max_attribute_chars=1000)
    app.state.span_store = store
    app.state.otlp_queue = queue
    app.dependency_overrides[project_of(Role.MEMBER, scope="ingest")] = lambda: "p1"
    return app


def test_queued_route_answers_before_the_write_and_stores_after(hooks):
    gate = threading.Event()

    class GatedMemoryStore(MemorySpanStore):
        def insert(self, spans):
            assert gate.wait(10)
            super().insert(spans)

    store = GatedMemoryStore()
    ran: list[tuple[str, int]] = []
    hooks.append(lambda p, s: ran.append((p, len(s))))
    q = SpanQueue(store, max_spans=1000, flush_spans=1, flush_interval=1.0, on_written=ingest.run_hooks).start()
    client = TestClient(_route_app(store, q))
    resp = client.post("/v1/traces", content=BODY, headers=PB)  # the store is held: answered from the queue
    assert resp.status_code == 200
    assert store.list_traces("p1")[0] == [] and ran == []
    gate.set()
    _wait(lambda: ran == [("p1", FULL_REQUEST_SPANS)])
    summary, spans = store.get_trace("p1", AGENT_TRACE_ID)
    assert summary.span_count == 5 and all(s.project_id == "p1" for s in spans)
    q.close(1)


def test_queued_route_answers_503_when_full_and_nothing_is_stored():
    gate = threading.Event()
    store = RecordingStore(gate=gate)
    q = SpanQueue(store, max_spans=FULL_REQUEST_SPANS + 1, flush_spans=1000, flush_interval=60.0).start()
    client = TestClient(_route_app(store, q))
    assert client.post("/v1/traces", content=BODY, headers=PB).status_code == 200
    resp = client.post("/v1/traces", content=BODY, headers=PB)
    assert resp.status_code == 503
    assert resp.headers["retry-after"] == "1"
    assert q.depth == FULL_REQUEST_SPANS
    gate.set()
    q.close(2)
    assert store.written == FULL_REQUEST_SPANS


def test_queued_route_keeps_400_and_partial_success():
    store = RecordingStore()
    q = SpanQueue(store, max_spans=1000, flush_spans=1000, flush_interval=60.0).start()
    client = TestClient(_route_app(store, q))
    assert client.post("/v1/traces", content=b"\xff\xff\xff\xff", headers=PB).status_code == 400
    assert q.depth == 0
    q.close(1)


def test_batch_larger_than_the_queue_is_written_synchronously(hooks):
    store = MemorySpanStore()
    ran = []
    hooks.append(lambda p, s: ran.append(len(s)))
    q = SpanQueue(store, max_spans=2, flush_spans=1, flush_interval=60.0, on_written=ingest.run_hooks).start()
    client = TestClient(_route_app(store, q))
    resp = client.post("/v1/traces", content=BODY, headers=PB)
    assert resp.status_code == 200
    assert ran == [FULL_REQUEST_SPANS]  # stored and hooked in the request, as in sync mode
    assert store.get_trace("p1", AGENT_TRACE_ID) is not None
    assert q.depth == 0
    q.close(1)


# --------------------------------------------------------------------------- the app


def test_sync_is_the_default_and_builds_no_queue(tmp_path):
    assert Settings().otlp_ingest_mode == "sync"
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path}/s.db"))
    assert app.state.otlp_queue is None


def test_queued_mode_builds_a_started_queue_from_settings():
    settings = Settings(
        otlp_ingest_mode="queued",
        otlp_queue_max_spans=500,
        otlp_queue_flush_spans=50,
        otlp_queue_flush_interval_ms=250,
    )
    q = build_otlp_queue(settings, RecordingStore())
    try:
        assert (q.max_spans, q.flush_spans, q.flush_interval) == (500, 50, 0.25)
        assert q._thread.is_alive()
    finally:
        q.close(1)


def test_app_stop_drains_the_queue_and_metrics_show_it(tmp_path):
    token = "t" * 32
    settings = Settings(
        database_url=f"sqlite:///{tmp_path}/q.db",
        otlp_ingest_mode="queued",
        otlp_queue_flush_interval_ms=60_000,  # only the stop writes
        otlp_queue_drain_seconds=5,
        metrics_token=token,
    )
    app = create_app(settings)
    queue = app.state.otlp_queue
    with TestClient(app) as client:
        queue.offer("p-drain", _real_spans("p-drain"))
        body = client.get("/metrics", headers={"Authorization": f"Bearer {token}"}).text
        assert f"matrix_otlp_queue_spans {queue.depth}" in body
        assert f"matrix_otlp_queue_capacity_spans {settings.otlp_queue_max_spans}" in body
        assert queue.depth > 0
    assert queue.depth == 0  # lifespan shutdown wrote it
    assert app.state.span_store.get_trace("p-drain", AGENT_TRACE_ID) is not None


def test_the_api_stops_waiting_for_requests_in_time_to_drain_before_docker_kills_it(monkeypatch):
    """Z1 of ciclo 8, O1-01: uvicorn had no limit on the requests still running, so a slow stream held the lifespan
    shutdown (which writes the queued spans) past Docker's 10 s, and the SIGKILL lost them."""
    from pathlib import Path

    import uvicorn
    import yaml

    from matrix_server import cli

    seen = {}
    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: seen.update(kwargs))
    cli.run_api()
    grace = seen["timeout_graceful_shutdown"]
    assert grace == cli.API_REQUEST_GRACE_SECONDS

    compose = yaml.safe_load((Path(__file__).resolve().parents[2] / "deploy" / "compose.yaml").read_text())
    stop = compose["services"]["api"]["stop_grace_period"]
    # Requests, then the OTLP queue (whose close may take 1 s more to join its thread), then the gateway trace.
    drain = Settings().otlp_queue_drain_seconds
    assert int(stop.removesuffix("s")) > grace + (drain + 1) + drain


def _real_spans(project_id: str) -> list:
    from matrix_server.ingest.openinference import normalize
    from matrix_server.ingest.otlp import decode_request

    raw = decode_request(BODY, "application/x-protobuf")
    return [normalize(r, project_id, 100_000) for r in raw]


# --------------------------------------------------------------------------- ClickHouse


def test_queued_mode_uses_plain_inserts_on_clickhouse(monkeypatch):
    built = {}

    class Spy(ClickHouseSpanStore):
        def __init__(self, url, database, **kw):
            built.update(kw)

        def ensure_schema(self):
            pass

    monkeypatch.setattr("matrix_server.storage.spans.ClickHouseSpanStore", Spy)
    build_span_store(Settings(span_store="clickhouse", otlp_ingest_mode="queued"))
    assert built == {"async_insert": False}
    build_span_store(Settings(span_store="clickhouse"))
    assert built == {"async_insert": True}


def test_queue_writes_to_clickhouse():
    if not CLICKHOUSE_URL:
        pytest.skip("MATRIX_TEST_CLICKHOUSE_URL not set")
    store = ClickHouseSpanStore(CLICKHOUSE_URL, f"matrix_test_o1_{uuid.uuid4().hex[:10]}", async_insert=False)
    store.ensure_schema()
    try:
        project = f"proj-{uuid.uuid4().hex[:8]}"
        q = SpanQueue(store, max_spans=1000, flush_spans=1000, flush_interval=0.05).start()
        q.offer(project, _real_spans(project))
        _wait(lambda: q.depth == 0)
        q.close(1)
        summary, _ = store.get_trace(project, AGENT_TRACE_ID)
        assert summary.span_count == 5
    finally:
        store.drop_database()
