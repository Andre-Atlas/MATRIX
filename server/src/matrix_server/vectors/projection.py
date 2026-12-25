"""Pure, deterministic dimensional projection, clustering, and knowledge gap detection (Module 5)."""

from __future__ import annotations

import importlib.util
import inspect
import logging
import math
import random
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, Protocol

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from matrix_server.egress.local_models import LocalModelSettings

DEFAULT_PROJECTION_ENGINE = "pca-lite"
DEFAULT_EMBEDDING_LABEL = "hash-3gram (demo)"
logger = logging.getLogger("matrix_server.vectors.projection")


class EngineUnavailable(RuntimeError):
    """Raised when an optional analytics projection/clustering engine is not installed (ADR-009)."""


class ProjectionEngine(Protocol):
    """Interface for dimensional projection and clustering engines (ADR-009)."""

    name: str
    simulated: bool

    def project(
        self,
        embeddings: list[list[float]],
        n_components: int = 3,
        seed: int = 42,
    ) -> list[list[float]]: ...

    def cluster(
        self,
        embeddings: list[list[float]],
        k: int = 4,
        seed: int = 42,
    ) -> tuple[list[int], list[list[float]]]: ...


class VectorPoint(BaseModel):
    id: str
    x: float
    y: float
    z: float = 0.0
    kind: Literal["query", "document", "gap"]
    cluster_id: int
    text_preview: str
    score: float | None = None
    trace_id: str | None = None
    timestamp: str | None = None


class ClusterSummary(BaseModel):
    cluster_id: int
    label: str
    count: int
    centroid: list[float] = Field(default_factory=list)


class QueryItem(BaseModel):
    id: str
    text: str
    embedding: list[float] | None = None
    score: float | None = None  # e.g. faithfulness or retrieval confidence
    trace_id: str | None = None
    timestamp: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class DocumentItem(BaseModel):
    id: str
    text: str
    embedding: list[float] | None = None
    score: float | None = None
    trace_id: str | None = None
    timestamp: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


@dataclass(frozen=True)
class VectorProjectionResult:
    """Output of a vector projection + clustering pass with provenance."""

    points: list[VectorPoint]
    clusters: list[ClusterSummary]
    engine: str
    embedding: str
    simulated: bool


# --- Pure Vector Math & Embedding Utilities ---


def is_blank_text(text: str | None) -> bool:
    """A text with nothing to embed (empty or only whitespace). Z1-L8: such an item has no point on the
    map; it is left out of a projection instead of making the whole batch fall back to the hash."""
    return not (text or "").strip()


def deterministic_text_embedding(text: str, dim: int = 64) -> list[float]:
    """Pure-Python deterministic feature embedding using character 3-grams and Murmur/FNV-style hashing.

    Generates dense, unit-normalized vectors for arbitrary text when precomputed embeddings are absent.
    """
    clean_text = text.lower().strip()
    if not clean_text:
        return [0.0] * dim

    vec = [0.0] * dim
    # Extract word tokens and character trigrams
    words = re.findall(r"\w+", clean_text)
    for word in words:
        h = 2166136261
        for char in word:
            h = (h ^ ord(char)) * 16777619 & 0xFFFFFFFF
        idx = h % dim
        vec[idx] += 1.0

    # Character trigrams for morphological similarity
    padded = f"_{clean_text}_"
    for i in range(len(padded) - 2):
        trigram = padded[i : i + 3]
        h = 2166136261
        for char in trigram:
            h = (h ^ ord(char)) * 16777619 & 0xFFFFFFFF
        idx = h % dim
        vec[idx] += 0.5

    # L2 normalize
    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 1e-12:
        return [round(v / norm, 6) for v in vec]
    return [0.0] * dim


def _numpy():
    """numpy when installed (audit R-4: the vectorized paths below), else None and the pure-Python code
    runs. numpy comes with the `vectors-engines` extra; it is not a base dependency of the server."""
    if importlib.util.find_spec("numpy") is None:
        return None
    import numpy as np

    return np


def dot_product(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=False))


def vector_norm(a: list[float]) -> float:
    return math.sqrt(sum(x * x for x in a))


def cosine_similarity(a: list[float], b: list[float]) -> float:
    norm_a = vector_norm(a)
    norm_b = vector_norm(b)
    if norm_a < 1e-12 or norm_b < 1e-12:
        return 0.0
    val = dot_product(a, b) / (norm_a * norm_b)
    # Clamp to avoid floating point precision escape
    return max(-1.0, min(1.0, val))


