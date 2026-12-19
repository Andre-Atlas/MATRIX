"""Bounded in-memory queue for OTLP ingestion (O1, ciclo 8): `MATRIX_OTLP_INGEST_MODE=queued`.

The default ingestion mode (`sync`) answers `POST /v1/traces` only after the span store has the spans; on
ClickHouse that is `async_insert=1` with `wait_for_async_insert=1`, so every request waits for the server's
flush (~200 ms, C1 baseline in `docs/atlas/2026-12-19-ciclo7/c1-carga.md`). In `queued` mode the route still
decodes and validates the batch (so 400, 413 and `partial_success` answers are unchanged), puts the valid
spans here and answers 200 at once. One background thread writes the queue to the store by size
(`flush_spans`) or by age of the oldest batch (`flush_interval`), then runs the ingestion hooks (rules,
online evaluation) for every request batch it wrote, in arrival order.

Trade-off, accepted by whoever turns the mode on: what is in the queue when the process dies (SIGKILL, OOM,
crash) is lost, even though the exporter got a 200. A normal stop (SIGTERM) drains the queue for up to
`drain_seconds`. The queue is bounded: a batch that does not fit is refused whole (`QueueFull`, the route
answers 503 with `Retry-After`, which OTLP exporters retry), so memory never grows past `max_spans` spans
plus the request being decoded. A write that fails is retried with backoff (the queue keeps filling, and
answering 503 once full, meanwhile); after `RETRY_DELAYS` is spent the batch is dropped and counted.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from typing import Any

from matrix_server import metrics
from matrix_server.domain.spans import Span

logger = logging.getLogger(__name__)

# Seconds between write attempts of one flush: ~1 minute in all before the flush is dropped.
RETRY_DELAYS: tuple[float, ...] = (0.5, 1.0, 2.0, 4.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0)


class QueueFull(Exception):
    """The batch does not fit in the queue (or the queue is closing): answer 503, the exporter retries."""


class SpanQueue:
    def __init__(
        self,
        store: Any,
        *,
        max_spans: int,
        flush_spans: int,
        flush_interval: float,
        on_written: Callable[[str, list[Span]], None] | None = None,
        retry_delays: Sequence[float] = RETRY_DELAYS,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_spans < 1 or flush_spans < 1 or flush_interval <= 0:
            raise ValueError("max_spans and flush_spans must be >= 1 and flush_interval > 0")
        self.store = store
        self.max_spans = max_spans
        self.flush_spans = min(flush_spans, max_spans)
        self.flush_interval = flush_interval
        self._on_written = on_written
        self._retry_delays = tuple(retry_delays)
        self._sleep = sleep
        self._clock = clock
        self._cond = threading.Condition()
        # (arrival time, project id, spans) per accepted request, oldest first.
        self._batches: deque[tuple[float, str, list[Span]]] = deque()
        self._queued = 0  # spans in `_batches`
        self._writing = 0  # spans of the flush under way (they still take room until written or dropped)
        self._closing = False
        self._deadline: float | None = None
        self._thread = threading.Thread(target=self._run, name="otlp-span-queue", daemon=True)
        metrics.OTLP_QUEUE_CAPACITY.set(max_spans)
        self._publish()

    # ---- producer side (request threads)

    def start(self) -> SpanQueue:
        self._thread.start()
        return self

    @property
    def depth(self) -> int:
        """Spans accepted and not yet written (or dropped)."""
        with self._cond:
            return self._queued + self._writing

    def offer(self, project_id: str, spans: list[Span]) -> None:
        """Queue one request's spans, all or none; raises `QueueFull` when they do not fit."""
        if not spans:
            return
        count = len(spans)
        with self._cond:
            if self._closing or self._queued + self._writing + count > self.max_spans:
                metrics.record_otlp_queue_rejected(count)
                raise QueueFull
            self._batches.append((self._clock(), project_id, list(spans)))
            self._queued += count
            self._publish()
            # Wake the writer when the queue was empty (it then waits for the flush interval) or is full enough.
            if len(self._batches) == 1 or self._queued >= self.flush_spans:
                self._cond.notify_all()

    # ---- shutdown

    def close(self, timeout: float) -> int:
        """Stop taking spans and write what is queued, for up to `timeout` seconds. Returns the spans that
        were still queued at the deadline (dropped, counted with reason `shutdown`)."""
        with self._cond:
            self._closing = True
            self._deadline = self._clock() + max(timeout, 0.0)
            self._cond.notify_all()
        if self._thread.is_alive():
            self._thread.join(max(timeout, 0.0) + 1.0)
        with self._cond:
            left = self._queued
            self._batches.clear()
            self._queued = 0
            self._publish()
        if left:
            metrics.record_otlp_queue_dropped(left, "shutdown")
            logger.error("OTLP ingest queue: %d span(s) not written before shutdown", left)
        return left

    # ---- consumer side (the writer thread)

    def _publish(self) -> None:
        metrics.OTLP_QUEUE_SPANS.set(self._queued + self._writing)

    def _past_deadline(self) -> bool:
        return self._deadline is not None and self._clock() >= self._deadline

    def _take(self) -> list[tuple[float, str, list[Span]]] | None:
        """Wait until a flush is due, then take batches up to `flush_spans` spans (at least one batch).
        `None` once the queue is closing and empty, or closing past its deadline."""
        with self._cond:
            while True:
                if self._closing and (not self._batches or self._past_deadline()):
                    return None
                if self._batches:
                    age = self._clock() - self._batches[0][0]
                    if self._closing or self._queued >= self.flush_spans or age >= self.flush_interval:
                        break
                    self._cond.wait(self.flush_interval - age)
                else:
                    self._cond.wait()
            taken: list[tuple[float, str, list[Span]]] = []
            count = 0
            while self._batches and (not taken or count + len(self._batches[0][2]) <= self.flush_spans):
                batch = self._batches.popleft()
                taken.append(batch)
                count += len(batch[2])
            self._queued -= count
            self._writing = count
            self._publish()
            return taken

    def _done_writing(self) -> None:
        with self._cond:
            self._writing = 0
            self._publish()

    def _write(self, taken: list[tuple[float, str, list[Span]]]) -> None:
        spans = [span for _, _, batch in taken for span in batch]
        attempt = 0
        while True:
            started = self._clock()
            try:
                self.store.insert(spans)
            except Exception as exc:  # noqa: BLE001 - retried, then dropped and counted; no payload logged
                metrics.record_otlp_queue_flush("error", self._clock() - started)
                logger.error("OTLP ingest queue: span store insert failed: %s", type(exc).__name__)
                if attempt >= len(self._retry_delays) or self._past_deadline():
                    reason = "shutdown" if self._past_deadline() else "store_error"
                    metrics.record_otlp_queue_dropped(len(spans), reason)
                    logger.error("OTLP ingest queue: dropped %d span(s) (%s)", len(spans), reason)
                    self._done_writing()
                    return
                delay = self._retry_delays[attempt]
                if self._deadline is not None:
                    delay = min(delay, max(self._deadline - self._clock(), 0.0))
                attempt += 1
                self._sleep(delay)
                continue
            metrics.record_otlp_queue_flush("ok", self._clock() - started)
            break
        self._done_writing()
        if self._on_written is not None:
            for _, project_id, batch in taken:
                try:
                    self._on_written(project_id, batch)
                except Exception as exc:  # noqa: BLE001 - hooks never stop the writer
                    logger.error("OTLP ingest queue: hook failed: %s", type(exc).__name__)

    def _run(self) -> None:
        while True:
            try:
                taken = self._take()
                if taken is None:
                    return
                self._write(taken)
            except Exception as exc:  # noqa: BLE001 - the writer thread must outlive any bug in one flush
                logger.error("OTLP ingest queue: writer error: %s", type(exc).__name__)
                self._done_writing()
