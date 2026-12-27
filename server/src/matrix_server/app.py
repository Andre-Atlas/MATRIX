import logging
import threading
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool

from matrix_server import metrics_http, users
from matrix_server.api import (
    admin,
    annotations,
    artifacts,
    auth,
    benchmarks,
    blind_comparisons,
    data_sets,
    datasets,
    drift,
    egress,
    experiments,
    gateway,
    ingest,
    judge_calibrations,
    mlops,
    online_evals,
    playground,
    projects,
    prompts,
    query,
    rules,
    runs,
    safety,
    sandboxes,
    sweeps,
    synthetic,
    vectors,
)
from matrix_server.config import Settings, example_secret_warnings, get_settings
from matrix_server.gateway.router import GatewayRouter
from matrix_server.gateway.semantic_cache import SemanticCache, ollama_embedder
from matrix_server.gateway.tracing import GatewayTracer
from matrix_server.hooks import install_api_hooks
from matrix_server.ingest.queue import SpanQueue
from matrix_server.limits import BodyLimitMiddleware
from matrix_server.runs.store import build_metric_store
from matrix_server.storage.db import (
    CommitBeforeResponseMiddleware,
    init_db,
    make_engine,
    make_session_factory,
)
from matrix_server.storage.db_roles import superuser_warning
from matrix_server.storage.jobs import JobQuotaExceeded
from matrix_server.storage.spans import apply_span_retention, build_span_store

logger = logging.getLogger(__name__)

# Connections the API keeps open. With SQLAlchemy's five, a screen that makes a dozen calls at once closed most of them
# afterwards and paid for new ones on the next visit (a sixth of the API's time on the screens, measured on the Mac).
API_POOL_SIZE = 15

# `/ready` must answer before the orchestrator's probe gives up (compose: 3 s): ClickHouse gets this long.
READY_CLICKHOUSE_TIMEOUT_SECONDS = 2.0
# The database check runs alongside the ClickHouse ping and gets as long (Z1 of cycle 5): a database that
# stops answering on a connection already open (where `connect_timeout` does not apply) makes `/ready`
# answer 503 in time instead of hanging. On PostgreSQL the `SELECT 1` also carries a statement timeout.
READY_DATABASE_TIMEOUT_SECONDS = 2.0
READY_POSTGRES_STATEMENT_TIMEOUT_MS = 1500
# Database checks that may still be running at once (a stuck one keeps its slot until the driver gives
# up, bounded by the TCP keepalive / tcp_user_timeout settings of `make_engine`). Past it `/ready`
# answers 503 at once instead of starting one more thread.
READY_MAX_PENDING_DATABASE_CHECKS = 4


class _DatabaseCheck:
    """`SELECT 1` in a daemon thread of its own, so `/ready` waits for it at most a deadline."""

    def __init__(self, session_factory: Any, dialect: str, slots: threading.BoundedSemaphore) -> None:
        self._session_factory = session_factory
        self._dialect = dialect
        self._slots = slots
        self._done = threading.Event()
        self._error: BaseException | None = None
        self.started = False

    def start(self) -> None:
        if not self._slots.acquire(blocking=False):
            self._error = TimeoutError("earlier readiness checks are still waiting for the database")
            self._done.set()
            return
        self.started = True
        threading.Thread(target=self._run, name="matrix-ready-db", daemon=True).start()

    def _run(self) -> None:
        try:
            with self._session_factory() as session:
                if self._dialect == "postgresql":
                    # Per transaction only: the pooled connection keeps its own setting afterwards.
                    session.execute(text(f"SET LOCAL statement_timeout = {int(READY_POSTGRES_STATEMENT_TIMEOUT_MS)}"))
                session.execute(text("SELECT 1"))
        except BaseException as exc:  # noqa: BLE001 - reported to the waiting request
            self._error = exc
        finally:
            self._slots.release()
            self._done.set()

    def wait(self, deadline: float) -> str | None:
        """None when the check passed, otherwise the failure's kind (`timeout` or the error's type)."""
        if not self._done.wait(max(deadline - time.monotonic(), 0.0)):
            return "timeout"
        if self._error is not None:
            return type(self._error).__name__
        return None


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    yield
    # Queued OTLP ingestion (O1): on a normal stop, write what is queued for up to the drain time.
    queue = getattr(app.state, "otlp_queue", None)
    if queue is not None:
        await run_in_threadpool(queue.close, app.state.settings.otlp_queue_drain_seconds)
    # Gateway trace (X1): write the spans still queued, for up to the same drain time.
    gateway_router = getattr(app.state, "gateway_router", None)
    tracer = getattr(gateway_router, "tracer", None)
    if tracer is not None:
        await run_in_threadpool(tracer.close, app.state.settings.otlp_queue_drain_seconds)


def build_otlp_queue(settings: Settings, span_store: Any) -> SpanQueue | None:
    """The OTLP ingestion queue of `MATRIX_OTLP_INGEST_MODE=queued`, started; `None` in `sync` mode."""
    if settings.otlp_ingest_mode != "queued":
        return None
    return SpanQueue(
        span_store,
        max_spans=settings.otlp_queue_max_spans,
        flush_spans=settings.otlp_queue_flush_spans,
        flush_interval=settings.otlp_queue_flush_interval_ms / 1000.0,
        on_written=ingest.run_hooks,
    ).start()


