import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from matrix_server import users
from matrix_server.api import (
    admin,
    annotations,
    artifacts,
    auth,
    benchmarks,
    data_sets,
    datasets,
    egress,
    experiments,
    gateway,
    ingest,
    judge_calibrations,
    mlops,
    online_evals,
    projects,
    prompts,
    query,
    rules,
    runs,
    safety,
    sandboxes,
    sweeps,
    vectors,
)
from matrix_server.config import Settings, example_secret_warnings, get_settings
from matrix_server.gateway.router import GatewayRouter
from matrix_server.hooks import install_api_hooks
from matrix_server.limits import BodyLimitMiddleware
from matrix_server.runs.store import build_metric_store
from matrix_server.storage.db import (
    CommitBeforeResponseMiddleware,
    init_db,
    make_engine,
    make_session_factory,
)
from matrix_server.storage.jobs import JobQuotaExceeded
from matrix_server.storage.spans import build_span_store

logger = logging.getLogger(__name__)

# `/ready` must answer before the orchestrator's probe gives up (compose: 3 s): ClickHouse gets this long.
READY_CLICKHOUSE_TIMEOUT_SECONDS = 2.0


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    for message in example_secret_warnings(settings):
        logger.warning(message)
    docs = {} if settings.api_docs else {"docs_url": None, "redoc_url": None, "openapi_url": None}
    app = FastAPI(title="MATRIX", **docs)
    app.state.settings = settings
    users.configure_hash_concurrency(settings.password_hash_concurrency)
    app.add_middleware(CommitBeforeResponseMiddleware)
    app.add_middleware(
        BodyLimitMiddleware,
        max_body_bytes=settings.max_body_bytes,
        max_json_body_bytes=settings.max_json_body_bytes,
        raw_upload_limit=settings.max_artifact_bytes,
    )

    engine = make_engine(settings.database_url)
    init_db(engine)  # dev/tests; production runs `alembic upgrade head` first (create_all is then a no-op)
    app.state.db_engine = engine
    app.state.session_factory = make_session_factory(engine)
    app.state.span_store = build_span_store(settings)
    app.state.metric_store = build_metric_store(settings)
    app.state.gateway_router = GatewayRouter()

    install_api_hooks(
        app.state.session_factory,
        app.state.span_store,
        max_open_online_eval_jobs=settings.max_open_online_eval_jobs_per_project,
    )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    def ready() -> JSONResponse:
        """Readiness (audit P-5): `SELECT 1` on the database and, when spans live in ClickHouse, its `/ping`
        (audit Z1-L13), both with short connection timeouts. `/health` stays pure liveness. Public, so it
        names the dependencies and their state only, never the error. Sync: runs in the thread pool."""
        dependencies: dict[str, str] = {}
        try:
            with app.state.session_factory() as session:
                session.execute(text("SELECT 1"))
            dependencies["database"] = "ok"
        except Exception as exc:  # noqa: BLE001 - any failure means "not ready"
            logger.warning("readiness: database unavailable (%s)", type(exc).__name__)
            dependencies["database"] = "unavailable"
        if settings.span_store == "clickhouse":
            ping = getattr(app.state.span_store, "ping", None)
            try:
                reachable = callable(ping) and bool(ping(timeout=READY_CLICKHOUSE_TIMEOUT_SECONDS))
            except Exception:  # noqa: BLE001 - any failure means "not ready"
                reachable = False
            if not reachable:
                logger.warning("readiness: ClickHouse span store unreachable")
            dependencies["clickhouse"] = "ok" if reachable else "unavailable"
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

    for module in (
        ingest,
        admin,
        query,
        prompts,
        datasets,
        experiments,
        annotations,
        rules,
        online_evals,
        judge_calibrations,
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
        gateway,
        mlops,
        benchmarks,
        sandboxes,
    ):
        app.include_router(module.router)
    app.include_router(mlops.canonical_router)
    return app