def cosine_distance(a: list[float], b: list[float]) -> float:
    return max(0.0, 1.0 - cosine_similarity(a, b))


def euclidean_distance_sq(a: list[float], b: list[float]) -> float:
    return sum((x - y) ** 2 for x, y in zip(a, b, strict=False))


# --- Principal Component Analysis (PCA) Dimensional Projection ---


def project_embeddings(
    embeddings: list[list[float]],
    n_components: int = 3,
    max_iter: int = 30,
    seed: int = 42,
) -> list[list[float]]:
    """Projects high-dimensional embeddings to 2D or 3D using fast, deterministic PCA via power iteration.

    Returns coordinates of length `n_components` for each point.
    """
    if not embeddings:
        return []

    n = len(embeddings)
    dim = len(embeddings[0])

    if n == 1:
        return [[0.0] * n_components]

    # Handle small original dimension by zero padding
    if dim < n_components:
        padded = [vec + [0.0] * (n_components - dim) for vec in embeddings]
        return [[round(x, 6) for x in row[:n_components]] for row in padded]

    np = _numpy()
    if np is not None:
        return _project_embeddings_np(np, embeddings, n_components, max_iter, seed)

    # 1. Center the data matrix
    means = [sum(embeddings[i][d] for i in range(n)) / n for d in range(dim)]
    # A is (n x dim) centered
    matrix = [[embeddings[i][d] - means[d] for d in range(dim)] for i in range(n)]

    components: list[list[float]] = []

    # 2. Power iteration for top n_components eigenvectors
    for c in range(n_components):
        # Deterministic initialization
        rng = random.Random(seed + c * 101)
        v = [rng.gauss(0.0, 1.0) for _ in range(dim)]
        v_norm = vector_norm(v)
        if v_norm < 1e-12:
            v[c % dim] = 1.0
            v_norm = 1.0
        v = [x / v_norm for x in v]

        for _ in range(max_iter):
            # u = A * v (length n)
            u = [dot_product(matrix[i], v) for i in range(n)]
            # w = A^T * u (length dim)
            w = [sum(matrix[i][d] * u[i] for i in range(n)) for d in range(dim)]
            w_norm = vector_norm(w)
            if w_norm < 1e-12:
                break
            v = [x / w_norm for x in w]

        # Enforce deterministic sign convention (max absolute coefficient is positive)
        max_idx = max(range(dim), key=lambda d: abs(v[d]))
        if v[max_idx] < 0:
            v = [-x for x in v]

        components.append(v)

        # Deflate matrix: A <- A - (A * v) v^T
        u = [dot_product(matrix[i], v) for i in range(n)]
        for i in range(n):
            for d in range(dim):
                matrix[i][d] -= u[i] * v[d]

    # 3. Project original centered data onto principal components
    # Re-center original data
    orig_centered = [[embeddings[i][d] - means[d] for d in range(dim)] for i in range(n)]
    projections: list[list[float]] = []
    for i in range(n):
        coords = [round(dot_product(orig_centered[i], comp), 6) for comp in components]
        # Ensure exact length n_components
        while len(coords) < n_components:
            coords.append(0.0)
        projections.append(coords[:n_components])

    return projections


def _project_embeddings_np(np, embeddings, n_components: int, max_iter: int, seed: int) -> list[list[float]]:
    """Same algorithm as the pure-Python path (power iteration with deflation, same seeds and sign
    convention), on matrices: O(max_iter * n * dim) in C instead of Python loops (audit R-4)."""
    data = np.asarray(embeddings, dtype=float)
    centered = data - data.mean(axis=0)
    work = centered.copy()
    dim = data.shape[1]
    components = []
    for c in range(n_components):
        rng = random.Random(seed + c * 101)
        v = np.array([rng.gauss(0.0, 1.0) for _ in range(dim)])
        v_norm = float(np.linalg.norm(v))
        if v_norm < 1e-12:
            v[c % dim] = 1.0
            v_norm = 1.0
        v = v / v_norm
        for _ in range(max_iter):
            w = work.T @ (work @ v)
            w_norm = float(np.linalg.norm(w))
            if w_norm < 1e-12:
                break
            v = w / w_norm
        if v[int(np.argmax(np.abs(v)))] < 0:
            v = -v
        components.append(v)
        work -= np.outer(work @ v, v)
    projected = np.round(centered @ np.stack(components, axis=1), 6)
    return [[float(x) for x in row] for row in projected]


# --- Deterministic K-Means Clustering ---


