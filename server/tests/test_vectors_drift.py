"""Comprehensive tests for Vector Projection, Knowledge Gap identification, and Drift Monitoring."""

import math

import pytest
from fastapi.testclient import TestClient
from otlp_payloads import full_request

from matrix_server.app import create_app
from matrix_server.config import Settings
from matrix_server.vectors.drift import (
    HEALTHY_THRESHOLD,
    WARNING_THRESHOLD,
    calculate_distribution,
    classify_drift,
    compute_centroid_drift,
    compute_drift_report,
    compute_jsd,
    compute_psi,
)
from matrix_server.vectors.projection import (
    DocumentItem,
    QueryItem,
    assign_cluster_labels,
    build_vector_projection,
    cluster_embeddings,
    cosine_distance,
    cosine_similarity,
    deterministic_text_embedding,
    identify_knowledge_gaps,
    project_embeddings,
)

ADMIN = {"Authorization": "Bearer adm"}


def _create_project(client: TestClient, name: str) -> dict[str, str]:
    resp = client.post("/api/v1/admin/projects", json={"name": name}, headers=ADMIN)
    assert resp.status_code == 201
    return {"Authorization": f"Bearer {resp.json()['api_key']}"}


@pytest.fixture
def client_env(tmp_path, monkeypatch):
    monkeypatch.delenv("MATRIX_LOCAL_MODEL_ENDPOINTS", raising=False)
    monkeypatch.delenv("MATRIX_LOCAL_LLM_URL", raising=False)
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path}/vec.db", admin_token="adm"))
    try:
        with TestClient(app) as client:
            auth = _create_project(client, "vector-test-proj")
            yield client, auth
    finally:
        app.state.db_engine.dispose()


# ==============================================================================
# 1. Dimensional Projection (PCA) Tests
# ==============================================================================


def test_project_embeddings_dimensions():
    # 5 vectors of dimension 8
    vecs = [
        [1.0, 0.5, 0.2, 0.1, 0.0, 0.0, 0.0, 0.0],
        [0.9, 0.6, 0.1, 0.2, 0.0, 0.0, 0.0, 0.0],
        [0.0, 0.0, 0.0, 0.0, 1.0, 0.8, 0.2, 0.1],
        [0.0, 0.0, 0.0, 0.0, 0.9, 0.7, 0.3, 0.0],
        [0.5, 0.5, 0.0, 0.0, 0.5, 0.5, 0.0, 0.0],
    ]

    proj_3d = project_embeddings(vecs, n_components=3)
    assert len(proj_3d) == 5
    assert all(len(p) == 3 for p in proj_3d)

    proj_2d = project_embeddings(vecs, n_components=2)
    assert len(proj_2d) == 5
    assert all(len(p) == 2 for p in proj_2d)


def test_project_embeddings_determinism():
    vecs = [[(i + 1) * (j + 1) * 0.1 for j in range(16)] for i in range(10)]
    run1 = project_embeddings(vecs, n_components=3, seed=42)
    run2 = project_embeddings(vecs, n_components=3, seed=42)
    assert run1 == run2


def test_project_embeddings_edge_cases():
    assert project_embeddings([], n_components=3) == []

    one = project_embeddings([[1.0, 2.0, 3.0]], n_components=3)
    assert one == [[0.0, 0.0, 0.0]]

    # Low-dimensional input (dim=1) projected to 3D
    low_dim = [[1.0], [2.0], [3.0]]
    res = project_embeddings(low_dim, n_components=3)
    assert len(res) == 3
    assert all(len(r) == 3 for r in res)


# ==============================================================================
# 2. Clustering & Topic Labelling Tests
# ==============================================================================


def test_cluster_embeddings_partitioning():
    # Two distinct clusters
    c1 = [[10.0 + i * 0.1, 10.0 + i * 0.1] for i in range(5)]
    c2 = [[-10.0 - i * 0.1, -10.0 - i * 0.1] for i in range(5)]
    data = c1 + c2

    assignments, centroids = cluster_embeddings(data, k=2)
    assert len(assignments) == 10
    assert len(centroids) == 2

    # Group 1 points share assignment, Group 2 share different assignment
    assert len(set(assignments[:5])) == 1
    assert len(set(assignments[5:])) == 1
    assert assignments[0] != assignments[5]


def test_cluster_embeddings_determinism():
    data = [[float(i * j) for j in range(8)] for i in range(12)]
    a1, c1 = cluster_embeddings(data, k=3, seed=99)
    a2, c2 = cluster_embeddings(data, k=3, seed=99)
    assert a1 == a2
    assert c1 == c2


def test_cluster_labels():
    assignments = [0, 0, 1, 1]
    texts = [
        "Refund request for order #123",
        "How do I cancel and request refund?",
        "Configure OpenTelemetry Python SDK",
        "Set up OpenTelemetry spans and traces",
    ]
    labels = assign_cluster_labels(assignments, texts, k=2)
    assert len(labels) == 2
    assert "Refund" in labels[0]
    assert "Opentelemetry" in labels[1]


def test_deterministic_text_embedding():
    emb1 = deterministic_text_embedding("matrix llm observability", dim=32)
    emb2 = deterministic_text_embedding("matrix llm observability", dim=32)
    emb3 = deterministic_text_embedding("completely different topic", dim=32)

    assert len(emb1) == 32
    assert emb1 == emb2
    assert emb1 != emb3
    # Check unit norm
    norm = math.sqrt(sum(x * x for x in emb1))
    assert math.isclose(norm, 1.0, rel_tol=1e-3)


# ==============================================================================
# 3. Knowledge Gap Detection Tests
# ==============================================================================


def test_identify_knowledge_gaps():
    doc1 = DocumentItem(
        id="d1",
        text="FastAPI authentication with Bearer tokens and API keys.",
        embedding=[1.0, 0.0, 0.0, 0.0],
    )
    doc2 = DocumentItem(
        id="d2",
        text="ClickHouse column store for high-throughput span ingestion.",
        embedding=[0.0, 1.0, 0.0, 0.0],
    )

    # Q1: Semantically identical to doc1 -> not a gap
    q1 = QueryItem(id="q1", text="How to do API key auth?", embedding=[0.99, 0.01, 0.0, 0.0], score=0.95)
    # Q2: Orthogonal topic (no relevant docs) -> gap
    q2 = QueryItem(
        id="q2",
        text="Quantum mechanics simulation on GPUs.",
        embedding=[0.0, 0.0, 1.0, 0.0],
        score=0.90,
    )
    # Q3: Semantically close to doc2, but faithfulness score is below threshold -> gap
    q3 = QueryItem(id="q3", text="ClickHouse span store query.", embedding=[0.0, 0.98, 0.0, 0.0], score=0.45)

    gaps = identify_knowledge_gaps(
        queries=[q1, q2, q3],
        documents=[doc1, doc2],
        distance_threshold=0.45,
        faithfulness_threshold=0.60,
    )

    assert "q1" not in gaps
    assert "q2" in gaps
    assert "q3" in gaps


