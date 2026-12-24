"""Where a synthetic job reads its texts, and which generator it uses (D1 of ciclo 10, AND-120).

Sources: a pinned dataset version (the contexts of its commit items, else their question and reference answer), an
artifact of the project (UTF-8 text, read up to `MAX_ARTIFACT_BYTES`) or texts given inline. The generator is the
local model (`ollama`, default model `qwen2.5:7b`, or `MATRIX_SYNTHETIC_MODEL`) or the deterministic `fake`, which
is labeled simulated. Endpoints and keys never come from the request (ADR-016, ADR-018): the local model server is
the operator's, and a paid provider cannot be asked for.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, BinaryIO

from sqlalchemy import select
from sqlalchemy.orm import Session

from matrix_server.evals.providers import (
    DEFAULT_LOCAL_JUDGE_MODEL,
    HashingEmbedder,
    OllamaEmbedder,
    OllamaProvider,
)
from matrix_server.storage.models import DatasetCommitItem
from matrix_server.synthetic.generator import FakeSynthesizer, LLMSynthesizer, Synthesizer

MAX_ARTIFACT_BYTES = 2_000_000
MAX_TEXTS = 200
MAX_TEXT_CHARS = 100_000
MAX_INLINE_CHARS = 1_000_000
# Items of a dataset version a job reads: the generator only needs `max_chunks` chunks of them.
MAX_SOURCE_ITEMS = 5_000
TEXT_MEDIA_PREFIXES = ("text/",)
TEXT_MEDIA_TYPES = frozenset({"application/json", "application/x-ndjson", "application/jsonl",
                              "application/markdown", "application/xml", "application/yaml",
                              "application/x-yaml"})
GENERATION_TIMEOUT_S = 300.0


class SourceError(ValueError):
    """The source cannot be read as configured; the message is safe to show. Retrying cannot help."""

    non_retryable = True


def is_text_media(media_type: str | None) -> bool:
    value = (media_type or "").split(";")[0].strip().lower()
    return value.startswith(TEXT_MEDIA_PREFIXES) or value in TEXT_MEDIA_TYPES


def _item_texts(item: DatasetCommitItem) -> list[str]:
    contexts = [c for c in (item.context or []) if isinstance(c, str) and c.strip()]
    if contexts:
        return contexts
    parts = [v for v in (item.input or {}).values() if isinstance(v, str) and v.strip()]
    if isinstance(item.expected_output, str) and item.expected_output.strip():
        parts.append(item.expected_output)
    return ["\n\n".join(parts)] if parts else []


def dataset_version_texts(session: Session, project_id: str, commit_id: str) -> list[tuple[str, str]]:
    items = session.scalars(
        select(DatasetCommitItem)
        .where(DatasetCommitItem.commit_id == commit_id, DatasetCommitItem.project_id == project_id)
        .order_by(DatasetCommitItem.item_key)
        .limit(MAX_SOURCE_ITEMS)
    ).all()
    out: list[tuple[str, str]] = []
    for item in items:
        for n, text in enumerate(_item_texts(item)):
            out.append((f"item:{item.item_key}" + (f"#{n}" if n else ""), text))
    return out


def artifact_text(stream: BinaryIO) -> str:
    """The artifact's bytes as text; more than `MAX_ARTIFACT_BYTES` is refused, invalid UTF-8 is replaced."""
    try:
        data = stream.read(MAX_ARTIFACT_BYTES + 1)
    finally:
        stream.close()
    if len(data) > MAX_ARTIFACT_BYTES:
        raise SourceError(f"artifact too large for synthetic generation (limit {MAX_ARTIFACT_BYTES} bytes)")
    return data.decode("utf-8", errors="replace")


def load_texts(session: Session, project_id: str, source: dict[str, Any],
               open_artifact: Callable[[str, str], BinaryIO] | None = None) -> list[tuple[str, str]]:
    """`(label, text)` pairs of a stored source (`SyntheticJob.source`)."""
    kind = source.get("type")
    if kind == "texts":
        return [(f"text:{i}", str(t)) for i, t in enumerate(source.get("texts") or [])]
    if kind == "dataset_version":
        return dataset_version_texts(session, project_id, str(source.get("commit_id") or ""))
    if kind == "artifact":
        if open_artifact is None:
            raise SourceError("no artifact store")
        try:
            stream = open_artifact(project_id, str(source.get("sha256") or ""))
        except (FileNotFoundError, KeyError, OSError) as exc:
            raise SourceError("the artifact's content is gone") from exc
        return [(f"artifact:{source.get('artifact_id')}", artifact_text(stream))]
    raise SourceError(f"unknown source type {kind!r}")


# --------------------------------------------------------------------------- generator


def default_model() -> str:
    return (os.environ.get("MATRIX_SYNTHETIC_MODEL") or "").strip() or DEFAULT_LOCAL_JUDGE_MODEL


@dataclass
class GeneratorSetup:
    synthesizer: Synthesizer
    embed: Callable[[list[str]], list[list[float]]]
    kind: str
    model: str | None
    embedder: str
    simulated: bool


def check_generator(requested: dict[str, Any] | None) -> tuple[str, str | None]:
    """`(provider, model)` the job will use; an unapproved or cloud local model raises `ProviderError`."""
    provider = str((requested or {}).get("provider") or "ollama")
    if provider == "fake":
        return "fake", None
    model = str((requested or {}).get("name") or "") or default_model()
    OllamaProvider()._check_model(model)
    return provider, model


def build_generator(requested: dict[str, Any] | None) -> GeneratorSetup:
    provider, model = check_generator(requested)
    if provider == "fake":
        hashing = HashingEmbedder()
        return GeneratorSetup(synthesizer=FakeSynthesizer(), embed=hashing.embed, kind="fake", model=None,
                              embedder="HashingEmbedder", simulated=True)
    assert model is not None
    embedder = OllamaEmbedder()
    return GeneratorSetup(
        synthesizer=LLMSynthesizer(OllamaProvider(timeout=GENERATION_TIMEOUT_S), model),
        embed=embedder.embed,
        kind="llm",
        model=model,
        embedder=f"OllamaEmbedder:{embedder.resolved_model()}",
        simulated=False,
    )
