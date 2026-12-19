"""`/metrics` of the API and of the worker (M1, ciclo 7).

Closed by default (decision 2 of the cycle 7 plan): without `MATRIX_METRICS_TOKEN` the API answers 404, as
for any unknown path, and the worker opens no port at all. With it, `/metrics` asks for
`Authorization: Bearer <token>` and answers 401 otherwise; the token is compared in constant time. A token
shorter than `MIN_TOKEN_CHARS` is refused (the endpoint stays off and a warning is logged), so a guessable
value never opens it.

The body holds counts and timings only: no project, key, user, model name, path or error text.
"""

from __future__ import annotations

import hmac
import logging
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import case, func, select, text
from sqlalchemy.orm import Session, sessionmaker

from matrix_server import metrics
from matrix_server.storage.models import AuditLog, Job

log = logging.getLogger(__name__)

MIN_TOKEN_CHARS = 16
# The job-queue query of a scrape (PostgreSQL); past it the queue gauges are left out of that scrape.
JOB_QUEUE_STATEMENT_TIMEOUT_MS = 1000
# The audit action `scripts/backup.py` records (project-less, actor `system`) when a backup finishes (W1, ciclo 7).
BACKUP_ACTION = "platform.backup"
CACHE_HEADERS = {"Cache-Control": "no-store"}


def effective_token(token: str | None) -> str | None:
    """The token `/metrics` checks against, or None (endpoint off) when unset or too short."""
    if token is None or not token.strip():
        return None
    token = token.strip()
    if len(token) < MIN_TOKEN_CHARS:
        log.warning(
            "MATRIX_METRICS_TOKEN is shorter than %d characters: /metrics stays off; set a longer random token",
            MIN_TOKEN_CHARS,
        )
        return None
    return token


def authorized(header: str | None, token: str) -> bool:
    """`Authorization: Bearer <token>`, compared in constant time."""
    if not header:
        return False
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer":
        return False
    return hmac.compare_digest(value.strip().encode("utf-8"), token.encode("utf-8"))


# --------------------------------------------------------------------------- API: HTTP layer


