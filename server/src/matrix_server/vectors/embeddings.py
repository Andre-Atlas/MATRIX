"""Ollama / OpenAI-compatible local embeddings client for Vectors (ADR-016, L5/A1)."""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from sqlalchemy.orm import Session

from matrix_server.egress.local_models import (
    LocalModelSettings,
    get_local_model_settings,
    local_llm_available,
    local_model_client,
    resolve_local_model_base_url,
)
from matrix_server.egress.policy import EgressError
from matrix_server.vectors.projection import (
    DEFAULT_EMBEDDING_LABEL,
    EngineUnavailable,
    deterministic_text_embedding,
)

logger = logging.getLogger("matrix_server.vectors.embeddings")


@dataclass(frozen=True)
class EmbeddingResult:
    """Result of embedding a batch of texts, with strict `simulated` provenance."""

    vectors: list[list[float]]
    embedding_label: str
    simulated: bool


def _parse_embedding_batch(payload: object, expected_count: int) -> list[list[float]]:
    if not isinstance(payload, dict):
        raise EngineUnavailable("Ollama embeddings response must be a JSON object.")
    data = payload.get("data")
    if not isinstance(data, list) or len(data) != expected_count:
        raise EngineUnavailable(
            f"Ollama embeddings response length mismatch (expected {expected_count})."
        )

    indexed_items: list[tuple[int, dict[object, object]]] = []
    for pos, item in enumerate(data):
        if not isinstance(item, dict):
            raise EngineUnavailable("Ollama embeddings entry must be a JSON object.")
        raw_idx = item.get("index", pos)
        if isinstance(raw_idx, bool) or not isinstance(raw_idx, int):
            raise EngineUnavailable("Ollama embeddings entry index must be an integer.")
        indexed_items.append((raw_idx, item))

    indexed_items.sort(key=lambda pair: pair[0])
    indices = [idx for idx, _ in indexed_items]
    if indices != list(range(expected_count)):
        raise EngineUnavailable("Ollama embeddings entry indices must cover 0..N-1 uniquely.")

    vectors: list[list[float]] = []
    for _, item in indexed_items:
        raw_vec = item.get("embedding")
        if not isinstance(raw_vec, list) or not raw_vec:
            raise EngineUnavailable("Ollama embeddings entry contains empty or non-list embedding.")
        vec: list[float] = []
        for val in raw_vec:
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                raise EngineUnavailable("Ollama embedding contains non-numeric value.")
            fval = float(val)
            if not math.isfinite(fval):
                raise EngineUnavailable("Ollama embedding contains non-finite value.")
            vec.append(fval)
        vectors.append(vec)
    return vectors


def embed_texts_ollama(
    texts: Sequence[str],
    *,
    model: str | None = None,
    project_id: str | None = None,
    session_factory: Callable[[], Session] | None = None,
    timeout: float = 60.0,
    batch_size: int = 32,
    max_chars: int = 2000,
    settings: LocalModelSettings | None = None,
) -> list[list[float]]:
    """Computes embeddings via the operator-trusted local model server (never direct httpx)."""
    if not texts:
        return []
    if any(not (t or "").strip() for t in texts):
        # F-17: a single space would get a real-looking vector for "nothing" and a point on the map
        raise EngineUnavailable("an empty text has no embedding")

    settings = settings or get_local_model_settings()
    base = resolve_local_model_base_url(settings)
    if base is None:
        raise EngineUnavailable(
            "Local model endpoint is not configured in MATRIX_LOCAL_MODEL_ENDPOINTS."
        )

    embed_model = (model or settings.local_embed_model).strip() or "all-minilm"
    embeddings_url = f"{base}/embeddings" if base.endswith("/v1") else f"{base}/v1/embeddings"
    client = local_model_client(
        purpose="embedding",
        project_id=project_id,
        session_factory=session_factory,
        timeout=timeout,
        max_response_bytes=20_000_000,
        settings=settings,
    )

    step = max(1, batch_size)
    all_vectors: list[list[float]] = []
    expected_dim: int | None = None

    for start in range(0, len(texts), step):
        raw_batch = texts[start : start + step]
        batch = [(t or "").strip()[:max_chars] for t in raw_batch]
        try:
            resp = client.post(
                embeddings_url,
                json={"model": embed_model, "input": batch},
            )
        except EgressError as exc:
            raise EngineUnavailable(f"Ollama embeddings request failed: {exc.reason}") from exc

        if not resp.is_success:
            raise EngineUnavailable(
                f"Ollama embeddings endpoint returned HTTP {resp.status_code}."
            )

        try:
            payload = resp.json()
        except (ValueError, TypeError) as exc:
            raise EngineUnavailable("Ollama embeddings endpoint returned invalid JSON.") from exc

        batch_vecs = _parse_embedding_batch(payload, len(batch))
        for vec in batch_vecs:
            if expected_dim is None:
                expected_dim = len(vec)
            elif len(vec) != expected_dim:
                raise EngineUnavailable(
                    f"Ollama embeddings returned inconsistent dimension ({len(vec)} vs {expected_dim})."
                )
        all_vectors.extend(batch_vecs)

    return all_vectors


def embed_texts(
    texts: Sequence[str],
    *,
    prefer_real: bool = True,
    model: str | None = None,
    project_id: str | None = None,
    session_factory: Callable[[], Session] | None = None,
    settings: LocalModelSettings | None = None,
) -> EmbeddingResult:
    """Embeds texts with Ollama when available and allowed, else deterministic hash-3gram fallback.

    The vectors stay aligned with `texts`, so a blank text (which the local model never embeds, F-17)
    sends the whole call to the fallback. Callers drop blank texts first (`is_blank_text`, Z1-L8)."""
    if not texts:
        return EmbeddingResult(vectors=[], embedding_label=DEFAULT_EMBEDDING_LABEL, simulated=True)

    settings = settings or get_local_model_settings()
    embed_model = (model or settings.local_embed_model).strip() or "all-minilm"

    if prefer_real and resolve_local_model_base_url(settings) is not None and local_llm_available(settings=settings):
        try:
            vecs = embed_texts_ollama(
                texts,
                model=embed_model,
                project_id=project_id,
                session_factory=session_factory,
                settings=settings,
            )
            return EmbeddingResult(
                vectors=vecs,
                embedding_label=f"ollama/{embed_model}",
                simulated=False,
            )
        except EngineUnavailable as exc:
            logger.warning("Falling back to deterministic embeddings: %s", exc)

    return EmbeddingResult(
        vectors=[deterministic_text_embedding(t) for t in texts],
        embedding_label=DEFAULT_EMBEDDING_LABEL,
        simulated=True,
    )


__all__ = [
    "EmbeddingResult",
    "embed_texts",
    "embed_texts_ollama",
]
