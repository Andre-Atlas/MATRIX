"""Embedding drift of the text columns of a monitor (D2 of the ciclo 11): the JSD, PSI and centroid distance of
`vectors.drift`, over a sample of each side embedded with the local model.

The verdict follows the JSD between the clusters of the two sides, as `/vectors/drift` does, with two guards for something
that runs unattended: the change must also be significant (χ² of the same counts), and too few texts give no verdict.
Without the local model there is no measure: never the hash embedding, which knows nothing about meaning."""

from __future__ import annotations

import random
from collections.abc import Callable
from typing import Any

import numpy as np

from matrix_server.drift import stats
from matrix_server.drift.engine import DRIFT, INSUFFICIENT, NO_DRIFT, Side, tally
from matrix_server.drift.sources import SEED
from matrix_server.drift.table import Table
from matrix_server.vectors.drift import (
    HEALTHY_THRESHOLD,
    classify_drift,
    compute_centroid_drift,
    compute_jsd,
    compute_psi,
)
from matrix_server.vectors.projection import EngineUnavailable, cluster_embeddings, is_blank_text

MAX_TEXT_COLUMNS = 4
SAMPLE = 200  # texts per side and column
MIN_TEXTS = 30
CLUSTERS = 5
UNAVAILABLE = "unavailable"

Embed = Callable[[list[str]], list[list[float]]]


def _sample(texts: list[str]) -> list[str]:
    texts = [t for t in texts if not is_blank_text(t)]
    return texts if len(texts) <= SAMPLE else random.Random(SEED).sample(texts, SAMPLE)


def _unit(vectors: list[list[float]]) -> list[list[float]]:
    array = np.asarray(vectors, dtype=float)
    norms = np.linalg.norm(array, axis=1, keepdims=True)
    return (array / np.where(norms > 0, norms, 1.0)).tolist()


def compare_texts(reference: list[str], current: list[str], embed: Embed, alpha: float) -> dict[str, Any]:
    ref, cur = _sample(reference), _sample(current)
    out: dict[str, Any] = {
        "verdict": INSUFFICIENT, "reason": None, "jsd": None, "psi": None, "centroid_drift": None, "level": None,
        "p_value": None, "threshold": HEALTHY_THRESHOLD, "reference": {"count": len(ref)}, "current": {"count": len(cur)},
    }
    if min(len(ref), len(cur)) < MIN_TEXTS:
        return out | {"reason": f"fewer than {MIN_TEXTS} texts on one side"}
    vectors = _unit(embed([*ref, *cur]))
    labels, _ = cluster_embeddings(vectors, k=CLUSTERS)
    counts = [np.bincount(part, minlength=CLUSTERS) for part in (labels[: len(ref)], labels[len(ref):])]
    ref_counts, cur_counts = ([float(c) for c in side] for side in counts)
    jsd = compute_jsd(ref_counts, cur_counts)
    used = counts[0] + counts[1] > 0
    _, p_value = stats.chi2_test(*stats.pool_rare(counts[0][used], counts[1][used]))
    drifted = jsd >= HEALTHY_THRESHOLD and p_value < alpha
    return out | {
        "verdict": DRIFT if drifted else NO_DRIFT,
        "jsd": jsd,
        "psi": compute_psi(actual=cur_counts, expected=ref_counts),
        "centroid_drift": compute_centroid_drift(vectors[: len(ref)], vectors[len(ref):]),
        "level": classify_drift(jsd),
        "p_value": p_value,
    }


def add(
    summary: dict[str, Any],
    result: dict[str, Any],
    reference: Table,
    current: Table,
    *,
    alpha: float,
    embed: Embed | None,
    model: str,
    check: Callable[[], None] = lambda: None,
) -> None:
    """Measure the text columns of a finished comparison and count what it finds in their verdicts. `embed` is None when no
    local model is configured. A model that does not answer leaves the rest of the report as it is, with a warning."""
    columns = [c for c in result["columns"] if c["kind"] == "text"]
    state: dict[str, Any] = {"status": "ok", "model": model, "drifted_columns": []}
    summary["embedding"] = state
    if not columns:
        state["status"] = "no_text"
        return
    if embed is None:
        state |= {"status": "not_configured", "model": None}
        return
    if len(columns) > MAX_TEXT_COLUMNS:
        result["warnings"].append(f"only the first {MAX_TEXT_COLUMNS} of {len(columns)} text columns were embedded")
        columns = columns[:MAX_TEXT_COLUMNS]
    for column in columns:
        check()
        name = column["name"]
        sides = Side.of(reference, name).texts(), Side.of(current, name).texts()
        try:
            found = compare_texts(*sides, embed, alpha / len(columns))
        except EngineUnavailable as exc:
            state["status"] = UNAVAILABLE
            result["warnings"].append(f"embedding drift was not measured: {exc}")
            break  # the next column would wait for the same model
        result["text"][name]["embedding"] = found
        if found["verdict"] == DRIFT:
            state["drifted_columns"].append(name)
            reason = f"{column['reason']}, embedding" if column["verdict"] == DRIFT else "changed: embedding"
            column |= {"verdict": DRIFT, "drifted": True, "reason": reason}
    summary |= tally(result["columns"])