def test_build_vector_projection_output_schema():
    queries = [
        QueryItem(id="q1", text="What is MATRIX?", score=0.9, trace_id="t1", timestamp="2026-11-10T00:00:00Z"),
        QueryItem(id="q2", text="What is quantum gravity?", score=0.2, trace_id="t2", timestamp="2026-11-10T01:00:00Z"),
    ]
    docs = [
        DocumentItem(id="d1", text="MATRIX is an LLMOps observability platform.", trace_id="t1", timestamp="2026-11-10T00:00:00Z")
    ]

    points, clusters = build_vector_projection(queries, docs, n_components=3, k_clusters=2)

    assert len(points) == 3
    assert len(clusters) == 2

    # Check fields of VectorPoint
    for pt in points:
        assert isinstance(pt.id, str)
        assert isinstance(pt.x, float)
        assert isinstance(pt.y, float)
        assert isinstance(pt.z, float)
        assert pt.kind in ("query", "document", "gap")
        assert isinstance(pt.cluster_id, int)
        assert isinstance(pt.text_preview, str)

    # Check that q2 became a gap (score 0.2 and irrelevant topic)
    pt_q2 = next(p for p in points if p.id == "q2")
    assert pt_q2.kind == "gap"

    pt_d1 = next(p for p in points if p.id == "d1")
    assert pt_d1.kind == "document"


# ==============================================================================
# 4. Statistical & Semantic Drift Tests
# ==============================================================================


def test_compute_jsd():
    p = [0.5, 0.5]
    q = [0.5, 0.5]
    assert compute_jsd(p, q) == 0.0

    # Symmetry
    dist_a = [0.8, 0.1, 0.1]
    dist_b = [0.2, 0.4, 0.4]
    jsd_ab = compute_jsd(dist_a, dist_b)
    jsd_ba = compute_jsd(dist_b, dist_a)
    assert math.isclose(jsd_ab, jsd_ba, abs_tol=1e-5)
    assert 0.0 < jsd_ab <= 1.0


def test_compute_psi():
    ref = [0.25, 0.25, 0.25, 0.25]
    prod = [0.25, 0.25, 0.25, 0.25]
    assert compute_psi(actual=prod, expected=ref) == 0.0

    shifted_prod = [0.60, 0.20, 0.10, 0.10]
    psi = compute_psi(actual=shifted_prod, expected=ref)
    assert psi > 0.10


def test_classify_drift():
    assert classify_drift(0.05) == "healthy"
    assert classify_drift(HEALTHY_THRESHOLD - 0.001) == "healthy"
    assert classify_drift(HEALTHY_THRESHOLD) == "warning"
    assert classify_drift(0.18) == "warning"
    assert classify_drift(WARNING_THRESHOLD) == "critical"
    assert classify_drift(0.35) == "critical"


def test_compute_centroid_drift():
    v1 = [[1.0, 0.0, 0.0], [1.0, 0.0, 0.0]]
    v2 = [[1.0, 0.0, 0.0], [1.0, 0.0, 0.0]]
    assert compute_centroid_drift(v1, v2) == 0.0

    # Orthogonal vectors mean cosine similarity 0 -> cosine distance 1.0
    v3 = [[0.0, 1.0, 0.0], [0.0, 1.0, 0.0]]
    drift = compute_centroid_drift(v1, v3)
    assert math.isclose(drift, 1.0, abs_tol=1e-4)


def test_compute_drift_report():
    ref_vecs = [[1.0, 0.0], [0.9, 0.1]]
    prod_vecs = [[0.8, 0.2], [0.7, 0.3]]
    ref_clusters = [0, 1]
    prod_clusters = [0, 1]

    report = compute_drift_report(
        reference_embeddings=ref_vecs,
        production_embeddings=prod_vecs,
        reference_clusters=ref_clusters,
        production_clusters=prod_clusters,
        num_clusters=2,
    )
    assert report.status in ("healthy", "warning", "critical")
    assert 0.0 <= report.metrics.jsd <= 1.0
    assert report.thresholds["healthy_max"] == HEALTHY_THRESHOLD
    assert report.thresholds["warning_max"] == WARNING_THRESHOLD


def test_cosine_helpers():
    assert cosine_similarity([1, 0], [1, 0]) == 1.0
    assert cosine_similarity([1, 0], [0, 1]) == 0.0
    assert cosine_distance([1, 0], [1, 0]) == 0.0
    assert math.isclose(cosine_distance([1, 0], [0, 1]), 1.0, abs_tol=1e-5)


def test_calculate_distribution():
    assignments = [0, 0, 1, 2]
    dist = calculate_distribution(assignments, num_clusters=3)
    assert dist == [0.5, 0.25, 0.25]


# ==============================================================================
# 5. API Endpoints Tests
# ==============================================================================


def test_vectors_api_requires_auth(client_env):
    client, _ = client_env
    assert client.get("/api/v1/vectors/projection").status_code == 401
    assert client.get("/api/v1/vectors/drift").status_code == 401


def test_get_vector_projection_endpoint(client_env):
    client, auth = client_env
    _ingest_timed_traces(client, auth, ref_count=6, prod_count=5)  # real traces: the demo no longer invents data (AND-134)
    resp = client.get("/api/v1/vectors/projection?demo=true", headers=auth)
    assert resp.status_code == 200
    data = resp.json()

    assert "points" in data
    assert "clusters" in data
    assert "metadata" in data

    meta = data["metadata"]
    assert meta["total_points"] > 0
    assert meta["total_queries"] >= 0
    assert meta["total_documents"] >= 0

    points = data["points"]
    assert len(points) <= 100
    pt0 = points[0]
    assert set(pt0.keys()) >= {
        "id",
        "x",
        "y",
        "z",
        "kind",
        "cluster_id",
        "text_preview",
        "score",
        "trace_id",
        "timestamp",
    }


def test_get_vector_projection_filters(client_env):
    client, auth = client_env
    _ingest_timed_traces(client, auth, ref_count=6, prod_count=5)  # real traces: the demo no longer invents data (AND-134)

    # 1. Test limit
    resp_limit = client.get("/api/v1/vectors/projection?demo=true&limit=5", headers=auth)
    assert resp_limit.status_code == 200
    assert len(resp_limit.json()["points"]) <= 5

    # 2. Test kind filter
    resp_docs = client.get("/api/v1/vectors/projection?demo=true&kind=document", headers=auth)
    assert resp_docs.status_code == 200
    pts_docs = resp_docs.json()["points"]
    assert all(p["kind"] == "document" for p in pts_docs)

    resp_queries = client.get("/api/v1/vectors/projection?demo=true&kind=query", headers=auth)
    assert resp_queries.status_code == 200
    pts_q = resp_queries.json()["points"]
    assert all(p["kind"] == "query" for p in pts_q)

    # 3. Test cluster filter
    resp_c0 = client.get("/api/v1/vectors/projection?demo=true&cluster=0", headers=auth)
    assert resp_c0.status_code == 200
    pts_c0 = resp_c0.json()["points"]
    assert all(p["cluster_id"] == 0 for p in pts_c0)


