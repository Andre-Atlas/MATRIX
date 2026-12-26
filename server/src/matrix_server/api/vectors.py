"""Vector Projection and Drift Monitoring API (Module 5)."""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from matrix_server import audit
from matrix_server.auth import Principal, Role, require
from matrix_server.domain.spans import SpanKind
from matrix_server.egress.local_models import (
    aggregate_success_audit,
    get_local_model_settings,
    log_unrecorded_successes,
    resolve_local_model_base_url,
)
from matrix_server.gateway.local_gate import local_model_gate
from matrix_server.gateway.router import ProviderBusyError
from matrix_server.storage.spans import SpanStore
from matrix_server.vectors.drift import (
    DriftMetrics,
    DriftReport,
    compute_drift_report,
)
from matrix_server.vectors.embeddings import embed_texts
from matrix_server.vectors.projection import (
    DEFAULT_EMBEDDING_LABEL,
    DEFAULT_PROJECTION_ENGINE,
    ClusterSummary,
    DocumentItem,
    EngineUnavailable,
    HDBSCANClusterEngine,
    QueryItem,
    VectorPoint,
    cluster_embeddings,
    is_blank_text,
    run_vector_projection,
)
from matrix_server.vectors.response_cache import VectorResponseCache

logger = logging.getLogger("matrix_server.api.vectors")

router = APIRouter(prefix="/api/v1/vectors", tags=["vectors"])



MIN_PROJECTION_TEXTS = 6
MIN_DRIFT_REFERENCE = 5
MIN_DRIFT_PRODUCTION = 3


class LocalModelUnavailable(BaseModel):
    """The local embedding model is not answering; the hash fallback is demo-only (AND-134)."""

    reason: str


class InsufficientData(BaseModel):
    """What a vector view still needs before it can show real data (AND-134)."""

    what: str
    required: int
    available: int
    missing: int


class VectorProjectionMetadata(BaseModel):
    total_points: int
    total_queries: int
    total_documents: int
    total_gaps: int
    gap_ratio: float
    engine: str = "pca-lite"
    embedding: str = "hash-3gram (demo)"
    simulated: bool = True


class VectorProjectionResponse(BaseModel):
    points: list[VectorPoint]
    clusters: list[ClusterSummary]
    metadata: VectorProjectionMetadata
    engine: str = "pca-lite"
    embedding: str = "hash-3gram (demo)"
    simulated: bool = True
    # AND-134: with too few real texts the answer is "insufficient data" (how many are missing), never invented points.
    insufficient_data: InsufficientData | None = None
    # AND-134: set when the local embedding model is down; the hash embedding is only served with `?demo=true`.
    unavailable: str | None = None


# --- Helpers for Span Extraction and Synthetic Fallbacks ---


def _span_text(span: Any) -> str | None:
    """What the span was asked. Gateway spans keep the call as `input_messages` and leave `input` empty, so without
    this the map and the drift never saw the traffic that goes through the gateway: the last user message stands in."""
    if not is_blank_text(span.input):
        return span.input
    for message in reversed(span.input_messages or []):
        if message.role == "user" and not is_blank_text(message.content):
            return message.content
    return None


def _extract_items_from_spans(
    store: SpanStore,
    project_id: str,
    max_traces: int = 100,
    max_items: int = 400,
) -> tuple[list[QueryItem], list[DocumentItem]]:
    """Extracts a bounded set of queries and retrieved documents from stored project spans."""
    traces, _ = store.list_traces(project_id=project_id, limit=max_traces)
    if not traces:
        return [], []
    by_trace = store.get_traces_batch(project_id, [t.trace_id for t in traces])
    queries: list[QueryItem] = []
    documents: list[DocumentItem] = []

    for t in traces:
        if len(queries) + len(documents) >= max_items:
            break
        res = by_trace.get(t.trace_id)
        if not res:
            continue
        summary, spans = res

        # Average trace score if present (TraceSummary.scores maps metric name -> float)
        avg_score: float | None = None
        if summary.scores:
            # Real and simulated (heuristic judge) scores are never averaged together (E2).
            real = [float(v) for k, v in summary.scores.items() if k not in summary.simulated_scores]
            vals = real or [float(v) for v in summary.scores.values()]
            if vals:
                avg_score = sum(vals) / len(vals)

        for s in spans:
            if len(queries) + len(documents) >= max_items:
                break
            # Extract query from LLM/CHAIN/AGENT root spans
            # Z1-L8: a blank input or document has nothing to embed and no place on the map
            text = _span_text(s)
            if text is not None and (
                s.kind in (SpanKind.LLM, SpanKind.CHAIN, SpanKind.AGENT) or not s.parent_span_id
            ):
                queries.append(
                    QueryItem(
                        id=f"q-{s.span_id}",
                        text=text,
                        score=avg_score,
                        trace_id=s.trace_id,
                        timestamp=s.start_time.isoformat(),
                    )
                )

            # Extract documents from RETRIEVER spans or span.documents
            for doc in s.documents:
                if len(queries) + len(documents) >= max_items:
                    break
                if is_blank_text(doc.content):
                    continue
                documents.append(
                    DocumentItem(
                        id=f"doc-{doc.id or s.span_id}",
                        text=doc.content,
                        score=doc.score,
                        trace_id=s.trace_id,
                        timestamp=s.start_time.isoformat(),
                    )
                )

    return queries, documents



