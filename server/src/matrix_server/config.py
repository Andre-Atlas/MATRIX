from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MATRIX_")

    database_url: str = "sqlite:///./matrix.db"
    # Role that owns the schema (Ciclo 6, B1; audit S-6). Used only by Alembic (`migrations/env.py`) and by
    # `matrix-db-roles`, never by the API or the worker, which connect with `database_url` (on PostgreSQL a
    # role without SUPERUSER, CREATEROLE or CREATEDB that owns nothing). Unset: Alembic uses `database_url`.
    migration_database_url: str | None = None
    # Serve `/docs`, `/redoc` and `/openapi.json` (MATRIX_API_DOCS=1). Off by default (audit S-8): the schema
    # lists every route and is public. `make dev-api` turns it on; the compose stack keeps it off.
    api_docs: bool = False
    span_store: Literal["memory", "clickhouse"] = "memory"
    clickhouse_url: str = "http://localhost:8123"
    clickhouse_database: str = "matrix"
    # Days a span is kept in ClickHouse, counted from its start; older ones are DELETED for good (docs/retention.md).
    # Unset or empty (default): kept forever. Applied by the API when it starts. At least 7, so that a typo cannot
    # wipe the recent traces.
    span_retention_days: int | None = Field(default=None, ge=7, le=3650)
    admin_token: str | None = None
    # Every request body (OTLP ingest included) is bounded by max_body_bytes; the JSON API
    # (/api/v1/*) by the smaller max_json_body_bytes. Larger bodies get 413.
    max_body_bytes: int = 10_000_000
    max_json_body_bytes: int = 2_000_000
    max_attribute_chars: int = 100_000
    # Bound on the decoded attribute size of one request (resource/scope attributes are copied
    # into each span): max_normalized_factor x max_body_bytes, else 413.
    max_normalized_factor: int = 4
    # OTLP ingestion mode (O1, ciclo 8; docs/otlp-ingest.md). `sync` (default): `POST /v1/traces` answers after the
    # span store has the spans (on ClickHouse, after its async-insert flush, ~200 ms). `queued`: it answers once
    # the batch is decoded and in a bounded in-memory queue that a background thread writes by size or time;
    # a full queue answers 503. Spans still in the queue are lost if the process dies.
    otlp_ingest_mode: Literal["sync", "queued"] = "sync"
    otlp_queue_max_spans: int = Field(default=100_000, ge=1)
    otlp_queue_flush_spans: int = Field(default=10_000, ge=1)
    otlp_queue_flush_interval_ms: int = Field(default=1000, ge=10, le=60_000)
    # On SIGTERM, how long the API keeps writing the queue before dropping what is left. The gateway trace then
    # gets as long again, after up to 10 s for the requests still running (`cli.API_REQUEST_GRACE_SECONDS`):
    # 10 s + twice this must stay below the compose `stop_grace_period` of the api (30 s), or SIGKILL comes first.
    otlp_queue_drain_seconds: float = Field(default=5, ge=0, le=100)
    # Automatic trace of gateway chat calls (X1, ciclo 10; docs/gateway-trace.md): one LLM span per call in the
    # caller's project, written by a background thread. A virtual key can turn its own off (`trace_mode`).
    gateway_trace: bool = True
    # G2, ciclo 11: cosine threshold of the semantic cache (opt-in per virtual key); measured, see docs/semantic-cache.md.
    gateway_semantic_threshold: float = Field(default=0.95, ge=0.0, le=1.0)
    # OFF until a threshold is shown safe: with the local all-minilm no threshold avoided every wrong hit on the
    # Portuguese pairs (docs/semantic-cache.md), so a key cannot ask for `cache_mode: semantic` unless the operator
    # turns this on knowing that.
    gateway_semantic_enabled: bool = False
    gateway_trace_max_pending: int = Field(default=10_000, ge=1)

    # Training runs (contract G1): caps on accepted metric point writes per run and per key.
    max_points_per_run: int = 50_000_000
    max_points_per_key: int = 10_000_000
    # Runs per project (POST /runs answers 409 beyond it; delete runs to make room) and runs in the
    # `running` state per project (429 beyond it, until some finish or the reaper fails them).
    max_runs_per_project: int = 100_000
    max_active_runs_per_project: int = 1000

    # Job queue (ADR-003, audit S-2 and P-7). Open (`queued` or `running`) jobs a project may have from
    # the routes that start work (`jobs.QUOTA_KINDS`: benchmarks, sandboxes, experiments, model
    # evaluations, safety scans); 429 beyond it.
    max_open_jobs_per_project: int = Field(default=200, ge=1)
    # Open `online_eval.score` jobs a project may have (Ciclo 5, S1). They stay out of the quota above
    # (review H1: a scoring backlog must not lock users out of starting work), so they get their own
    # cap: past it, ingestion goes on and new samples are skipped (logged with a count) until the
    # worker catches up. Spans skipped this way are not scored later.
    max_open_online_eval_jobs_per_project: int = Field(default=2000, ge=1)
    # Worker process (`matrix-worker`): job slots run at once, each in its own thread and lease. The
    # worker sizes its database pool from them (3 connections per slot); for more, `--scale worker=N`.
    worker_slots: int = Field(default=2, ge=1, le=16)
    # One extra slot that only takes the short system jobs (`runs.reaper`, `artifacts.gc`,
    # `webhooks.deliver`), so long jobs never hold them back. Turn off on dedicated workers.
    worker_system_slot: bool = True
    # Comma-separated job kinds the general slots take (empty: all), e.g. to run benchmarks on their
    # own `--scale`d worker service.
    worker_kinds: str = ""
    # Job lease (audit P-8): a worker killed without warning leaves its job `running` until the lease
    # expires; the heartbeat renews it every third of this. Lower = faster recovery after SIGKILL.
    worker_lease_seconds: float = Field(default=300, ge=15)
    # On SIGTERM the slots finish their jobs; after this many seconds the rest go back to the queue.
    # Keep it below the compose `stop_grace_period` (120s), or SIGKILL comes first.
    worker_shutdown_seconds: float = Field(default=100, ge=1)
    # Liveness file the compose healthcheck reads (`python -m matrix_server.workers.health`, audit P-5).
    worker_health_file: str = "/tmp/matrix-worker.alive"

    # Prometheus `/metrics` of the API and the worker (M1, ciclo 7). Off without it (the API answers 404, the
    # worker opens no port); with it, `Authorization: Bearer <token>` is required (401 otherwise). Shorter
    # than 16 characters counts as unset. Names and labels: docs/metrics.md.
    metrics_token: str | None = None
    # Where the worker serves its `/metrics` (only with `metrics_token`). This machine only by default (R2 of
    # ciclo 8, M1-L1): `make worker-host` no longer listens on the local network. The compose sets `0.0.0.0` so
    # Prometheus reaches the worker over the compose network; the port is not published there.
    worker_metrics_host: str = "127.0.0.1"
    worker_metrics_port: int = Field(default=9464, ge=1, le=65535)

    # Users and web sessions (ADR-006, contract G0 section 1).
    session_idle_ttl_seconds: int = 7 * 24 * 3600
    session_absolute_ttl_seconds: int = 30 * 24 * 3600
    # The same two limits for a session the user asked to keep ("Keep me signed in", ADR-025).
    session_remember_idle_ttl_seconds: int = Field(default=90 * 24 * 3600, ge=60)
    session_remember_absolute_ttl_seconds: int = Field(default=365 * 24 * 3600, ge=60)
    # Whether any logged-in user may create projects (POST /api/v1/projects).
    allow_project_creation: bool = True
    # Projects one user may own through POST /api/v1/projects (K2, audit Z1-M4 of cycle 4): every quota
    # above is per project, so without this cap a user could get around them by creating projects.
    # Counted over the projects the user owns that a user created (an owner who hands a project over
    # passes its slot to the new owner); projects the admin creates (admin API, `matrix-admin` CLI) never
    # count. 403 `project_limit_reached` at the cap; deleting a project frees a slot.
    max_projects_per_user: int = Field(default=5, ge=1)
    # Header carrying the real client IP, set (overwritten) by a trusted reverse proxy such as the
    # Next.js server, e.g. "X-Forwarded-For" or "X-Real-IP". Off by default: the socket peer is used.
    # With a comma-separated list the rightmost entry (the one the trusted proxy saw) is taken.
    # Honoured ONLY when the socket peer is inside `trusted_proxies`.
    trusted_proxy_header: str | None = None
    # Comma-separated CIDRs (or addresses) of the reverse proxies allowed to set
    # `trusted_proxy_header`, e.g. "172.16.0.0/12,10.0.0.0/8,192.168.0.0/16" for a compose network.
    # Empty (default): the header is never trusted. Peers in this list (and private/loopback peers)
    # are never treated as the client's real IP for the per-IP login lock.
    trusted_proxies: str = ""
    # Concurrent argon2 operations per process (each needs 64 MiB); excess waits, then 503.
    password_hash_concurrency: int = 4

    # Artifact store (ADR-007, contract G0 section 2). Raw upload routes are exempt from the JSON
    # body limit and bounded by max_artifact_bytes instead (limits.py).
    artifact_backend: Literal["local", "s3"] = "local"
    artifact_local_dir: str = "./artifacts"
    s3_endpoint: str | None = None
    s3_public_endpoint: str | None = None
    s3_bucket: str = "matrix-artifacts"
    s3_region: str = "us-east-1"
    s3_access_key: str | None = None
    s3_secret_key: str | None = None
    s3_auto_create_bucket: bool = False
    # Trust the S3 server's verification of x-amz-checksum-sha256 for presigned uploads above
    # verify_hash_max_bytes (AWS S3, MinIO). Off: such uploads are refused at complete (audit S11).
    s3_trust_checksum: bool = False
    max_artifact_bytes: int = 5 * 1024**3
    project_quota_bytes: int = 50 * 1024**3
    verify_hash_max_bytes: int = 256 * 1024**2
    artifact_url_ttl_seconds: int = 3600
    # File data-sets (contract G3 section 2): files per version (MATRIX_DATA_SET_MAX_FILES). A manifest
    # is also bounded by `max_body_bytes` (about 150 bytes per entry), whichever is reached first.
    data_set_max_files: int = 100_000
    # Manifest rows (files of every version) one project may hold in total (MATRIX_DATA_SET_MAX_PROJECT_FILES,
    # audit S-3): 413 beyond it; deleting data-sets frees rows. ~370 bytes of database per row.
    data_set_max_project_files: int = Field(default=500_000, ge=1)

    # Sandboxes (ADR-010, T7): operator image allowlist and default container resource limits.
    # First image = the default of the `docker` backend. The second is the Inspect image built by `make
    # sandbox-image` (`sandboxes.inspect_engine.DEFAULT_INSPECT_IMAGE`; a test keeps them equal): without
    # it the `inspect` backend answered 422 with the default configuration (audit P-3).
    sandbox_images: str = "python:3.12-slim,matrix-sandbox-inspect:0.3.293"
    sandbox_pids_limit: int = 128
    sandbox_memory: str = "512m"
    sandbox_cpus: float = 1.0

    # `/vectors/projection` and `/vectors/drift` (embeddings + clustering, audit S-4): a result is reused for
    # this many seconds per project and parameters (MATRIX_VECTOR_CACHE_SECONDS; 0 = no cache). New traces
    # show up after at most this long.
    vector_cache_seconds: float = Field(default=30.0, ge=0)

    # Registry webhooks & Dataset versioning (T6, contract G3).
    # MATRIX_SECRET_KEY is required to encrypt webhook secrets at rest (Fernet).
    secret_key: str | None = None
    # Cap on items materialized per dataset commit (O(n) rows in dataset_commit_items).
    max_dataset_commit_items: int = 10_000

    @field_validator("span_retention_days", mode="before")
    @classmethod
    def _empty_retention_is_forever(cls, value: object) -> object:
        """The compose always passes the variable, empty when `deploy/.env` does not set it."""
        return None if isinstance(value, str) and not value.strip() else value


_EXAMPLE_SECRETS = frozenset({"change-me", "changeme"})  # the placeholders of deploy/.env.example


def _url_password(url: str) -> str | None:
    try:
        return make_url(url).password
    except Exception:  # noqa: BLE001 - not a URL we can read: nothing to report
        return None


def example_secret_warnings(settings: Settings) -> list[str]:
    """Messages (the variable name, never the value) for secrets still set to the placeholder of
    `deploy/.env.example` (audit S-6). Reported, not refused: `make verify-local` and quick starts run with them."""
    found: list[str] = []
    for var, value in (
        ("MATRIX_DATABASE_URL", _url_password(settings.database_url)),
        ("MATRIX_CLICKHOUSE_URL", _url_password(settings.clickhouse_url)),
        ("MATRIX_ADMIN_TOKEN", settings.admin_token),
        ("MATRIX_SECRET_KEY", settings.secret_key),
        ("MATRIX_METRICS_TOKEN", settings.metrics_token),
    ):
        if value and value.strip().lower() in _EXAMPLE_SECRETS:
            found.append(f"{var} still holds the example placeholder from deploy/.env.example; set a real secret")
    return found


@lru_cache
def get_settings() -> Settings:
    return Settings()