def cluster_embeddings(
    embeddings: list[list[float]],
    k: int = 4,
    max_iter: int = 40,
    seed: int = 42,
) -> tuple[list[int], list[list[float]]]:
    """Performs deterministic k-means clustering.

    Uses greedy farthest-point initialization to guarantee deterministic and well-dispersed centroids.
    Returns (cluster_assignments, centroids).
    """
    n = len(embeddings)
    if n == 0:
        return [], []
    dim = len(embeddings[0])

    if k >= n:
        # Each point is its own cluster
        return list(range(n)), [list(vec) for vec in embeddings]
    if k <= 1:
        mean_vec = [sum(embeddings[i][d] for i in range(n)) / n for d in range(dim)]
        return [0] * n, [mean_vec]

    np = _numpy()
    if np is not None:
        return _cluster_embeddings_np(np, embeddings, k, max_iter)

    # Deterministic greedy farthest-point initialization
    # Centroid 0: point closest to the overall mean
    overall_mean = [sum(embeddings[i][d] for i in range(n)) / n for d in range(dim)]
    first_c_idx = min(range(n), key=lambda i: euclidean_distance_sq(embeddings[i], overall_mean))
    centroids: list[list[float]] = [list(embeddings[first_c_idx])]

    for _ in range(1, k):
        # Pick point furthest from nearest chosen centroid
        best_point_idx = -1
        max_min_dist = -1.0
        for i in range(n):
            min_dist = min(euclidean_distance_sq(embeddings[i], c) for c in centroids)
            if min_dist > max_min_dist:
                max_min_dist = min_dist
                best_point_idx = i
        centroids.append(list(embeddings[best_point_idx]))

    assignments = [0] * n

    for _ in range(max_iter):
        changed = False
        # Assignment step
        for i in range(n):
            best_cluster = min(
                range(k),
                key=lambda c: euclidean_distance_sq(embeddings[i], centroids[c]),
            )
            if assignments[i] != best_cluster:
                assignments[i] = best_cluster
                changed = True

        if not changed:
            break

        # Update step
        for c in range(k):
            members = [embeddings[i] for i in range(n) if assignments[i] == c]
            if members:
                m_len = len(members)
                centroids[c] = [sum(p[d] for p in members) / m_len for d in range(dim)]
            else:
                # Handle empty cluster by picking point furthest from its assigned centroid
                furthest_idx = max(
                    range(n),
                    key=lambda i: euclidean_distance_sq(embeddings[i], centroids[assignments[i]]),
                )
                centroids[c] = list(embeddings[furthest_idx])

    return assignments, centroids


def _sq_distances(np, points, centers):
    """(n, k) squared Euclidean distances without an (n, k, dim) temporary."""
    d = (points * points).sum(axis=1)[:, None] - 2.0 * (points @ centers.T) + (centers * centers).sum(axis=1)[None, :]
    return np.maximum(d, 0.0)


def _cluster_embeddings_np(np, embeddings, k: int, max_iter: int) -> tuple[list[int], list[list[float]]]:
    """Same algorithm as the pure-Python path (farthest-point start, Lloyd iterations, empty cluster
    re-seeded from the point furthest from its centroid), vectorized (audit R-4)."""
    points = np.asarray(embeddings, dtype=float)
    n = points.shape[0]
    mean = points.mean(axis=0)
    first = int(np.argmin(((points - mean) ** 2).sum(axis=1)))
    centroids = [points[first].copy()]
    nearest = _sq_distances(np, points, centroids[0][None, :])[:, 0]
    for _ in range(1, k):
        idx = int(np.argmax(nearest))
        centroids.append(points[idx].copy())
        nearest = np.minimum(nearest, _sq_distances(np, points, centroids[-1][None, :])[:, 0])
    centers = np.stack(centroids)
    assignments = np.zeros(n, dtype=int)
    for _ in range(max_iter):
        new = np.argmin(_sq_distances(np, points, centers), axis=1)
        if np.array_equal(new, assignments):
            break
        assignments = new
        for c in range(k):
            mask = assignments == c
            if mask.any():
                centers[c] = points[mask].mean(axis=0)
            else:
                own = ((points - centers[assignments]) ** 2).sum(axis=1)
                centers[c] = points[int(np.argmax(own))]
    return [int(a) for a in assignments], [[float(x) for x in row] for row in centers]