def test_get_vector_drift_endpoint(client_env):
    client, auth = client_env
    _ingest_timed_traces(client, auth, ref_count=6, prod_count=5)  # real traces: the demo no longer invents data (AND-134)
    resp = client.get(
        "/api/v1/vectors/drift?reference_window_days=7&production_window_days=1&demo=true",
        headers=auth,
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["status"] in ("healthy", "warning", "critical")
    assert "metrics" in data
    metrics = data["metrics"]
    assert 0.0 <= metrics["jsd"] <= 1.0
    assert metrics["psi"] >= 0.0
    assert metrics["centroid_drift"] >= 0.0
    assert metrics["drift_level"] in ("healthy", "warning", "critical")

    assert "thresholds" in data
    assert data["thresholds"]["healthy_max"] == HEALTHY_THRESHOLD
    assert data["thresholds"]["warning_max"] == WARNING_THRESHOLD

    assert "cluster_distribution" in data
    assert "reference" in data["cluster_distribution"]
    assert "production" in data["cluster_distribution"]

    # No invented 7-day history (AND-134): the report carries only what was computed from the real traces
    assert "history" in data
    for h in data["history"]:
        assert set(h.keys()) >= {"timestamp", "jsd", "psi", "centroid_drift", "drift_level", "sample_size"}


def test_projection_with_ingested_trace(client_env):
    client, auth = client_env

    # Ingest a full OTLP trace (contains AGENT, LLM, RETRIEVER spans)
    resp_ingest = client.post(
        "/v1/traces",
        content=full_request().SerializeToString(),
        headers={"Content-Type": "application/x-protobuf", **auth},
    )
    assert resp_ingest.status_code == 200

    _ingest_timed_traces(client, auth, ref_count=6, prod_count=5)

    # Query projection endpoint
    resp = client.get("/api/v1/vectors/projection?demo=true", headers=auth)
    assert resp.status_code == 200
    data = resp.json()

    # Verify trace spans are reflected
    trace_ids = {p["trace_id"] for p in data["points"] if p.get("trace_id")}
    assert len(trace_ids) > 0


# ==============================================================================
# 6. T8: Simulated/Demo Labeling, ProjectionEngine Stubs & Project Isolation
# ==============================================================================


def test_projection_engine_interface_and_stubs(monkeypatch):
    import importlib.util as il_util

    from matrix_server.vectors import (
        EngineUnavailable,
        PCALiteEngine,
        get_projection_engine,
    )

    pca = get_projection_engine("pca-lite")
    assert isinstance(pca, PCALiteEngine)
    assert pca.name == "pca-lite"
    assert pca.simulated is True

    vecs = [[float(i + j) * 0.1 for j in range(8)] for i in range(6)]
    p1 = pca.project(vecs, n_components=3, seed=42)
    p2 = pca.project(vecs, n_components=3, seed=42)
    assert p1 == p2
    assert len(p1) == 6
    assert all(len(row) == 3 for row in p1)

    labels, centroids = pca.cluster(vecs, k=2, seed=42)
    assert len(labels) == 6
    assert len(centroids) == 2

    real_find_spec = il_util.find_spec
    monkeypatch.setattr(
        il_util,
        "find_spec",
        lambda name, package=None: None if name in ("umap", "sklearn", "numpy") else real_find_spec(name, package),
    )

    umap_engine = get_projection_engine("umap")
    with pytest.raises(EngineUnavailable, match="vectors-engines"):
        umap_engine.project(vecs)

    hdbscan_engine = get_projection_engine("hdbscan")
    with pytest.raises(EngineUnavailable, match="vectors-engines"):
        hdbscan_engine.cluster(vecs)

    with pytest.raises(EngineUnavailable):
        get_projection_engine("nonexistent-engine")


def test_vectors_api_simulated_labels_and_determinism(client_env):
    client, auth = client_env
    _ingest_timed_traces(client, auth, ref_count=6, prod_count=5)  # real traces: the demo no longer invents data (AND-134)

    # Projection endpoint labels engine/embedding/simulated and is deterministic
    p1 = client.get("/api/v1/vectors/projection?demo=true", headers=auth)
    p2 = client.get("/api/v1/vectors/projection?demo=true", headers=auth)
    assert p1.status_code == 200
    assert p2.status_code == 200
    d1, d2 = p1.json(), p2.json()
    assert d1["engine"] == "pca-lite"
    assert d1["embedding"] == "hash-3gram (demo)"
    assert d1["simulated"] is True
    assert d1["metadata"]["engine"] == "pca-lite"
    assert d1["metadata"]["embedding"] == "hash-3gram (demo)"
    assert d1["metadata"]["simulated"] is True
    # Coordinates and cluster assignments are deterministic across calls
    coords1 = [(pt["id"], pt["x"], pt["y"], pt["z"], pt["cluster_id"]) for pt in d1["points"]]
    coords2 = [(pt["id"], pt["x"], pt["y"], pt["z"], pt["cluster_id"]) for pt in d2["points"]]
    assert coords1 == coords2

    # Drift endpoint labels engine/embedding/simulated
    drift_res = client.get("/api/v1/vectors/drift?demo=true", headers=auth)
    assert drift_res.status_code == 200
    drift = drift_res.json()
    assert drift["engine"] == "pca-lite"
    assert drift["embedding"] == "hash-3gram (demo)"
    assert drift["simulated"] is True
    assert drift["metadata"]["engine"] == "pca-lite"
    assert drift["metadata"]["embedding"] == "hash-3gram (demo)"
    assert drift["metadata"]["simulated"] is True


def test_vectors_api_project_isolation(client_env):
    client, auth_a = client_env
    auth_b = _create_project(client, "vector-isolated-proj-b")

    # Ingest real OTLP trace into Project A only
    resp_ingest = client.post(
        "/v1/traces",
        content=full_request().SerializeToString(),
        headers={"Content-Type": "application/x-protobuf", **auth_a},
    )
    assert resp_ingest.status_code == 200
    _ingest_timed_traces(client, auth_a, ref_count=6, prod_count=5)

    proj_a = client.get("/api/v1/vectors/projection?demo=true", headers=auth_a).json()
    proj_b = client.get("/api/v1/vectors/projection?demo=true", headers=auth_b).json()

    real_traces_a = {
        p["trace_id"] for p in proj_a["points"] if p.get("trace_id") and not p["trace_id"].startswith("tr-syn-")
    }
    real_traces_b = {
        p["trace_id"] for p in proj_b["points"] if p.get("trace_id") and not p["trace_id"].startswith("tr-syn-")
    }
    assert len(real_traces_a) > 0
    assert real_traces_b == set()
    assert real_traces_a.isdisjoint({p.get("trace_id") for p in proj_b["points"]})

    # Drift endpoint is also independently accessible and isolated per project
    drift_a = client.get("/api/v1/vectors/drift?demo=true", headers=auth_a)
    drift_b = client.get("/api/v1/vectors/drift?demo=true", headers=auth_b)
    assert drift_a.status_code == 200
    assert drift_b.status_code == 200
    assert drift_a.json()["simulated"] is True
    # B has no traces: "insufficient data", not an invented report, even with demo=true (AND-134)
    assert drift_b.json()["status"] == "insufficient_data" and drift_b.json()["simulated"] is False
    assert proj_b["insufficient_data"]["available"] == 0 and proj_b["points"] == []


# ==============================================================================
# 7. A1 / L5: Real Ollama Embeddings, UMAP/HDBSCAN & Regression Guards
# ==============================================================================


def _fake_ollama_embedding(text: str, dim: int = 384) -> list[float]:
    base = deterministic_text_embedding(text, dim=64)
    # Expand deterministically to 384 dims and normalize
    vec = [base[i % 64] * (1.0 + (i // 64) * 0.15) for i in range(dim)]
    norm = math.sqrt(sum(x * x for x in vec))
    return [round(x / norm, 6) for x in vec] if norm > 1e-12 else [0.0] * dim


@pytest.fixture
def local_ollama_stub():
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    state = {"fail_embeddings": False, "calls": [], "reverse_order": False}

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code: int, payload: dict):
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path == "/api/tags":
                self._send(200, {"models": [{"name": "all-minilm"}]})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self):
            if self.path != "/v1/embeddings":
                self._send(404, {"error": "not found"})
                return
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            inputs = body.get("input") or []
            state["calls"].append({"model": body.get("model"), "count": len(inputs)})
            if state["fail_embeddings"]:
                self._send(500, {"error": "internal error"})
                return
            items = [
                {"index": idx, "embedding": _fake_ollama_embedding(txt, dim=384)}
                for idx, txt in enumerate(inputs)
            ]
            if state["reverse_order"]:
                items.reverse()
            self._send(200, {"object": "list", "data": items, "model": body.get("model")})

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", state
    srv.shutdown()
    srv.server_close()


def _ingest_timed_traces(client: TestClient, auth: dict[str, str], *, ref_count: int, prod_count: int):
    from datetime import UTC, datetime, timedelta

    from opentelemetry.proto.trace.v1.trace_pb2 import Span as PbSpan
    from otlp_payloads import export_request, kvs

    now = datetime.now(UTC)
    spans = []

    ref_topics = [
        "How do I rotate API keys in MATRIX?",
        "Explain ClickHouse trace storage schema and retention.",
        "Configure OTLP protobuf ingestion headers for Python SDK.",
        "How are dataset commits merged without conflicts?",
        "Describe virtual gateway keys and token budgets.",
        "How do I launch a Docker sandbox for Inspect AI?",
    ]
    prod_topics = [
        "Generate API key rotation policy for project admins.",
        "ClickHouse query latency on trace spans dashboard.",
        "Python SDK OpenInference trace batching configuration.",
        "Gateway budget limits on virtual API keys.",
        "Run sandbox evaluation with memory and CPU limits.",
    ]

    for i in range(ref_count):
        ts = now - timedelta(days=3, hours=i)
        ns = int(ts.timestamp()) * 1_000_000_000
        tid = f"{0xAA00 + i:032x}"
        sid = f"{0xBB00 + i:016x}"
        spans.append(
            PbSpan(
                trace_id=bytes.fromhex(tid),
                span_id=bytes.fromhex(sid),
                name=f"ref-agent-{i}",
                kind=PbSpan.SPAN_KIND_SERVER,
                start_time_unix_nano=ns,
                end_time_unix_nano=ns + 500_000_000,
                attributes=kvs(
                    {
                        "openinference.span.kind": "AGENT",
                        "input.value": f"{ref_topics[i % len(ref_topics)]} (#{i})",
                        "output.value": "Reference response.",
                        "retrieval.documents.0.document.id": f"rdoc-{i}",
                        "retrieval.documents.0.document.content": (
                            f"Documentation for {ref_topics[i % len(ref_topics)]}"
                        ),
                        "retrieval.documents.0.document.score": 0.9,
                    }
                ),
            )
        )

    for j in range(prod_count):
        ts = now - timedelta(hours=j + 1)
        ns = int(ts.timestamp()) * 1_000_000_000
        tid = f"{0xCC00 + j:032x}"
        sid = f"{0xDD00 + j:016x}"
        spans.append(
            PbSpan(
                trace_id=bytes.fromhex(tid),
                span_id=bytes.fromhex(sid),
                name=f"prod-agent-{j}",
                kind=PbSpan.SPAN_KIND_SERVER,
                start_time_unix_nano=ns,
                end_time_unix_nano=ns + 400_000_000,
                attributes=kvs(
                    {
                        "openinference.span.kind": "AGENT",
                        "input.value": f"{prod_topics[j % len(prod_topics)]} (#{j})",
                        "output.value": "Production response.",
                    }
                ),
            )
        )

    req = export_request(spans)
    resp = client.post(
        "/v1/traces",
        content=req.SerializeToString(),
        headers={"Content-Type": "application/x-protobuf", **auth},
    )
    assert resp.status_code == 200


def test_embeddings_module_never_imports_httpx():
    import ast
    from pathlib import Path

    emb_path = (
        Path(__file__).resolve().parents[1] / "src" / "matrix_server" / "vectors" / "embeddings.py"
    )
    tree = ast.parse(emb_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(alias.name.split(".")[0] != "httpx" for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert (node.module or "").split(".")[0] != "httpx"


def test_ollama_embeddings_via_local_model_client_and_audit(local_ollama_stub, tmp_path):
    from sqlalchemy import select

    from matrix_server.egress import LocalModelSettings
    from matrix_server.storage import models  # noqa: F401
    from matrix_server.storage.db import Base, make_engine, make_session_factory
    from matrix_server.storage.models import AuditLog, Project
    from matrix_server.vectors import EngineUnavailable, embed_texts, embed_texts_ollama

    url, stub_state = local_ollama_stub
    stub_state["reverse_order"] = True

    engine = make_engine(f"sqlite:///{tmp_path}/emb_audit.db")
    Base.metadata.create_all(engine)
    factory = make_session_factory(engine)
    with factory() as s:
        s.add(Project(id="p-vec", name="p-vec"))
        s.commit()

    settings = LocalModelSettings(local_model_endpoints=url, local_llm_url=url, local_embed_model="all-minilm")
    texts = [f"sample query {i}" for i in range(5)]
    vecs = embed_texts_ollama(
        texts,
        batch_size=2,
        project_id="p-vec",
        session_factory=factory,
        settings=settings,
    )
    assert len(vecs) == 5
    assert all(len(v) == 384 for v in vecs)
    # Order preserved despite reversed server indices
    assert vecs[0] == _fake_ollama_embedding(texts[0], dim=384)
    assert vecs[4] == _fake_ollama_embedding(texts[4], dim=384)
    assert [c["count"] for c in stub_state["calls"]] == [2, 2, 1]

    with factory() as s:
        rows = s.scalars(select(AuditLog).where(AuditLog.action == "egress.request")).all()
    assert len(rows) == 3
    assert all(r.detail == {"purpose": "embedding", "local": True, "status": 200} for r in rows)

    # Unlisted endpoint fails closed (SSRF guard)
    unlisted = LocalModelSettings(local_model_endpoints="", local_llm_url=url)
    with pytest.raises(EngineUnavailable, match="not configured"):
        embed_texts_ollama(["blocked"], settings=unlisted)

    # Fallback when endpoint errors or is unreachable
    stub_state["fail_embeddings"] = True
    fallback = embed_texts(["fallback test"], prefer_real=True, settings=settings)
    assert fallback.simulated is True
    assert fallback.embedding_label == "hash-3gram (demo)"
    assert len(fallback.vectors[0]) == 64

    engine.dispose()


def test_vectors_api_with_stub_ollama_and_strict_simulated_gating(
    client_env, local_ollama_stub, monkeypatch
):
    import contextlib
    import importlib.util as il_util

    from matrix_server.vectors import HDBSCANClusterEngine, UMAPProjectionEngine

    url, _ = local_ollama_stub
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", url)
    monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", url)
    monkeypatch.setenv("MATRIX_LOCAL_EMBED_MODEL", "all-minilm")

    client, auth = client_env

    # Empty project: "insufficient data" with how many are missing, never invented points (AND-134)
    empty_proj = client.get("/api/v1/vectors/projection", headers=auth).json()
    assert empty_proj["simulated"] is False and empty_proj["points"] == []
    assert empty_proj["insufficient_data"]["missing"] == 6 and empty_proj["insufficient_data"]["available"] == 0

    # Ingest real traces in reference & production windows -> real Ollama + UMAP/HDBSCAN runs
    _ingest_timed_traces(client, auth, ref_count=6, prod_count=5)

    has_engines = il_util.find_spec("umap") is not None and il_util.find_spec("sklearn") is not None
    with (monkeypatch.context() if not has_engines else contextlib.nullcontext()) as mp:
        if mp is not None:
            mp.setattr(
                UMAPProjectionEngine,
                "project",
                lambda self, embeddings, n_components=3, seed=42: [
                    [round(float(i), 6)] * n_components for i in range(len(embeddings))
                ],
            )
            mp.setattr(
                HDBSCANClusterEngine,
                "cluster",
                lambda self, embeddings, k=4, seed=42: (
                    [i % 2 for i in range(len(embeddings))],
                    [list(embeddings[0]), list(embeddings[1])]
                    if len(embeddings) >= 2
                    else [list(embeddings[0])],
                ),
            )

        real_proj = client.get("/api/v1/vectors/projection", headers=auth).json()
        assert real_proj["simulated"] is False
        assert real_proj["engine"] == "umap+hdbscan"
        assert real_proj["embedding"] == "ollama/all-minilm"
        assert real_proj["metadata"]["simulated"] is False
        assert real_proj["metadata"]["engine"] == "umap+hdbscan"
        assert real_proj["metadata"]["embedding"] == "ollama/all-minilm"
        assert len(real_proj["points"]) >= 11
        assert all(pt["cluster_id"] >= 0 for pt in real_proj["points"])

        real_drift = client.get(
            "/api/v1/vectors/drift?reference_window_days=7&production_window_days=1",
            headers=auth,
        ).json()
        assert real_drift["simulated"] is False
        assert real_drift["engine"] == "hdbscan"
        assert real_drift["embedding"] == "ollama/all-minilm"
        assert real_drift["metadata"]["simulated"] is False
        assert 0.0 <= real_drift["metrics"]["jsd"] <= 1.0

    # Without the vectors-engines extra (the compose image) the map and the drift use PCA and k-means over the same real
    # embeddings: `engine` says so and nothing is simulated (Z1, ciclo 11; criterion 2 of the scope)
    real_find_spec = il_util.find_spec
    monkeypatch.setattr(
        il_util,
        "find_spec",
        lambda name, package=None: None if name in ("umap", "sklearn") else real_find_spec(name, package),
    )
    fallback_proj = client.get("/api/v1/vectors/projection", headers=auth).json()
    assert fallback_proj["simulated"] is False and fallback_proj["metadata"]["simulated"] is False
    assert fallback_proj["points"] and fallback_proj["engine"] == "pca-lite"
    assert fallback_proj["embedding"] == "ollama/all-minilm"

    fallback_drift = client.get(
        "/api/v1/vectors/drift?reference_window_days=7&production_window_days=1",
        headers=auth,
    ).json()
    assert fallback_drift["simulated"] is False and fallback_drift["metadata"]["simulated"] is False
    assert fallback_drift["engine"] == "pca-lite"
    assert fallback_drift["embedding"] == "ollama/all-minilm"


def test_vectors_api_no_n_plus_1_and_no_qd_embedding_multiplication(client_env, monkeypatch):
    import matrix_server.vectors.projection as proj_mod

    monkeypatch.delenv("MATRIX_LOCAL_MODEL_ENDPOINTS", raising=False)
    monkeypatch.delenv("MATRIX_LOCAL_LLM_URL", raising=False)

    client, auth = client_env
    _ingest_timed_traces(client, auth, ref_count=6, prod_count=5)

    store = client.app.state.span_store
    counts = {"get_trace": 0, "get_traces_batch": 0}
    orig_get_trace = store.get_trace
    orig_get_traces_batch = store.get_traces_batch

    def spy_get_trace(*args, **kwargs):
        counts["get_trace"] += 1
        return orig_get_trace(*args, **kwargs)

    def spy_get_traces_batch(*args, **kwargs):
        counts["get_traces_batch"] += 1
        return orig_get_traces_batch(*args, **kwargs)

    monkeypatch.setattr(store, "get_trace", spy_get_trace)
    monkeypatch.setattr(store, "get_traces_batch", spy_get_traces_batch)

    assert client.get("/api/v1/vectors/projection", headers=auth).status_code == 200
    assert counts["get_trace"] == 0
    assert counts["get_traces_batch"] == 1

    assert (
        client.get(
            "/api/v1/vectors/drift?reference_window_days=7&production_window_days=1",
            headers=auth,
        ).status_code
        == 200
    )
    assert counts["get_trace"] == 0
    assert counts["get_traces_batch"] == 2

    # O(Q + D) embedding calls, never O(Q * D)
    embed_calls = 0
    orig_embed = proj_mod.deterministic_text_embedding

    def spy_embed(text: str, dim: int = 64):
        nonlocal embed_calls
        embed_calls += 1
        return orig_embed(text, dim=dim)

    monkeypatch.setattr(proj_mod, "deterministic_text_embedding", spy_embed)
    qs = [QueryItem(id=f"q{i}", text=f"query {i}") for i in range(5)]
    ds = [DocumentItem(id=f"d{j}", text=f"doc {j}") for j in range(4)]

    identify_knowledge_gaps(qs, ds)
    assert embed_calls == 9  # Q + D, not Q * D (20)

    embed_calls = 0
    build_vector_projection(qs, ds)
    assert embed_calls == 9


@pytest.mark.engines
def test_umap_and_hdbscan_real_engines():
    import importlib.util as il_util

    if il_util.find_spec("umap") is None or il_util.find_spec("sklearn") is None:
        pytest.skip("vectors-engines extra not installed")

    from matrix_server.vectors import HDBSCANClusterEngine, UMAPProjectionEngine

    texts = [
        "python fastapi authentication middleware",
        "python fastapi oauth bearer token",
        "python fastapi dependency injection",
        "python fastapi pydantic validation",
        "clickhouse column store span ingestion",
        "clickhouse materialized view query latency",
        "clickhouse replacing merge tree deduplication",
        "clickhouse batch insert compression",
        "docker sandbox network isolation readonly",
        "docker sandbox memory limit cgroup",
        "docker sandbox seccomp capabilities drop",
        "docker sandbox nonroot user containment",
    ]
    vecs = [_fake_ollama_embedding(t, dim=384) for t in texts]

    umap_engine = UMAPProjectionEngine()
    assert umap_engine.simulated is False
    coords = umap_engine.project(vecs, n_components=3, seed=42)
    assert len(coords) == len(vecs)
    assert all(len(c) == 3 and all(math.isfinite(x) for x in c) for c in coords)

    # Zero-norm vectors fall back cleanly from cosine to euclidean without NaNs
    vecs_with_zero = vecs[:5] + [[0.0] * 384]
    coords_zero = umap_engine.project(vecs_with_zero, n_components=3, seed=42)
    assert len(coords_zero) == 6
    assert all(math.isfinite(x) for row in coords_zero for x in row)

    hdbscan_engine = HDBSCANClusterEngine()
    assert hdbscan_engine.simulated is False
    labels, centroids = hdbscan_engine.cluster(vecs)
    assert len(labels) == len(vecs)
    assert all(0 <= lbl < len(centroids) for lbl in labels)
    assert len(centroids) >= 1
    assert all(len(c) == 384 for c in centroids)


@pytest.mark.engines
def test_vectors_real_ollama_umap_hdbscan_e2e(tmp_path, monkeypatch):
    import importlib.util as il_util

    from ollama_helpers import require_ollama

    from matrix_server.vectors import embed_texts_ollama

    require_ollama(monkeypatch, models=("all-minilm",))
    if il_util.find_spec("umap") is None or il_util.find_spec("sklearn") is None:
        pytest.skip("vectors-engines extra not installed")

    direct_vecs = embed_texts_ollama(["MATRIX vector embeddings smoke check"])
    assert len(direct_vecs) == 1
    assert len(direct_vecs[0]) == 384

    app = create_app(Settings(database_url=f"sqlite:///{tmp_path}/vec_live.db", admin_token="adm"))
    try:
        with TestClient(app) as client:
            auth = _create_project(client, "vector-live-ollama")
            _ingest_timed_traces(client, auth, ref_count=6, prod_count=5)

            proj_resp = client.get("/api/v1/vectors/projection", headers=auth)
            assert proj_resp.status_code == 200
            proj = proj_resp.json()
            assert proj["simulated"] is False
            assert proj["engine"] == "umap+hdbscan"
            assert proj["embedding"].startswith("ollama/")
            assert proj["metadata"]["simulated"] is False
            assert len(proj["points"]) >= 11

            drift_resp = client.get(
                "/api/v1/vectors/drift?reference_window_days=7&production_window_days=1",
                headers=auth,
            )
            assert drift_resp.status_code == 200
            drift = drift_resp.json()
            assert drift["simulated"] is False
            assert drift["engine"] == "hdbscan"
            assert drift["embedding"].startswith("ollama/")
            assert 0.0 <= drift["metrics"]["jsd"] <= 1.0
    finally:
        app.state.db_engine.dispose()


def test_parse_embedding_batch_edge_cases():
    from matrix_server.vectors import EngineUnavailable
    from matrix_server.vectors.embeddings import _parse_embedding_batch

    bad_payloads = [
        [],  # non-dict
        {"data": [{"index": 0, "embedding": [0.1, 0.2]}]},  # count mismatch when expected=2
        {"data": [{"index": 0, "embedding": [0.1]}, {"index": 0, "embedding": [0.2]}]},  # duplicate idx
        {"data": [{"index": 0, "embedding": [0.1]}, {"index": 2, "embedding": [0.2]}]},  # gap idx
        {"data": [{"index": True, "embedding": [0.1]}, {"index": 1, "embedding": [0.2]}]},  # bool idx
        {"data": [{"index": 0, "embedding": []}, {"index": 1, "embedding": [0.2]}]},  # empty vec
        {"data": [{"index": 0, "embedding": ["x"]}, {"index": 1, "embedding": [0.2]}]},  # str val
        {"data": [{"index": 0, "embedding": [True]}, {"index": 1, "embedding": [0.2]}]},  # bool val
        {"data": [{"index": 0, "embedding": [float("nan")]}, {"index": 1, "embedding": [0.2]}]},
        {"data": [{"index": 0, "embedding": [float("inf")]}, {"index": 1, "embedding": [0.2]}]},
    ]
    for payload in bad_payloads:
        with pytest.raises(EngineUnavailable):
            _parse_embedding_batch(payload, expected_count=2)


def test_ollama_embeddings_v1_suffix_and_error_paths(local_ollama_stub):
    from matrix_server.egress import LocalModelSettings
    from matrix_server.vectors import EngineUnavailable, embed_texts_ollama

    url, stub_state = local_ollama_stub
    v1_url = f"{url}/v1"
    settings = LocalModelSettings(
        local_model_endpoints=v1_url,
        local_llm_url=v1_url,
        local_embed_model="all-minilm",
    )

    assert embed_texts_ollama([], settings=settings) == []
    with pytest.raises(EngineUnavailable, match="empty text"):  # F-17: no vector is invented for a blank text
        embed_texts_ollama(["   ", "hello"], settings=settings)
    assert stub_state["calls"] == []
    vecs = embed_texts_ollama(["world", "hello"], settings=settings)
    assert len(vecs) == 2
    assert len(vecs[0]) == 384
    assert len(stub_state["calls"]) == 1

    stub_state["fail_embeddings"] = True
    with pytest.raises(EngineUnavailable, match="HTTP 500"):
        embed_texts_ollama(["error case"], settings=settings)


def test_umap_and_hdbscan_ragged_and_zero_future_warnings():
    import importlib.util as il_util
    import warnings

    from matrix_server.vectors import EngineUnavailable, HDBSCANClusterEngine, UMAPProjectionEngine

    if il_util.find_spec("umap") is None or il_util.find_spec("sklearn") is None:
        pytest.skip("vectors-engines extra not installed")

    ragged = [[1.0, 2.0], [3.0], [4.0, 5.0], [6.0, 7.0]]
    with pytest.raises(EngineUnavailable, match="ragged"):
        UMAPProjectionEngine().project(ragged, n_components=2)
    with pytest.raises(EngineUnavailable, match="ragged"):
        HDBSCANClusterEngine().cluster(ragged)

    vecs = [_fake_ollama_embedding(f"warning check topic {i}", dim=64) for i in range(10)]
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", FutureWarning)
        UMAPProjectionEngine().project(vecs, n_components=3, seed=42)
        HDBSCANClusterEngine().cluster(vecs)
    future_warnings = [w for w in caught if issubclass(w.category, FutureWarning)]
    assert future_warnings == []


def test_run_vector_projection_prefer_real_false_and_mixed_dims(local_ollama_stub):
    from matrix_server.egress import LocalModelSettings
    from matrix_server.vectors import run_vector_projection

    url, stub_state = local_ollama_stub
    settings = LocalModelSettings(
        local_model_endpoints=url,
        local_llm_url=url,
        local_embed_model="all-minilm",
    )
    qs = [QueryItem(id=f"q{i}", text=f"query text {i}") for i in range(4)]
    ds = [DocumentItem(id=f"d{i}", text=f"doc text {i}") for i in range(4)]

    no_real = run_vector_projection(qs, ds, prefer_real=False, settings=settings)
    assert no_real.simulated is True
    assert no_real.embedding == "hash-3gram (demo)"
    assert stub_state["calls"] == []

    # Mixed 8-dim precomputed + 384-dim Ollama embedding falls back cleanly to deterministic simulated=True
    mixed_qs = [QueryItem(id="q-pre", text="precomputed", embedding=[0.1] * 8)] + qs[1:]
    mixed_res = run_vector_projection(mixed_qs, ds, prefer_real=True, settings=settings)
    assert mixed_res.simulated is True
    assert mixed_res.embedding == "hash-3gram (demo)"


def _require_vectors_engines() -> None:
    import importlib.util as il_util

    if il_util.find_spec("umap") is None or il_util.find_spec("sklearn") is None:
        pytest.skip("vectors-engines extra not installed")


def _stub_settings(url: str):
    from matrix_server.egress import LocalModelSettings

    return LocalModelSettings(local_model_endpoints=url, local_llm_url=url, local_embed_model="all-minilm")


def test_projection_with_all_vectors_from_the_local_model_is_real(local_ollama_stub):
    """Control for the mixed-vector test below: the same stub, nothing precomputed, is `simulated=False`."""
    _require_vectors_engines()
    from matrix_server.vectors import run_vector_projection

    url, _state = local_ollama_stub
    qs = [QueryItem(id=f"q{i}", text=f"query text {i}") for i in range(6)]
    ds = [DocumentItem(id=f"d{i}", text=f"doc text {i}") for i in range(6)]
    res = run_vector_projection(qs, ds, prefer_real=True, settings=_stub_settings(url))
    assert res.simulated is False and res.embedding.startswith("ollama/")


def test_a_precomputed_vector_of_the_same_dimension_does_not_make_the_projection_real(local_ollama_stub):
    _require_vectors_engines()
    from matrix_server.vectors import run_vector_projection

    url, _state = local_ollama_stub
    qs = [QueryItem(id="q-pre", text="precomputed", embedding=[0.1] * 384)] + [
        QueryItem(id=f"q{i}", text=f"query text {i}") for i in range(1, 6)
    ]
    ds = [DocumentItem(id=f"d{i}", text=f"doc text {i}") for i in range(6)]
    res = run_vector_projection(qs, ds, prefer_real=True, settings=_stub_settings(url))
    # fixed behaviour: simulated=True (or an error), never real with vectors of an unknown origin
    assert res.simulated is True


def test_extract_items_from_spans_scores_and_max_items():
    from datetime import UTC, datetime

    from matrix_server.api.vectors import _extract_items_from_spans
    from matrix_server.domain.spans import Document, Span, SpanKind, TraceSummary

    now = datetime.now(UTC)

    class _StubStore:
        def list_traces(self, project_id: str, limit: int = 100):
            return [
                TraceSummary(
                    trace_id="t1",
                    name="root",
                    start_time=now,
                    end_time=now,
                    duration_ms=10.0,
                    status="ok",
                    span_count=2,
                    scores={"faithfulness": 0.4, "relevance": 0.8},
                )
            ], None

        def get_traces_batch(self, project_id: str, trace_ids: list[str]):
            summary, _ = self.list_traces(project_id)
            spans = [
                Span(
                    trace_id="t1",
                    span_id=f"s{i}",
                    name=f"span-{i}",
                    kind=SpanKind.LLM,
                    start_time=now,
                    end_time=now,
                    input=f"question {i}",
                    documents=[
                        Document(id=f"d{i}-a", content=f"doc {i}a", score=0.9),
                        Document(id=f"d{i}-b", content=f"doc {i}b", score=0.7),
                    ],
                )
                for i in range(3)
            ]
            return {"t1": (summary[0], spans)}

    qs, ds = _extract_items_from_spans(_StubStore(), "p1")
    assert len(qs) == 3
    assert len(ds) == 6
    assert all(q.score == pytest.approx(0.6) for q in qs)

    bounded_qs, bounded_ds = _extract_items_from_spans(_StubStore(), "p1", max_items=4)
    assert len(bounded_qs) + len(bounded_ds) == 4


# ==============================================================================
# Z1-L8: a blank text is left out, it does not send the whole batch to the hash
# ==============================================================================


def test_a_blank_text_is_left_out_of_the_projection_not_the_whole_batch(local_ollama_stub):
    _require_vectors_engines()
    from matrix_server.vectors import run_vector_projection

    url, state = local_ollama_stub
    qs = [QueryItem(id=f"q{i}", text=f"query text {i}") for i in range(6)] + [QueryItem(id="q-blank", text="   ")]
    ds = [DocumentItem(id=f"d{i}", text=f"doc text {i}") for i in range(6)] + [DocumentItem(id="d-blank", text="")]
    res = run_vector_projection(qs, ds, prefer_real=True, settings=_stub_settings(url))
    assert res.simulated is False and res.embedding == "ollama/all-minilm"
    ids = {p.id for p in res.points}
    assert "q-blank" not in ids and "d-blank" not in ids and len(ids) == 12
    assert sum(c["count"] for c in state["calls"]) == 12  # the blank texts were never sent to the model


def test_only_blank_texts_give_an_empty_projection(local_ollama_stub):
    from matrix_server.vectors import run_vector_projection

    url, state = local_ollama_stub
    res = run_vector_projection(
        [QueryItem(id="q", text=" \n\t")], [DocumentItem(id="d", text="")], settings=_stub_settings(url)
    )
    assert res.points == [] and res.simulated is True and state["calls"] == []


def test_blank_span_texts_are_not_extracted():
    from datetime import UTC, datetime

    from matrix_server.api.vectors import _extract_items_from_spans
    from matrix_server.domain.spans import Document, Span, SpanKind, TraceSummary

    now = datetime.now(UTC)

    class _StubStore:
        def list_traces(self, project_id: str, limit: int = 100):
            return [TraceSummary(trace_id="t1", name="root", start_time=now, end_time=now, duration_ms=1.0,
                                 status="ok", span_count=2)], None

        def get_traces_batch(self, project_id: str, trace_ids: list[str]):
            summary, _ = self.list_traces(project_id)
            spans = [
                Span(trace_id="t1", span_id="s0", name="blank", kind=SpanKind.LLM, start_time=now, end_time=now,
                     input="   ", documents=[Document(id="d-blank", content=" \n", score=0.5)]),
                Span(trace_id="t1", span_id="s1", name="real", kind=SpanKind.LLM, start_time=now, end_time=now,
                     input="a question", documents=[Document(id="d-real", content="a doc", score=0.5)]),
            ]
            return {"t1": (summary[0], spans)}

    qs, ds = _extract_items_from_spans(_StubStore(), "p1")
    assert [q.id for q in qs] == ["q-s1"] and [d.id for d in ds] == ["doc-d-real"]


def test_a_blank_span_input_keeps_real_embeddings_in_projection_and_drift(client_env, local_ollama_stub, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from opentelemetry.proto.trace.v1.trace_pb2 import Span as PbSpan
    from otlp_payloads import export_request, kvs

    url, _ = local_ollama_stub
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", url)
    monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", url)
    monkeypatch.setenv("MATRIX_LOCAL_EMBED_MODEL", "all-minilm")
    client, auth = client_env
    _ingest_timed_traces(client, auth, ref_count=6, prod_count=5)

    ns = int((datetime.now(UTC) - timedelta(minutes=5)).timestamp()) * 1_000_000_000
    blank = PbSpan(
        trace_id=bytes.fromhex(f"{0xEE01:032x}"), span_id=bytes.fromhex(f"{0xEF01:016x}"), name="blank-agent",
        kind=PbSpan.SPAN_KIND_SERVER, start_time_unix_nano=ns, end_time_unix_nano=ns + 1_000_000,
        attributes=kvs({
            "openinference.span.kind": "AGENT",
            "input.value": "   ",
            "retrieval.documents.0.document.id": "blank-doc",
            "retrieval.documents.0.document.content": " ",
        }),
    )
    resp = client.post("/v1/traces", content=export_request([blank]).SerializeToString(),
                       headers={"Content-Type": "application/x-protobuf", **auth})
    assert resp.status_code == 200

    proj = client.get("/api/v1/vectors/projection", headers=auth).json()
    assert proj["embedding"] == "ollama/all-minilm"  # not "hash-3gram (demo)" because of one blank input
    assert "doc-blank-doc" not in {p["id"] for p in proj["points"]}
    assert all(p["text_preview"].strip() for p in proj["points"])
    drift = client.get("/api/v1/vectors/drift?reference_window_days=7&production_window_days=1", headers=auth).json()
    assert drift["embedding"] == "ollama/all-minilm"


# ==============================================================================
# 7. AND-134: nothing simulated or invented on the normal path
# ==============================================================================


def test_projection_with_too_few_texts_says_how_many_are_missing(client_env):
    client, auth = client_env
    for url in ("/api/v1/vectors/projection", "/api/v1/vectors/projection?demo=true"):
        data = client.get(url, headers=auth).json()
        assert data["points"] == [] and data["clusters"] == []
        assert data["simulated"] is False and data["metadata"]["simulated"] is False
        assert data["insufficient_data"] == {
            "what": "texts (queries and retrieved documents) in the project's traces",
            "required": 6, "available": 0, "missing": 6,
        }


def test_drift_with_too_few_traces_is_insufficient_not_invented(client_env):
    client, auth = client_env
    for url in ("/api/v1/vectors/drift", "/api/v1/vectors/drift?demo=true"):
        data = client.get(url, headers=auth).json()
        assert data["status"] == "insufficient_data" and data["simulated"] is False
        assert data["history"] == [] and data["cluster_distribution"] == {"reference": {}, "production": {}}
        assert data["insufficient_data"]["required"] == {"reference": 5, "production": 3}
        assert data["insufficient_data"]["missing"] == 8
        assert data["metadata"]["simulated"] is False and data["metadata"]["mode"] == "insufficient_data"


def test_hash_embedding_is_demo_only_when_the_local_model_is_down(client_env):
    client, auth = client_env
    _ingest_timed_traces(client, auth, ref_count=6, prod_count=5)  # no Ollama configured in this fixture
    proj = client.get("/api/v1/vectors/projection", headers=auth).json()
    assert proj["points"] == [] and proj["simulated"] is False
    assert "local embedding model" in proj["unavailable"] and "demo=true" in proj["unavailable"]
    drift = client.get("/api/v1/vectors/drift", headers=auth).json()
    assert drift["status"] == "unavailable" and drift["simulated"] is False and "demo=true" in drift["unavailable"]
    # Asked for explicitly: the labelled demo
    demo = client.get("/api/v1/vectors/projection?demo=true", headers=auth).json()
    assert demo["simulated"] is True and demo["embedding"] == "hash-3gram (demo)" and demo["points"]
    assert not any(str(p.get("trace_id") or "").startswith("tr-syn-") for p in demo["points"])
    assert client.get("/api/v1/vectors/drift?demo=true", headers=auth).json()["simulated"] is True