class HttpMetricsMiddleware:
    """Pure ASGI middleware: counts every HTTP request by method, route template and status, and times it.
    The route is the template that matched (`/api/v1/runs/{run_id}`), never the raw path; a request no route
    matched is `unmatched`. Outermost, so answers of the body-limit middleware (413) count too."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        status = 500  # until the app starts an answer: an exception that escapes it becomes a 500
        metrics.HTTP_IN_FLIGHT.inc()

        async def send_with_status(message: dict) -> None:
            nonlocal status
            if message.get("type") == "http.response.start":
                status = int(message.get("status", 500))
            await send(message)

        try:
            await self.app(scope, receive, send_with_status)
        finally:
            metrics.HTTP_IN_FLIGHT.dec()
            _record_request(scope, status, time.perf_counter() - started)


@metrics.never_raise
def _record_request(scope: dict, status: int, elapsed: float) -> None:
    route = getattr(scope.get("route"), "path", None)
    # 404 and 405 count as `unmatched`: a scan of every route with every method then adds a handful of series,
    # not one per route (security review of M1).
    if status in (404, 405) or not (isinstance(route, str) and route.startswith("/")):
        route = "unmatched"
    method = metrics.bounded(scope.get("method", ""), metrics.HTTP_METHODS)
    status_label = str(status) if 100 <= status <= 599 else metrics.OVERFLOW
    metrics.HTTP_REQUESTS.inc(method=method, route=route, status=status_label)
    metrics.HTTP_DURATION.observe(elapsed, method=method, route=route)


# --------------------------------------------------------------------------- API: job queue


def _queue_snapshot(session_factory: sessionmaker[Session], dialect: str) -> tuple[dict, dict]:
    """Open jobs by (kind, state) and the wait of the oldest runnable queued job by kind, in one transaction.

    States: `queued` (runnable now), `scheduled` (queued with `run_after` in the future: a retry backoff or
    a periodic system job) and `running`."""
    now = datetime.now(UTC)
    counts: dict[tuple[str, ...], float] = {}
    ages: dict[tuple[str, ...], float] = {}
    seen: set[str] = set()
    with session_factory() as session:
        if dialect == "postgresql":
            session.execute(text(f"SET LOCAL statement_timeout = {int(JOB_QUEUE_STATEMENT_TIMEOUT_MS)}"))
        # Grouped by plain columns; "not yet runnable" is an aggregate, so PostgreSQL never has to match a
        # bound parameter between SELECT and GROUP BY.
        rows = session.execute(
            select(Job.kind, Job.status, func.count(), func.sum(case((Job.run_after > now, 1), else_=0)))
            .where(Job.status.in_(("queued", "running")))
            .group_by(Job.kind, Job.status)
        ).all()
        oldest = session.execute(
            select(Job.kind, func.min(Job.run_after))
            .where(Job.status == "queued", Job.run_after <= now)
            .group_by(Job.kind)
        ).all()
    for kind, status, n, not_yet in rows:
        label = metrics.job_kind_label(kind, seen)
        split = {"queued": int(n) - int(not_yet or 0), "scheduled": int(not_yet or 0)} if status == "queued" else {
            "running": int(n)
        }
        for job_state, count in split.items():
            if count:
                counts[(label, job_state)] = counts.get((label, job_state), 0.0) + float(count)
    for kind, run_after in oldest:
        if run_after is None:
            continue
        if run_after.tzinfo is None:  # SQLite hands back naive UTC
            run_after = run_after.replace(tzinfo=UTC)
        key = (metrics.job_kind_label(kind, seen),)
        ages[key] = max(ages.get(key, 0.0), max((now - run_after).total_seconds(), 0.0))
    return counts, ages


class JobQueueMetrics:
    """The queue gauges of one app, read from its database once per scrape (`matrix_jobs` and
    `matrix_jobs_oldest_queued_age_seconds`). Only the API serves them: the queue is shared, so N workers
    would report it N times. A failed read leaves both out of that scrape and counts in
    `matrix_metrics_collector_errors_total{collector="job_queue"}`."""

    def __init__(self, session_factory: sessionmaker[Session], dialect: str) -> None:
        self._session_factory = session_factory
        self._dialect = dialect
        self.counts = metrics.Gauge(
            "matrix_jobs",
            "Open jobs in the queue, by kind and state: queued (runnable now), scheduled (waiting for its "
            "run_after: a retry backoff or a periodic system job) and running.",
            ("kind", "state"),
        )
        self.ages = metrics.Gauge(
            "matrix_jobs_oldest_queued_age_seconds",
            "How long the oldest runnable queued job of each kind has waited since it became runnable.",
            ("kind",),
        )

    def metrics(self) -> list[metrics.Metric]:
        return [self.counts, self.ages]

    def render(self) -> list[str]:
        try:
            counts, ages = _queue_snapshot(self._session_factory, self._dialect)
        except Exception:  # noqa: BLE001 - the rest of the scrape still answers
            log.warning("metrics: the job queue could not be read for this scrape")
            metrics.COLLECTOR_ERRORS.inc(collector="job_queue")
            return [*self.counts.header(), *self.ages.header()]
        lines = self.counts.header()
        lines += [f"matrix_jobs{metrics.labels_text(self.counts.labelnames, k)} {metrics.format_value(v)}"
                  for k, v in sorted(counts.items())]
        lines += self.ages.header()
        lines += [f"matrix_jobs_oldest_queued_age_seconds{metrics.labels_text(self.ages.labelnames, k)} "
                  f"{metrics.format_value(v)}" for k, v in sorted(ages.items())]
        return lines


# --------------------------------------------------------------------------- API: last backup


def _last_backup(session_factory: sessionmaker[Session], dialect: str) -> float | None:
    """When the newest backup recorded by `scripts/backup.py` finished (epoch seconds), or None."""
    with session_factory() as session:
        if dialect == "postgresql":
            session.execute(text(f"SET LOCAL statement_timeout = {int(JOB_QUEUE_STATEMENT_TIMEOUT_MS)}"))
        newest = session.execute(
            select(func.max(AuditLog.ts)).where(AuditLog.action == BACKUP_ACTION, AuditLog.project_id.is_(None))
        ).scalar_one_or_none()
    if newest is None:
        return None
    if newest.tzinfo is None:  # SQLite hands back naive UTC
        newest = newest.replace(tzinfo=UTC)
    return newest.timestamp()


class BackupMetrics:
    """`matrix_backup_last_success_timestamp_seconds`, read from the audit log once per scrape (W1, ciclo 7).
    `make backup` records each finished backup there (`platform.backup`, no project); with none recorded the
    gauge has no sample. A failed read counts in `matrix_metrics_collector_errors_total{collector="backup"}`."""

    def __init__(self, session_factory: sessionmaker[Session], dialect: str) -> None:
        self._session_factory = session_factory
        self._dialect = dialect
        self.last = metrics.Gauge(
            "matrix_backup_last_success_timestamp_seconds",
            "When the newest backup recorded by make backup finished, since the Unix epoch, in seconds.",
        )

    def metrics(self) -> list[metrics.Metric]:
        return [self.last]

    def render(self) -> list[str]:
        try:
            newest = _last_backup(self._session_factory, self._dialect)
        except Exception:  # noqa: BLE001 - the rest of the scrape still answers
            log.warning("metrics: the last backup could not be read for this scrape")
            metrics.COLLECTOR_ERRORS.inc(collector="backup")
            return self.last.header()
        if newest is None:
            return self.last.header()
        return [*self.last.header(), f"{self.last.name} {metrics.format_value(newest)}"]


def install(app: Any, token: str | None, session_factory: sessionmaker[Session], dialect: str) -> None:
    """Add the HTTP middleware and the `/metrics` route to the API. Without a valid token the route answers
    404 (the same body as any unknown path) and is left out of the OpenAPI schema."""
    token = effective_token(token)
    app.add_middleware(HttpMetricsMiddleware)
    queue = JobQueueMetrics(session_factory, dialect)
    app.state.job_queue_metrics = queue
    backup = BackupMetrics(session_factory, dialect)

    if token is None:
        return  # no route at all: every method on /metrics answers 404, as for any unknown path

    @app.get("/metrics", include_in_schema=False)
    def prometheus_metrics(request: Request) -> Response:
        if not authorized(request.headers.get("authorization"), token):
            return JSONResponse(
                status_code=401,
                content={"detail": "invalid or missing metrics token"},
                headers={"WWW-Authenticate": "Bearer", **CACHE_HEADERS},
            )
        body = metrics.render(metrics.COMMON, metrics.API, [queue, backup])
        return Response(content=body, media_type=metrics.CONTENT_TYPE, headers=CACHE_HEADERS)


# --------------------------------------------------------------------------- worker


def worker_body() -> str:
    return metrics.render(metrics.COMMON, metrics.WORKER)


class _WorkerHandler(BaseHTTPRequestHandler):
    server_version = "matrix-worker"
    sys_version = ""
    timeout = 10  # a client that stalls does not keep a thread forever
    token: str | None = None
    body: Callable[[], str] = staticmethod(worker_body)

    def _answer(self, status: int, body: bytes, content_type: str, extra: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in (extra or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        token = type(self).token
        if path != "/metrics" or token is None:
            self._answer(404, b'{"detail":"Not Found"}', "application/json")
            return
        if not authorized(self.headers.get("Authorization"), token):
            self._answer(
                401, b'{"detail":"invalid or missing metrics token"}', "application/json",
                {"WWW-Authenticate": "Bearer"},
            )
            return
        self._answer(200, type(self).body().encode("utf-8"), metrics.CONTENT_TYPE)

    do_HEAD = do_GET

    def _not_allowed(self) -> None:
        self._answer(405, b'{"detail":"Method Not Allowed"}', "application/json", {"Allow": "GET, HEAD"})

    do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _not_allowed

    def log_message(self, format: str, *args: Any) -> None:
        return


# Connections the worker's `/metrics` serves at once; more are closed at once. A scrape is rare and short, so
# a client that trickles its request (the read timeout is per read) can hold at most these threads.
WORKER_MAX_CONNECTIONS = 4


class _BoundedHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._slots = threading.BoundedSemaphore(WORKER_MAX_CONNECTIONS)

    def process_request(self, request: Any, client_address: Any) -> None:
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._slots.release()
            raise

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


def start_worker_server(token: str | None, host: str, port: int) -> ThreadingHTTPServer | None:
    """Serve the worker's `/metrics` on `host:port` in a daemon thread. None (nothing listens) without a valid
    token, or when the port cannot be bound: the worker keeps running jobs either way."""
    token = effective_token(token)
    if token is None:
        return None
    handler = type("WorkerMetricsHandler", (_WorkerHandler,), {"token": token})
    try:
        server = _BoundedHTTPServer((host, port), handler)
    except OSError as exc:
        log.error("worker /metrics could not listen on %s:%d (%s); metrics stay off", host, port, type(exc).__name__)
        return None
    threading.Thread(target=server.serve_forever, name="worker-metrics", daemon=True).start()
    log.info("worker /metrics listening on %s:%d", host, server.server_address[1])
    return server