# --- Endpoints ---


# The vector routes hold their gate slot for the whole body (span reads, projection, every embedding
# batch), so a project runs at most this many of them at once (review M2).
VECTOR_ROUTES_PER_PROJECT = 1


async def _off_loop[T](project_id: str, fn: Callable[..., T], *args: Any) -> T:
    """Run a vector route's body off the event loop. When a local model server is configured the
    body may embed with it, so it goes through the same gate as the gateway (audit R-1 gap c):
    global and per-project caps, bounded wait, 429 when saturated. Otherwise the shared pool."""
    if resolve_local_model_base_url() is None:
        return await run_in_threadpool(fn, *args)
    try:
        return await local_model_gate().call(project_id, fn, *args, lane="vectors", lane_cap=VECTOR_ROUTES_PER_PROJECT)
    except ProviderBusyError as exc:
        raise HTTPException(
            status_code=429,
            detail={"code": "local_model_busy", "message": str(exc), "retry_after": exc.retry_after},
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc


# --- Short-lived cache and audit summary (audit S-4) ---


def _cache_ttl(request: Request) -> float:
    return float(getattr(request.app.state.settings, "vector_cache_seconds", 0) or 0)


def _cache(request: Request) -> VectorResponseCache:
    cache = getattr(request.app.state, "vector_cache", None)
    if cache is None:
        cache = request.app.state.vector_cache = VectorResponseCache()
    return cache


def _cache_key(project_id: str, route: str, *params: Any) -> tuple:
    """Project id first, then the route and every parameter that changes the computation, plus the
    embedding setup (a changed local model or endpoint must not serve the old answer)."""
    return VectorResponseCache.key(
        project_id, route, *params, resolve_local_model_base_url(), get_local_model_settings().local_embed_model
    )


def _record_embed_summary(request: Request, principal: Principal, route: str, requests: int) -> None:
    """One audit row for the embedding calls a computation made (their successes are not audited one by
    one under `aggregate_success_audit`; failures and refusals still are)."""
    if not requests:
        return
    session = request.app.state.session_factory()
    try:
        audit.record(
            session,
            action="vectors.embed",
            project_id=principal.project_id,
            actor_kind=principal.actor_kind,
            actor_id=principal.actor_id,
            target="local-model",
            detail={"purpose": "embedding", "local": True, "requests": requests, "route": route},
        )
        session.commit()
    except Exception as exc:  # noqa: BLE001 - logged at ERROR with the traceback by the helper below
        session.rollback()
        # Z1-L2: those calls have no audit row of their own; losing the summary is not a mere warning.
        log_unrecorded_successes(
            requests, action="vectors.embed", project_id=principal.project_id, route=route, error=exc
        )
    finally:
        session.close()


@contextlib.contextmanager
def _summarized_embeddings(request: Request, principal: Principal, route: str) -> Iterator[None]:
    """Count the computation's successful embedding calls and write their summary row on every exit,
    including when a later step raises (those calls got no `egress.request` row of their own)."""
    with aggregate_success_audit() as tally:
        try:
            yield
        finally:
            _record_embed_summary(request, principal, route, tally.requests)


@router.get("/projection", response_model=VectorProjectionResponse)
async def get_vector_projection(
    request: Request,
    principal: Annotated[Principal, Depends(require(Role.VIEWER))],
    limit: int = Query(default=100, ge=1, le=1000),
    cluster: int | None = Query(default=None),
    kind: Literal["query", "document", "gap"] | None = Query(default=None),
    demo: bool = Query(default=False, description="Allow the hash-3gram demo embedding when the local model is down."),
) -> VectorProjectionResponse:
    """Returns 2D and 3D vector coordinates, cluster assignments, and knowledge gaps. The computation is
    cached briefly per project (`MATRIX_VECTOR_CACHE_SECONDS`); `limit`, `cluster` and `kind` only filter it."""
    cached = _cache(request).get(_cache_key(principal.project_id, "projection", demo), _cache_ttl(request))
    if cached is not None:
        return _projection_response(cached, limit, cluster, kind)
    return await _off_loop(principal.project_id, _vector_projection, request, principal, limit, cluster, kind, demo)


def _vector_projection(
    request: Request,
    principal: Principal,
    limit: int,
    cluster: int | None,
    kind: str | None,
    demo: bool = False,
) -> VectorProjectionResponse:
    key = _cache_key(principal.project_id, "projection", demo)
    cache, ttl = _cache(request), _cache_ttl(request)
    result = cache.get(key, ttl)  # a request that waited for the gate may find the answer ready
    if result is None:
        with _summarized_embeddings(request, principal, "projection"):
            result = _compute_projection(request, principal, demo)
        cache.set(key, result, ttl)
    return _projection_response(result, limit, cluster, kind)


def _compute_projection(request: Request, principal: Principal, demo: bool = False):
    store: SpanStore = request.app.state.span_store
    queries, documents = _extract_items_from_spans(store, principal.project_id)

    total = len(queries) + len(documents)
    if total < MIN_PROJECTION_TEXTS:
        return InsufficientData(
            what="texts (queries and retrieved documents) in the project's traces",
            required=MIN_PROJECTION_TEXTS,
            available=total,
            missing=MIN_PROJECTION_TEXTS - total,
        )
    used_synthetic = False

    session_factory = getattr(request.app.state, "session_factory", None)
    result = run_vector_projection(
        queries=queries,
        documents=documents,
        n_components=3,
        prefer_real=True,
        used_synthetic_data=used_synthetic,
        project_id=principal.project_id,
        session_factory=session_factory,
    )
    if not demo and result.embedding == DEFAULT_EMBEDDING_LABEL:
        return LocalModelUnavailable(reason=_LOCAL_MODEL_DOWN)
    return result


_LOCAL_MODEL_DOWN = (
    "the local embedding model (Ollama) is not answering; start it, or pass demo=true for the labelled hash demo"
)


def _projection_response(result, limit: int, cluster: int | None, kind: str | None) -> VectorProjectionResponse:
    if isinstance(result, LocalModelUnavailable):
        return VectorProjectionResponse(
            points=[],
            clusters=[],
            metadata=VectorProjectionMetadata(
                total_points=0, total_queries=0, total_documents=0, total_gaps=0, gap_ratio=0.0,
                engine="none", embedding="none", simulated=False,
            ),
            engine="none",
            embedding="none",
            simulated=False,
            unavailable=result.reason,
        )
    if isinstance(result, InsufficientData):
        return VectorProjectionResponse(
            points=[],
            clusters=[],
            metadata=VectorProjectionMetadata(
                total_points=0, total_queries=0, total_documents=0, total_gaps=0, gap_ratio=0.0,
                engine="none", embedding="none", simulated=False,
            ),
            engine="none",
            embedding="none",
            simulated=False,
            insufficient_data=result,
        )
    all_points = result.points
    clusters = result.clusters

    # Compute total metadata before filtering
    total_q = sum(1 for p in all_points if p.kind == "query")
    total_d = sum(1 for p in all_points if p.kind == "document")
    total_g = sum(1 for p in all_points if p.kind == "gap")
    total_pts = len(all_points)
    gap_ratio = round(total_g / max(1, (total_q + total_g)), 4)

    # Apply filters
    filtered_points = all_points
    if cluster is not None:
        filtered_points = [p for p in filtered_points if p.cluster_id == cluster]
    if kind is not None:
        filtered_points = [p for p in filtered_points if p.kind == kind]

    paginated_points = filtered_points[:limit]

    return VectorProjectionResponse(
        points=paginated_points,
        clusters=clusters,
        engine=result.engine,
        embedding=result.embedding,
        simulated=result.simulated,
        metadata=VectorProjectionMetadata(
            total_points=total_pts,
            total_queries=total_q,
            total_documents=total_d,
            total_gaps=total_g,
            gap_ratio=gap_ratio,
            engine=result.engine,
            embedding=result.embedding,
            simulated=result.simulated,
        ),
    )


# W1 (Z1-L1 of cycle 4, audit S-4): the drift windows come from a small fixed set, so the per-project
# cache (16 entries) holds every combination and varying the windows cannot keep an embedding job
# running without end. The production window must be shorter than the reference window (otherwise the
# reference slice `[now - reference, now - production)` is empty).
DRIFT_REFERENCE_WINDOWS_DAYS: tuple[int, ...] = (7, 14, 30, 90)
DRIFT_PRODUCTION_WINDOWS_DAYS: tuple[int, ...] = (1, 7)


def _check_drift_windows(reference_window_days: int, production_window_days: int) -> None:
    if reference_window_days not in DRIFT_REFERENCE_WINDOWS_DAYS:
        raise HTTPException(
            status_code=422,
            detail=f"reference_window_days must be one of {list(DRIFT_REFERENCE_WINDOWS_DAYS)}",
        )
    if production_window_days not in DRIFT_PRODUCTION_WINDOWS_DAYS:
        raise HTTPException(
            status_code=422,
            detail=f"production_window_days must be one of {list(DRIFT_PRODUCTION_WINDOWS_DAYS)}",
        )
    if production_window_days >= reference_window_days:
        raise HTTPException(
            status_code=422, detail="production_window_days must be shorter than reference_window_days"
        )


@router.get("/drift", response_model=DriftReport)
async def get_vector_drift(
    request: Request,
    # MEMBER, not VIEWER (W1): each new computation embeds the project's traces with the local model.
    principal: Annotated[Principal, Depends(require(Role.MEMBER))],
    reference_window_days: int = Query(default=7, description=f"One of {list(DRIFT_REFERENCE_WINDOWS_DAYS)}"),
    production_window_days: int = Query(default=1, description=f"One of {list(DRIFT_PRODUCTION_WINDOWS_DAYS)}"),
    demo: bool = Query(default=False, description="Allow the hash-3gram demo embedding when the local model is down."),
) -> DriftReport:
    """Returns statistical (PSI) and semantic (JSD, Centroid Drift) monitoring metrics and temporal history.
    Cached briefly per project and windows (`MATRIX_VECTOR_CACHE_SECONDS`). Requires MEMBER; the windows
    come from a fixed set (`DRIFT_REFERENCE_WINDOWS_DAYS`, `DRIFT_PRODUCTION_WINDOWS_DAYS`)."""
    _check_drift_windows(reference_window_days, production_window_days)
    key = _cache_key(principal.project_id, "drift", reference_window_days, production_window_days, demo)
    cached = _cache(request).get(key, _cache_ttl(request))
    if cached is not None:
        return cached
    return await _off_loop(
        principal.project_id, _vector_drift, request, principal, reference_window_days, production_window_days, demo
    )


def _vector_drift(
    request: Request,
    principal: Principal,
    reference_window_days: int,
    production_window_days: int,
    demo: bool = False,
) -> DriftReport:
    key = _cache_key(principal.project_id, "drift", reference_window_days, production_window_days, demo)
    cache, ttl = _cache(request), _cache_ttl(request)
    report = cache.get(key, ttl)
    if report is None:
        with _summarized_embeddings(request, principal, "drift"):
            report = _compute_drift(request, principal, reference_window_days, production_window_days, demo)
        cache.set(key, report, ttl)
    return report


def _compute_drift(
    request: Request,
    principal: Principal,
    reference_window_days: int,
    production_window_days: int,
    demo: bool = False,
) -> DriftReport:
    store: SpanStore = request.app.state.span_store
    now = datetime.now(UTC)

    # Time bounds
    prod_since = now - timedelta(days=production_window_days)
    ref_since = now - timedelta(days=reference_window_days)

    traces_prod, _ = store.list_traces(project_id=principal.project_id, since=prod_since, limit=200)
    traces_ref, _ = store.list_traces(project_id=principal.project_id, since=ref_since, until=prod_since, limit=200)

    num_clusters = 5

    # Check if real spans allow direct computation
    if len(traces_ref) >= 5 and len(traces_prod) >= 3:
        all_trace_ids = [t.trace_id for t in traces_ref] + [t.trace_id for t in traces_prod]
        by_trace = store.get_traces_batch(principal.project_id, all_trace_ids)

        ref_queries: list[QueryItem] = []
        prod_queries: list[QueryItem] = []

        for t in traces_ref:
            res = by_trace.get(t.trace_id)
            if res and res[1]:
                s = next((sp for sp in res[1] if _span_text(sp) is not None), None)
                if s:
                    ref_queries.append(QueryItem(id=s.span_id, text=_span_text(s) or ""))

        for t in traces_prod:
            res = by_trace.get(t.trace_id)
            if res and res[1]:
                s = next((sp for sp in res[1] if _span_text(sp) is not None), None)
                if s:
                    prod_queries.append(QueryItem(id=s.span_id, text=_span_text(s) or ""))

        if len(ref_queries) >= 5 and len(prod_queries) >= 3:
            session_factory = getattr(request.app.state, "session_factory", None)
            all_texts = [q.text for q in ref_queries] + [q.text for q in prod_queries]
            emb_res = embed_texts(
                all_texts,
                prefer_real=True,
                project_id=principal.project_id,
                session_factory=session_factory,
            )
            if emb_res.simulated and not demo:
                return DriftReport(
                    status="unavailable",
                    engine="none",
                    embedding="none",
                    simulated=False,
                    metrics=DriftMetrics(jsd=0.0, psi=0.0, centroid_drift=0.0, drift_level="healthy"),
                    unavailable=_LOCAL_MODEL_DOWN,
                    metadata={"mode": "local_model_unavailable", "simulated": False},
                )
            n_ref = len(ref_queries)
            ref_embs = emb_res.vectors[:n_ref]
            prod_embs = emb_res.vectors[n_ref:]

            if not emb_res.simulated:
                try:
                    all_labels, centroids = HDBSCANClusterEngine().cluster(emb_res.vectors)
                    return compute_drift_report(
                        reference_embeddings=ref_embs,
                        production_embeddings=prod_embs,
                        reference_clusters=all_labels[:n_ref],
                        production_clusters=all_labels[n_ref:],
                        num_clusters=len(centroids),
                        engine="hdbscan",
                        embedding=emb_res.embedding_label,
                        simulated=False,
                    )
                except EngineUnavailable as exc:
                    logger.info("Falling back to PCA-lite drift clustering: %s", exc)

            actual_k = min(num_clusters, len(emb_res.vectors))
            all_labels, _ = cluster_embeddings(emb_res.vectors, k=actual_k)
            return compute_drift_report(
                reference_embeddings=ref_embs,
                production_embeddings=prod_embs,
                reference_clusters=all_labels[:n_ref],
                production_clusters=all_labels[n_ref:],
                num_clusters=actual_k,
                engine=DEFAULT_PROJECTION_ENGINE,
                embedding=emb_res.embedding_label,
                simulated=emb_res.simulated,  # k-means over real embeddings is real (Z1, ciclo 11)
            )

    # Too few real traces: say so, with how many are missing. Nothing is invented (AND-134).
    available_ref = len(traces_ref)
    available_prod = len(traces_prod)
    missing = max(0, MIN_DRIFT_REFERENCE - available_ref) + max(0, MIN_DRIFT_PRODUCTION - available_prod)
    return DriftReport(
        status="insufficient_data",
        engine="none",
        embedding="none",
        simulated=False,
        metrics=DriftMetrics(jsd=0.0, psi=0.0, centroid_drift=0.0, drift_level="healthy"),
        insufficient_data={
            "what": "traces with text in the reference and production windows",
            "required": {"reference": MIN_DRIFT_REFERENCE, "production": MIN_DRIFT_PRODUCTION},
            "available": {"reference": available_ref, "production": available_prod},
            "missing": missing,
        },
        metadata={
            "reference_window_days": reference_window_days,
            "production_window_days": production_window_days,
            "mode": "insufficient_data",
            "simulated": False,
        },
    )
