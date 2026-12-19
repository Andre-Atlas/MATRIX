"""Vector Projection and Drift Monitoring API (Module 5)."""

from __future__ import annotations

import contextlib
import logging
import random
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
    HEALTHY_THRESHOLD,
    WARNING_THRESHOLD,
    DriftReport,
    TemporalDriftPoint,
    classify_drift,
    compute_centroid_drift,
    compute_drift_report,
    compute_jsd,
    compute_psi,
)
from matrix_server.vectors.embeddings import embed_texts
from matrix_server.vectors.projection import (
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


# --- Helpers for Span Extraction and Synthetic Fallbacks ---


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
            if not is_blank_text(s.input) and (
                s.kind in (SpanKind.LLM, SpanKind.CHAIN, SpanKind.AGENT) or not s.parent_span_id
            ):
                queries.append(
                    QueryItem(
                        id=f"q-{s.span_id}",
                        text=s.input,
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


def _generate_synthetic_baseline(
    project_id: str,
    query_count: int = 40,
    doc_count: int = 40,
) -> tuple[list[QueryItem], list[DocumentItem]]:
    """Generates deterministic, domain-coherent baseline queries and documents when store is empty."""
    seed = sum(ord(c) for c in project_id) + 1337
    rng = random.Random(seed)

    topics = [
        ("Authentication & API Keys", "How do I create and rotate API keys in MATRIX?", "API keys can be created via POST /api/v1/auth/keys with admin role."),
        ("Vector Projections & Drift", "What is the Jensen-Shannon divergence threshold for drift?", "JSD threshold is 0.1 for warning and 0.25 for critical alert."),
        ("Evaluation & LLM Judges", "How do I run an offline experiment with custom metrics?", "Experiments evaluate variants across dataset items and compute faithfulness."),
        ("Trace Ingestion & OTLP", "How can I send OpenInference traces via HTTP protobuf?", "Traces are sent to POST /v1/traces in standard OpenTelemetry format."),
        ("Billing & Token Tracking", "Where do I track token cost and latency percentiles?", "Token cost is computed using pricing models and aggregated per trace."),
        ("Prompt Versioning & Commits", "Can I rollback a prompt version with specific tags?", "Prompts support immutable versions with mutable labels like production."),
    ]

    queries: list[QueryItem] = []
    documents: list[DocumentItem] = []
    now = datetime.now(UTC)

    for i in range(query_count):
        topic_idx = i % len(topics)
        topic, q_base, _ = topics[topic_idx]
        variation = rng.choice(["details", "setup", "error handling", "best practice", "limits", "configuration"])
        text = f"{q_base} (Topic: {topic}, focus: {variation})"

        # Introduce some queries with low score or gap characteristics
        is_gap_candidate = (i % 7 == 0)
        score = rng.uniform(0.1, 0.45) if is_gap_candidate else rng.uniform(0.75, 0.99)

        queries.append(
            QueryItem(
                id=f"q-syn-{project_id[:6]}-{i:03d}",
                text=text,
                score=round(score, 3),
                trace_id=f"tr-syn-{project_id[:6]}-{i:03d}",
                timestamp=(now - timedelta(hours=i * 2)).isoformat(),
            )
        )

    for j in range(doc_count):
        topic_idx = j % len(topics)
        topic, _, d_base = topics[topic_idx]
        variation = rng.choice(["documentation", "guide", "reference doc", "architecture spec", "FAQ section"])
        text = f"{d_base} [{topic} - {variation} chunk {j+1}]"

        documents.append(
            DocumentItem(
                id=f"doc-syn-{project_id[:6]}-{j:03d}",
                text=text,
                score=round(rng.uniform(0.8, 1.0), 3),
                trace_id=f"tr-syn-{project_id[:6]}-{j:03d}",
                timestamp=(now - timedelta(hours=j * 3)).isoformat(),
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
) -> VectorProjectionResponse:
    """Returns 2D and 3D vector coordinates, cluster assignments, and knowledge gaps. The computation is
    cached briefly per project (`MATRIX_VECTOR_CACHE_SECONDS`); `limit`, `cluster` and `kind` only filter it."""
    cached = _cache(request).get(_cache_key(principal.project_id, "projection"), _cache_ttl(request))
    if cached is not None:
        return _projection_response(cached, limit, cluster, kind)
    return await _off_loop(principal.project_id, _vector_projection, request, principal, limit, cluster, kind)


def _vector_projection(
    request: Request,
    principal: Principal,
    limit: int,
    cluster: int | None,
    kind: str | None,
) -> VectorProjectionResponse:
    key = _cache_key(principal.project_id, "projection")
    cache, ttl = _cache(request), _cache_ttl(request)
    result = cache.get(key, ttl)  # a request that waited for the gate may find the answer ready
    if result is None:
        with _summarized_embeddings(request, principal, "projection"):
            result = _compute_projection(request, principal)
        cache.set(key, result, ttl)
    return _projection_response(result, limit, cluster, kind)


def _compute_projection(request: Request, principal: Principal):
    store: SpanStore = request.app.state.span_store
    queries, documents = _extract_items_from_spans(store, principal.project_id)

    # Fallback to realistic baseline if project has insufficient traces
    used_synthetic = len(queries) + len(documents) < 6
    if used_synthetic:
        syn_queries, syn_docs = _generate_synthetic_baseline(principal.project_id)
        queries = queries + syn_queries
        documents = documents + syn_docs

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
    return result


def _projection_response(result, limit: int, cluster: int | None, kind: str | None) -> VectorProjectionResponse:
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
) -> DriftReport:
    """Returns statistical (PSI) and semantic (JSD, Centroid Drift) monitoring metrics and temporal history.
    Cached briefly per project and windows (`MATRIX_VECTOR_CACHE_SECONDS`). Requires MEMBER; the windows
    come from a fixed set (`DRIFT_REFERENCE_WINDOWS_DAYS`, `DRIFT_PRODUCTION_WINDOWS_DAYS`)."""
    _check_drift_windows(reference_window_days, production_window_days)
    key = _cache_key(principal.project_id, "drift", reference_window_days, production_window_days)
    cached = _cache(request).get(key, _cache_ttl(request))
    if cached is not None:
        return cached
    return await _off_loop(
        principal.project_id, _vector_drift, request, principal, reference_window_days, production_window_days
    )


def _vector_drift(
    request: Request,
    principal: Principal,
    reference_window_days: int,
    production_window_days: int,
) -> DriftReport:
    key = _cache_key(principal.project_id, "drift", reference_window_days, production_window_days)
    cache, ttl = _cache(request), _cache_ttl(request)
    report = cache.get(key, ttl)
    if report is None:
        with _summarized_embeddings(request, principal, "drift"):
            report = _compute_drift(request, principal, reference_window_days, production_window_days)
        cache.set(key, report, ttl)
    return report


def _compute_drift(
    request: Request,
    principal: Principal,
    reference_window_days: int,
    production_window_days: int,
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
                s = next((sp for sp in res[1] if not is_blank_text(sp.input)), None)
                if s and s.input:
                    ref_queries.append(QueryItem(id=s.span_id, text=s.input))

        for t in traces_prod:
            res = by_trace.get(t.trace_id)
            if res and res[1]:
                s = next((sp for sp in res[1] if not is_blank_text(sp.input)), None)
                if s and s.input:
                    prod_queries.append(QueryItem(id=s.span_id, text=s.input))

        if len(ref_queries) >= 5 and len(prod_queries) >= 3:
            session_factory = getattr(request.app.state, "session_factory", None)
            all_texts = [q.text for q in ref_queries] + [q.text for q in prod_queries]
            emb_res = embed_texts(
                all_texts,
                prefer_real=True,
                project_id=principal.project_id,
                session_factory=session_factory,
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
                simulated=True,
            )

    # Provide high-fidelity baseline report
    seed = sum(ord(c) for c in principal.project_id) + 42
    rng = random.Random(seed)

    ref_counts = [rng.randint(25, 45) for _ in range(num_clusters)]
    # Production distribution with mild, realistic shift
    prod_counts = [int(c * rng.uniform(0.85, 1.25)) for c in ref_counts]

    ref_dist = [round(c / sum(ref_counts), 4) for c in ref_counts]
    prod_dist = [round(c / sum(prod_counts), 4) for c in prod_counts]

    jsd = compute_jsd(ref_dist, prod_dist)
    psi = compute_psi(actual=prod_dist, expected=ref_dist)

    # Centroid drift from synthesized vectors
    dim = 32
    ref_vecs = [[rng.gauss(0.1, 0.5) for _ in range(dim)] for _ in range(30)]
    prod_vecs = [[v[d] + rng.gauss(0.02, 0.05) for d in range(dim)] for v in ref_vecs]
    c_drift = compute_centroid_drift(ref_vecs, prod_vecs)

    status = classify_drift(jsd)

    # Build 7-day temporal history
    history: list[TemporalDriftPoint] = []
    for day in range(7, 0, -1):
        ts = (now - timedelta(days=day)).strftime("%Y-%m-%dT00:00:00Z")
        day_noise = rng.uniform(-0.02, 0.02)
        day_jsd = round(max(0.01, jsd + day_noise), 4)
        day_psi = round(max(0.01, psi + day_noise * 1.2), 4)
        day_c = round(max(0.005, c_drift + day_noise * 0.8), 4)
        history.append(
            TemporalDriftPoint(
                timestamp=ts,
                jsd=day_jsd,
                psi=day_psi,
                centroid_drift=day_c,
                drift_level=classify_drift(day_jsd),
                sample_size=rng.randint(150, 450),
            )
        )

    cluster_dist_map = {
        "reference": {str(i): ref_dist[i] for i in range(num_clusters)},
        "production": {str(i): prod_dist[i] for i in range(num_clusters)},
    }

    return DriftReport(
        status=status,
        engine="pca-lite",
        embedding="hash-3gram (demo)",
        simulated=True,
        metrics={
            "jsd": jsd,
            "psi": psi,
            "centroid_drift": c_drift,
            "drift_level": status,
        },
        thresholds={
            "healthy_max": HEALTHY_THRESHOLD,
            "warning_max": WARNING_THRESHOLD,
        },
        cluster_distribution=cluster_dist_map,
        history=history,
        metadata={
            "reference_window_days": reference_window_days,
            "production_window_days": production_window_days,
            "num_clusters": num_clusters,
            "engine": "pca-lite",
            "embedding": "hash-3gram (demo)",
            "simulated": True,
            "mode": "demo",
        },
    )
