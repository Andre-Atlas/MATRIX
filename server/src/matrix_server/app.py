from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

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
from matrix_server.config import Settings, get_settings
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


def create_app(settings: Settings | None = None) -> FastAPI:
    app = FastAPI(title="MATRIX")
    settings = settings or get_settings()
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

    install_api_hooks(app.state.session_factory, app.state.span_store)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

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