def assign_cluster_labels(
    assignments: list[int],
    texts: list[str],
    k: int,
) -> dict[int, str]:
    """Generates informative topic labels for each cluster by analyzing member texts."""
    labels: dict[int, str] = {}
    for c in range(k):
        members = [texts[i] for i in range(len(texts)) if assignments[i] == c]
        if not members:
            labels[c] = f"Cluster {c + 1}: General"
            continue

        # Extract top frequent terms (length > 3, alpha only)
        word_counts: dict[str, int] = {}
        for text in members:
            words = re.findall(r"[a-zA-Z]{3,}", text.lower())
            for w in words:
                if w not in {"what", "that", "this", "from", "with", "have", "will", "your", "they"}:
                    word_counts[w] = word_counts.get(w, 0) + 1

        if word_counts:
            sorted_words = sorted(word_counts.items(), key=lambda x: x[1], reverse=True)
            top_words = [w.capitalize() for w, _ in sorted_words[:2]]
            labels[c] = f"Cluster {c + 1}: {' / '.join(top_words)}"
        else:
            first_preview = members[0][:30].strip()
            labels[c] = f"Cluster {c + 1}: {first_preview or 'General'}"

    return labels


# --- Knowledge Gap Detection ---


def _min_cosine_distances(
    queries: list[list[float]], documents: list[list[float]]
) -> list[float | None]:
    """Per query, the cosine distance to its nearest document (None without documents). One matrix
    product with numpy instead of queries x documents Python dot products (audit R-4)."""
    if not documents:
        return [None] * len(queries)
    np = _numpy()
    if np is None or not queries:
        return [min(cosine_distance(q, d) for d in documents) for q in queries]
    q = np.asarray(queries, dtype=float)
    d = np.asarray(documents, dtype=float)
    qn = np.linalg.norm(q, axis=1)
    dn = np.linalg.norm(d, axis=1)
    denom = qn[:, None] * dn[None, :]
    with np.errstate(divide="ignore", invalid="ignore"):
        sims = np.where(denom >= 1e-24, (q @ d.T) / denom, 0.0)
    sims = np.where((qn[:, None] < 1e-12) | (dn[None, :] < 1e-12), 0.0, sims)
    return [float(x) for x in np.maximum(0.0, 1.0 - np.clip(sims, -1.0, 1.0)).min(axis=1)]


def identify_knowledge_gaps(
    queries: list[QueryItem],
    documents: list[DocumentItem],
    distance_threshold: float = 0.45,
    faithfulness_threshold: float = 0.60,
) -> set[str]:
    """Identifies knowledge gaps where queries lack close document context or exhibit poor faithfulness.

    A query is flagged as a knowledge gap if:
    1. Distance to nearest document embedding > distance_threshold (or no documents exist), OR
    2. Faithfulness/retrieval confidence score < faithfulness_threshold.
    """
    gap_ids: set[str] = set()
    doc_embeddings = [d.embedding or deterministic_text_embedding(d.text) for d in documents]
    q_embeddings = [q.embedding or deterministic_text_embedding(q.text) for q in queries]
    min_dists = _min_cosine_distances(q_embeddings, doc_embeddings)

    for q, min_dist in zip(queries, min_dists, strict=True):
        is_gap = False

        # Check retrieval semantic distance
        if min_dist is None or min_dist > distance_threshold:
            is_gap = True

        # Check faithfulness/quality score threshold if provided
        if q.score is not None and q.score < faithfulness_threshold:
            is_gap = True

        if is_gap:
            gap_ids.add(q.id)

    return gap_ids


# --- End-to-End Vector Projection Builder ---


def _assemble_projection_output(
    all_items: list[
        tuple[str, str, Literal["query", "document", "gap"], list[float], float | None, str | None, str | None]
    ],
    coords: list[list[float]],
    cluster_assignments: list[int],
    centroid_coords: list[list[float]],
    n_components: int,
) -> tuple[list[VectorPoint], list[ClusterSummary]]:
    texts = [item[1] for item in all_items]
    k_clusters = max(cluster_assignments) + 1 if cluster_assignments else 0
    cluster_labels = assign_cluster_labels(cluster_assignments, texts, k=k_clusters)

    points: list[VectorPoint] = []
    for i, (item_id, text, kind, _, score, trace_id, ts) in enumerate(all_items):
        coord = coords[i]
        x = coord[0] if len(coord) > 0 else 0.0
        y = coord[1] if len(coord) > 1 else 0.0
        z = coord[2] if len(coord) > 2 else 0.0

        preview = text[:200] + "..." if len(text) > 200 else text

        points.append(
            VectorPoint(
                id=item_id,
                x=x,
                y=y,
                z=z,
                kind=kind,
                cluster_id=cluster_assignments[i],
                text_preview=preview,
                score=score,
                trace_id=trace_id,
                timestamp=ts,
            )
        )

    clusters: list[ClusterSummary] = []
    for c in range(k_clusters):
        count = sum(1 for a in cluster_assignments if a == c)
        centroid = centroid_coords[c] if c < len(centroid_coords) else [0.0] * n_components
        clusters.append(
            ClusterSummary(
                cluster_id=c,
                label=cluster_labels.get(c, f"Cluster {c + 1}"),
                count=count,
                centroid=[round(val, 4) for val in centroid],
            )
        )

    return points, clusters