def build_gateway_tracer(settings: Settings, span_store: Any) -> GatewayTracer | None:
    """The automatic trace of gateway chat calls (X1, ciclo 10); `None` with `MATRIX_GATEWAY_TRACE=false`."""
    if not settings.gateway_trace:
        return None
    return GatewayTracer(
        span_store,
        on_written=ingest.run_hooks,
        max_chars=settings.max_attribute_chars,
        max_pending=settings.gateway_trace_max_pending,
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    for message in example_secret_warnings(settings):
        logger.warning(message)
    docs = {} if settings.api_docs else {"docs_url": None, "redoc_url": None, "openapi_url": None}
    app = FastAPI(title="MATRIX", lifespan=_lifespan, **docs)
    app.state.settings = settings
    users.configure_hash_concurrency(settings.password_hash_concurrency)
    app.add_middleware(CommitBeforeResponseMiddleware)
    app.add_middleware(
        BodyLimitMiddleware,
        max_body_bytes=settings.max_body_bytes,
        max_json_body_bytes=settings.max_json_body_bytes,
        raw_upload_limit=settings.max_artifact_bytes,
    )

    engine = make_engine(settings.database_url, pool_size=API_POOL_SIZE)
    init_db(engine)  # dev/tests; production runs `alembic upgrade head` first (create_all is then a no-op)
    if warning := superuser_warning(engine):  # Ciclo 6, B1 (audit S-6): the API should not run as superuser
        logger.warning(warning)
    app.state.db_engine = engine
    app.state.session_factory = make_session_factory(engine)
    app.state.span_store = build_span_store(settings)
    apply_span_retention(app.state.span_store, settings.span_retention_days)
    app.state.otlp_queue = build_otlp_queue(settings, app.state.span_store)
    app.state.metric_store = build_metric_store(settings)
    app.state.gateway_router = GatewayRouter(
        tracer=build_gateway_tracer(settings, app.state.span_store),
        semantic_cache=(
            SemanticCache(
                embedder=ollama_embedder(app.state.session_factory), threshold=settings.gateway_semantic_threshold
            )
            if settings.gateway_semantic_enabled  # off means off, also for keys that were already set to semantic
            else None
        ),
    )

    install_api_hooks(
        app.state.session_factory,
        app.state.span_store,
        max_open_online_eval_jobs=settings.max_open_online_eval_jobs_per_project,
    )

    # Prometheus `/metrics` (M1, ciclo 7): 404 without MATRIX_METRICS_TOKEN, 401 with a wrong one. Added after
    # the other middlewares, so it is the outermost and also counts their answers (413).
    metrics_http.install(app, settings.metrics_token, app.state.session_factory, engine.dialect.name)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    ready_db_slots = threading.BoundedSemaphore(READY_MAX_PENDING_DATABASE_CHECKS)

    @app.get("/ready")
    def ready() -> JSONResponse:
        """Readiness (audit P-5): `SELECT 1` on the database and, when spans live in ClickHouse, its `/ping`
        (audit Z1-L13), both with short connection timeouts. The database check has its own deadline
        (`READY_DATABASE_TIMEOUT_SECONDS`, Z1 of cycle 5): past it the answer is 503. `/health` stays pure liveness. Public, so it
        names the dependencies and their state only, never the error. Sync: runs in the thread pool."""
        dependencies: dict[str, str] = {}
        engine = getattr(app.state, "db_engine", None)
        dialect = engine.dialect.name if engine is not None else ""
        check = _DatabaseCheck(app.state.session_factory, dialect, ready_db_slots)
        db_deadline = time.monotonic() + READY_DATABASE_TIMEOUT_SECONDS
        check.start()  # runs while ClickHouse is pinged below
        clickhouse: str | None = None
        if settings.span_store == "clickhouse":
            ping = getattr(app.state.span_store, "ping", None)
            try:
                reachable = callable(ping) and bool(ping(timeout=READY_CLICKHOUSE_TIMEOUT_SECONDS))
            except Exception:  # noqa: BLE001 - any failure means "not ready"
                reachable = False
            if not reachable:
                logger.warning("readiness: ClickHouse span store unreachable")
            clickhouse = "ok" if reachable else "unavailable"
        failure = check.wait(db_deadline)
        if failure is not None:
            logger.warning("readiness: database unavailable (%s)", failure)
        dependencies["database"] = "ok" if failure is None else "unavailable"
        if clickhouse is not None:
            dependencies["clickhouse"] = clickhouse
        ready_ = all(state == "ok" for state in dependencies.values())
        return JSONResponse(
            status_code=200 if ready_ else 503,
            content={"status": "ready" if ready_ else "unavailable", "dependencies": dependencies},
        )

    @app.exception_handler(JobQuotaExceeded)
    async def job_quota_exceeded(_request: Request, exc: JobQuotaExceeded) -> JSONResponse:
        # Audit S-2: a project cannot fill the shared job queue; it waits for its own jobs to finish.
        return JSONResponse(
            status_code=429,
            content={"detail": {"code": "job_quota_exceeded", "message": str(exc), "limit": exc.limit}},
            headers={"Retry-After": "30"},
        )

    # Routes are tried one by one in this order. The two that take the load come first: the gateway, last but two
    # before, spent a sixth of a call's processor time being looked for.
    for module in (
        ingest,
        gateway,
        admin,
        query,
        prompts,
        datasets,
        drift,
        experiments,
        annotations,
        rules,
        online_evals,
        judge_calibrations,
        blind_comparisons,
        synthetic,
        playground,
        egress,
        artifacts,
        data_sets,
        auth,
        projects,
        runs,
        sweeps,
        # modules merged from main (ADR-013; ported to require(...) in T3)
        safety,
        vectors,
        mlops,
        benchmarks,
        sandboxes,
    ):
        app.include_router(module.router)
    app.include_router(mlops.canonical_router)
    return app