def build_vector_projection(
    queries: list[QueryItem],
    documents: list[DocumentItem],
    n_components: int = 3,
    k_clusters: int | None = None,
    distance_threshold: float = 0.45,
    faithfulness_threshold: float = 0.60,
) -> tuple[list[VectorPoint], list[ClusterSummary]]:
    """Builds the deterministic 2D/3D projection with clustering, knowledge gaps, and metadata."""
    q_embs = [q.embedding or deterministic_text_embedding(q.text) for q in queries]
    d_embs = [d.embedding or deterministic_text_embedding(d.text) for d in documents]
    q_items = [
        q if q.embedding else q.model_copy(update={"embedding": emb})
        for q, emb in zip(queries, q_embs, strict=True)
    ]
    d_items = [
        d if d.embedding else d.model_copy(update={"embedding": emb})
        for d, emb in zip(documents, d_embs, strict=True)
    ]

    gap_ids = identify_knowledge_gaps(
        queries=q_items,
        documents=d_items,
        distance_threshold=distance_threshold,
        faithfulness_threshold=faithfulness_threshold,
    )

    all_items: list[
        tuple[str, str, Literal["query", "document", "gap"], list[float], float | None, str | None, str | None]
    ] = []

    for q, emb in zip(queries, q_embs, strict=True):
        kind: Literal["query", "document", "gap"] = "gap" if q.id in gap_ids else "query"
        all_items.append((q.id, q.text, kind, emb, q.score, q.trace_id, q.timestamp))

    for d, emb in zip(documents, d_embs, strict=True):
        all_items.append((d.id, d.text, "document", emb, d.score, d.trace_id, d.timestamp))

    if not all_items:
        return [], []

    embeddings = [item[3] for item in all_items]
    n = len(all_items)

    coords = project_embeddings(embeddings, n_components=n_components)

    if k_clusters is None:
        k_clusters = min(max(2, int(math.sqrt(n / 2))), 8)
    k_clusters = min(k_clusters, n)

    cluster_assignments, centroids = cluster_embeddings(embeddings, k=k_clusters)
    centroid_coords = project_embeddings(centroids, n_components=n_components)

    return _assemble_projection_output(all_items, coords, cluster_assignments, centroid_coords, n_components)


def run_vector_projection(
    queries: list[QueryItem],
    documents: list[DocumentItem],
    n_components: int = 3,
    k_clusters: int | None = None,
    distance_threshold: float = 0.45,
    faithfulness_threshold: float = 0.60,
    *,
    prefer_real: bool = True,
    used_synthetic_data: bool = False,
    project_id: str | None = None,
    session_factory: Callable[[], Session] | None = None,
    settings: LocalModelSettings | None = None,
) -> VectorProjectionResult:
    """Runs vector embedding (Ollama when available), UMAP projection, and HDBSCAN clustering.

    `simulated` says where the vectors came from: False only for the local model's own embeddings of real texts, True
    for the hash-3gram fallback, vectors of unknown origin and synthetic data. How the map was drawn is `engine`:
    `umap+hdbscan`, or `pca-lite` (PCA and k-means over the same vectors) where the `vectors-engines` extra is not
    installed, as in the compose image. PCA of real embeddings is another real method, not a simulation: labelled as
    one, every project with six texts broke the "nothing simulated" criterion of the scope (Z1, ciclo 11).
    """
    if not queries and not documents:
        return VectorProjectionResult(
            points=[],
            clusters=[],
            engine=DEFAULT_PROJECTION_ENGINE,
            embedding=DEFAULT_EMBEDDING_LABEL,
            simulated=True,
        )

    from matrix_server.vectors.embeddings import embed_texts

    # Z1-L8: a blank text without a vector of its own has nothing to embed (F-17: no vector is invented
    # for it). Leave just that item out of the map; one of them must not send the whole batch to the hash.
    kept_queries = [q for q in queries if q.embedding or not is_blank_text(q.text)]
    kept_documents = [d for d in documents if d.embedding or not is_blank_text(d.text)]
    dropped_blank = len(queries) + len(documents) - len(kept_queries) - len(kept_documents)
    if dropped_blank:
        logger.info("Left %d blank text(s) out of the vector projection (nothing to embed).", dropped_blank)
        queries, documents = kept_queries, kept_documents
        if not queries and not documents:
            return VectorProjectionResult(
                points=[],
                clusters=[],
                engine=DEFAULT_PROJECTION_ENGINE,
                embedding=DEFAULT_EMBEDDING_LABEL,
                simulated=True,
            )

    prefer_real_eff = prefer_real and not used_synthetic_data
    missing_texts = [q.text for q in queries if not q.embedding] + [
        d.text for d in documents if not d.embedding
    ]
    if missing_texts:
        emb_res = embed_texts(
            missing_texts,
            prefer_real=prefer_real_eff,
            project_id=project_id,
            session_factory=session_factory,
            settings=settings,
        )
        q_missing = sum(1 for q in queries if not q.embedding)
        q_iter = iter(emb_res.vectors[:q_missing])
        d_iter = iter(emb_res.vectors[q_missing:])
        q_embs = [q.embedding if q.embedding else next(q_iter) for q in queries]
        d_embs = [d.embedding if d.embedding else next(d_iter) for d in documents]
        embedding_label = emb_res.embedding_label
        real_embeddings = not emb_res.simulated
        if real_embeddings and len(missing_texts) < len(queries) + len(documents):
            # F-10: a vector the caller supplied comes from a space we cannot vouch for; next to the
            # model's own vectors it would make a projection labelled real out of mixed spaces.
            real_embeddings = False
            embedding_label = f"{embedding_label}+caller-supplied"
    else:
        q_embs = [list(q.embedding or []) for q in queries]
        d_embs = [list(d.embedding or []) for d in documents]
        embedding_label = DEFAULT_EMBEDDING_LABEL
        real_embeddings = False

    # Ensure homogeneous vector dimensions before distance/projection math.
    all_dims = {len(v) for v in (*q_embs, *d_embs)}
    if len(all_dims) != 1 or next(iter(all_dims)) == 0:
        logger.warning(
            "Inhomogeneous embedding dimensions (%s); falling back to %s.",
            sorted(all_dims),
            DEFAULT_EMBEDDING_LABEL,
        )
        q_embs = [deterministic_text_embedding(q.text) for q in queries]
        d_embs = [deterministic_text_embedding(d.text) for d in documents]
        embedding_label = DEFAULT_EMBEDDING_LABEL
        real_embeddings = False

    q_items = [
        q if q.embedding == emb else q.model_copy(update={"embedding": emb})
        for q, emb in zip(queries, q_embs, strict=True)
    ]
    d_items = [
        d if d.embedding == emb else d.model_copy(update={"embedding": emb})
        for d, emb in zip(documents, d_embs, strict=True)
    ]

    gap_ids = identify_knowledge_gaps(
        queries=q_items,
        documents=d_items,
        distance_threshold=distance_threshold,
        faithfulness_threshold=faithfulness_threshold,
    )

    all_items: list[
        tuple[str, str, Literal["query", "document", "gap"], list[float], float | None, str | None, str | None]
    ] = []
    for q, emb in zip(queries, q_embs, strict=True):
        kind: Literal["query", "document", "gap"] = "gap" if q.id in gap_ids else "query"
        all_items.append((q.id, q.text, kind, emb, q.score, q.trace_id, q.timestamp))
    for d, emb in zip(documents, d_embs, strict=True):
        all_items.append((d.id, d.text, "document", emb, d.score, d.trace_id, d.timestamp))

    embeddings = [item[3] for item in all_items]
    n = len(all_items)

    real_projection = False
    real_clustering = False
    coords: list[list[float]] = []
    cluster_assignments: list[int] = []
    centroid_coords: list[list[float]] = []

    if prefer_real_eff and real_embeddings and n >= 4:
        try:
            coords = UMAPProjectionEngine().project(embeddings, n_components=n_components)
            cluster_assignments, _ = HDBSCANClusterEngine().cluster(embeddings)
            real_projection = True
            real_clustering = True
        except EngineUnavailable as exc:
            logger.info("Falling back to PCA-lite projection/clustering: %s", exc)

    if real_projection and real_clustering:
        k_eff = max(cluster_assignments) + 1 if cluster_assignments else 0
        for c in range(k_eff):
            members = [coords[i] for i, lbl in enumerate(cluster_assignments) if lbl == c]
            if members:
                centroid_coords.append(
                    [sum(mc[d] for mc in members) / len(members) for d in range(n_components)]
                )
            else:
                centroid_coords.append([0.0] * n_components)
        engine_label = "umap+hdbscan"
    else:
        coords = project_embeddings(embeddings, n_components=n_components)
        k_eff = k_clusters if k_clusters is not None else min(max(2, int(math.sqrt(n / 2))), 8)
        k_eff = min(k_eff, n)
        cluster_assignments, raw_centroids = cluster_embeddings(embeddings, k=k_eff)
        centroid_coords = project_embeddings(raw_centroids, n_components=n_components)
        engine_label = DEFAULT_PROJECTION_ENGINE

    points, clusters = _assemble_projection_output(
        all_items, coords, cluster_assignments, centroid_coords, n_components
    )
    simulated = used_synthetic_data or not real_embeddings
    return VectorProjectionResult(
        points=points,
        clusters=clusters,
        engine=engine_label,
        embedding=embedding_label,
        simulated=simulated,
    )


# --- Projection Engine Implementations (ADR-009 / ADR-016) ---


class PCALiteEngine:
    """Deterministic PCA and k-means, with numpy only. `simulated` here is the stand-alone default: a map says whether it is
    simulated by its embeddings (`run_vector_projection`)."""

    name: str = DEFAULT_PROJECTION_ENGINE
    simulated: bool = True

    def project(
        self,
        embeddings: list[list[float]],
        n_components: int = 3,
        seed: int = 42,
    ) -> list[list[float]]:
        return project_embeddings(embeddings, n_components=n_components, seed=seed)

    def cluster(
        self,
        embeddings: list[list[float]],
        k: int = 4,
        seed: int = 42,
    ) -> tuple[list[int], list[list[float]]]:
        return cluster_embeddings(embeddings, k=k, seed=seed)


class UMAPProjectionEngine:
    """Real UMAP projection engine (requires optional extra `vectors-engines`)."""

    name: str = "umap"
    simulated: bool = False

    def _import_umap(self) -> tuple[Any, Any]:
        if importlib.util.find_spec("umap") is None or importlib.util.find_spec("numpy") is None:
            raise EngineUnavailable(
                "UMAP projection engine is unavailable: install optional extra 'vectors-engines' "
                "(uv sync --extra vectors-engines)."
            )
        try:
            import numpy as np
            import umap
        except ImportError as exc:
            raise EngineUnavailable(
                "UMAP projection engine failed to import: install optional extra 'vectors-engines'."
            ) from exc
        return np, umap

    def project(
        self,
        embeddings: list[list[float]],
        n_components: int = 3,
        seed: int = 42,
    ) -> list[list[float]]:
        np, umap_mod = self._import_umap()
        if n_components < 1:
            raise ValueError("n_components must be >= 1")
        if not embeddings:
            return []
        n = len(embeddings)
        if n < 4:
            raise EngineUnavailable("UMAP projection requires at least 4 embeddings.")

        try:
            arr = np.asarray(embeddings, dtype=np.float32)
        except (TypeError, ValueError) as exc:
            raise EngineUnavailable("UMAP projection received malformed or ragged embeddings.") from exc
        if arr.ndim != 2 or arr.shape[1] == 0 or not np.isfinite(arr).all():
            raise EngineUnavailable("UMAP projection received malformed or non-finite embeddings.")

        norms = np.linalg.norm(arr, axis=1)
        metric = "euclidean" if bool((norms < 1e-12).any()) else "cosine"
        n_comp_eff = min(n_components, n - 1)
        n_neighbors = min(15, max(2, n - 1))
        init = "spectral" if n > n_comp_eff + 2 else "random"

        kwargs: dict[str, Any] = {
            "n_components": n_comp_eff,
            "n_neighbors": n_neighbors,
            "min_dist": 0.1,
            "metric": metric,
            "init": init,
            "random_state": seed,
            "n_jobs": 1,
        }
        if "compatibility_layout" in inspect.signature(umap_mod.UMAP).parameters:
            kwargs["compatibility_layout"] = False

        try:
            projected = umap_mod.UMAP(**kwargs).fit_transform(arr)
        except Exception as exc:
            raise EngineUnavailable(f"UMAP projection failed: {exc}") from exc

        if not np.isfinite(projected).all():
            raise EngineUnavailable("UMAP projection produced non-finite coordinates.")

        out: list[list[float]] = []
        for row in projected.tolist():
            coords = [round(float(val), 6) for val in row]
            while len(coords) < n_components:
                coords.append(0.0)
            out.append(coords[:n_components])
        return out

    def cluster(
        self,
        embeddings: list[list[float]],
        k: int = 4,
        seed: int = 42,
    ) -> tuple[list[int], list[list[float]]]:
        return HDBSCANClusterEngine().cluster(embeddings, k=k, seed=seed)


class HDBSCANClusterEngine:
    """Real HDBSCAN clustering engine (requires optional extra `vectors-engines`)."""

    name: str = "hdbscan"
    simulated: bool = False

    def _import_hdbscan(self) -> tuple[Any, Any]:
        if importlib.util.find_spec("sklearn") is None or importlib.util.find_spec("numpy") is None:
            raise EngineUnavailable(
                "HDBSCAN clustering engine is unavailable: install optional extra 'vectors-engines' "
                "(uv sync --extra vectors-engines)."
            )
        try:
            import numpy as np
            from sklearn.cluster import HDBSCAN
        except ImportError as exc:
            raise EngineUnavailable(
                "HDBSCAN clustering engine failed to import: install optional extra 'vectors-engines'."
            ) from exc
        return np, HDBSCAN

    def project(
        self,
        embeddings: list[list[float]],
        n_components: int = 3,
        seed: int = 42,
    ) -> list[list[float]]:
        return UMAPProjectionEngine().project(embeddings, n_components=n_components, seed=seed)

    def cluster(
        self,
        embeddings: list[list[float]],
        k: int = 4,
        seed: int = 42,
    ) -> tuple[list[int], list[list[float]]]:
        np, hdbscan_cls = self._import_hdbscan()
        if not embeddings:
            return [], []
        n = len(embeddings)
        if n == 1:
            return [0], [list(embeddings[0])]

        try:
            arr = np.asarray(embeddings, dtype=np.float64)
        except (TypeError, ValueError) as exc:
            raise EngineUnavailable("HDBSCAN clustering received malformed or ragged embeddings.") from exc
        if arr.ndim != 2 or arr.shape[1] == 0 or not np.isfinite(arr).all():
            raise EngineUnavailable("HDBSCAN clustering received malformed or non-finite embeddings.")

        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        safe_norms = np.where(norms > 1e-12, norms, 1.0)
        normed = arr / safe_norms

        min_cluster_size = max(2, min(5, n // 3 if n >= 6 else 2))
        min_samples = max(1, min(min_cluster_size, 2))
        kwargs: dict[str, Any] = {
            "min_cluster_size": min_cluster_size,
            "min_samples": min_samples,
            "metric": "euclidean",
        }
        if "copy" in inspect.signature(hdbscan_cls).parameters:
            kwargs["copy"] = True

        try:
            raw_labels = [int(x) for x in hdbscan_cls(**kwargs).fit_predict(normed).tolist()]
        except Exception as exc:
            raise EngineUnavailable(f"HDBSCAN clustering failed: {exc}") from exc

        real_ids = sorted({lbl for lbl in raw_labels if lbl >= 0})
        id_map = {old: idx for idx, old in enumerate(real_ids)}
        noise_id = len(real_ids) if real_ids else 0
        mapped = [id_map[lbl] if lbl >= 0 else noise_id for lbl in raw_labels]

        num_clusters = max(mapped) + 1
        dim = len(embeddings[0])
        centroids: list[list[float]] = []
        for c in range(num_clusters):
            members = [embeddings[i] for i, lbl in enumerate(mapped) if lbl == c]
            centroids.append([sum(p[d] for p in members) / len(members) for d in range(dim)])

        return mapped, centroids


def get_projection_engine(name: str = DEFAULT_PROJECTION_ENGINE) -> ProjectionEngine:
    """Returns a ProjectionEngine instance by name ('pca-lite', 'umap', 'hdbscan')."""
    norm = name.strip().lower()
    if norm in ("pca-lite", "pca", "default"):
        return PCALiteEngine()
    if norm == "umap":
        return UMAPProjectionEngine()
    if norm == "hdbscan":
        return HDBSCANClusterEngine()
    raise EngineUnavailable(f"Unknown projection engine '{name}'. Supported: pca-lite, umap, hdbscan.")

