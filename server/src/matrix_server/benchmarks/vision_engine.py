"""Real vision engine: a minimal adapter that drives `moondream` on the local Ollama (ADR-016, L3).

Decision (written down because the plan named VLMEvalKit): VLMEvalKit is not used.

- it is not on PyPI (`pip install vlmeval` finds nothing; it is installed from a git checkout), and
  its model wrappers import `torch`, `transformers` and a vendored OpenCV stack: gigabytes on a CPU
  box, with no GPU to run them on;
- its datasets (POPE, MMMU, DocVQA...) are fetched from the Hugging Face Hub or `opencompass`
  URLs with `requests`/`urllib`, outside the egress policy (ADR-012): a benchmark run could not be
  kept off the public network, which is a rule of this cycle;
- its API-model wrappers talk to a hosted endpoint with their own HTTP stack, so they would bypass
  `local_model_client` too.

So the adapter keeps the same contract as the text engine (`BenchmarkTaskResult` rows, `simulated`
false only when the model answered on real data) and calls Ollama through the local egress client:
`POST /v1/chat/completions` with the image as a `data:` URI. The benchmark is `pope`: POPE-style
object probing on a small fixture of synthetic images (`fixtures/pope_mini`, drawn by
`fixtures/make_pope_mini.py`).

Scoring is caption-grounded. `moondream` on Ollama ignores the question and describes the image, so
each image is captioned once and every probe ("Is there a circle in the image?") is answered `yes`
when the caption names the object (or a synonym), `no` otherwise. The numbers prove the real model
ran on real images; they are not comparable with published POPE scores.
"""

from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from typing import Any

from matrix_server.benchmarks.catalog import REAL_ENGINE_FIXTURES, TASK_CATALOG, BenchmarkTaskDef
from matrix_server.benchmarks.errors import RealEngineError
from matrix_server.benchmarks.local_engine import (
    LocalModelSession,
    RealRunConfig,
    RunControl,
    ensure_answered,
    percentile,
)
from matrix_server.storage.models import BenchmarkRun, BenchmarkTaskResult

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
# catalog task -> fixture directory (manifest.jsonl + images)
VISION_FIXTURES: dict[str, str] = {
    name: fixture
    for name, fixture in REAL_ENGINE_FIXTURES.items()
    if TASK_CATALOG[name].suite == "vlmevalkit"
}
MAX_IMAGE_BYTES = 200_000
MAX_EXAMPLES = 3
CAPTION_PROMPT = "Describe the image in one short sentence."
SYNONYMS: dict[str, frozenset[str]] = {
    "circle": frozenset({"circle", "circles", "circular", "round", "disc", "disk", "ball", "sphere", "dot"}),
    "square": frozenset({"square", "squares", "box", "cube", "rectangle", "rectangular"}),
    "triangle": frozenset({"triangle", "triangles", "triangular", "pyramid"}),
}
_QUESTION_RE = re.compile(r"^Is there an? (\w+) in the image\?$")


def unsupported_reason(task: BenchmarkTaskDef, run: BenchmarkRun) -> str | None:
    del run
    if task.name not in VISION_FIXTURES:
        return (
            f"task '{task.name}' has no local fixture for the real engine "
            f"(supported: {', '.join(sorted(VISION_FIXTURES))})"
        )
    return None


def caption_mentions(caption: str, obj: str) -> bool:
    """True if the caption names `obj` (or a synonym). Whole words only."""
    words = set(re.findall(r"[a-z]+", caption.lower()))
    return bool(words & SYNONYMS.get(obj, frozenset({obj})))


def load_manifest(fixture: str) -> list[dict[str, Any]]:
    directory = FIXTURES_DIR / fixture
    rows = [
        json.loads(line)
        for line in (directory / "manifest.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    for row in rows:
        if set(row) != {"image", "question", "answer"} or row["answer"] not in ("yes", "no"):
            raise RealEngineError("the benchmark fixture is malformed")
        if "/" in row["image"] or "\\" in row["image"] or ".." in row["image"]:
            raise RealEngineError("the benchmark fixture is malformed")
    return rows


def _image_data_uri(fixture: str, name: str) -> str:
    path = FIXTURES_DIR / fixture / name
    data = path.read_bytes()
    if len(data) > MAX_IMAGE_BYTES:
        raise RealEngineError("a benchmark fixture image is too large")
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


def score(tp: int, fp: int, tn: int, fn: int) -> dict[str, float]:
    total = tp + fp + tn + fn
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "f1": f1,
        "acc": (tp + tn) / total if total else 0.0,
        "precision": precision,
        "recall": recall,
        "yes_ratio": (tp + fp) / total if total else 0.0,
    }


def run_vision_task(
    task: BenchmarkTaskDef,
    *,
    run: BenchmarkRun,
    cfg: RealRunConfig,
    session: LocalModelSession,
    control: RunControl,
) -> tuple[BenchmarkTaskResult, dict[str, Any]]:
    """Caption the first `limit` fixture images with the local vision model and score the probes."""
    fixture = VISION_FIXTURES[task.name]
    rows = load_manifest(fixture)
    images: list[str] = []
    for row in rows:
        if row["image"] not in images:
            images.append(row["image"])
    images = images[: cfg.limit]
    control.update(task_samples_total=len(images), task_samples_done=0, force=True)

    tp = fp = tn = fn = 0
    probes = 0
    calls_before, empty_before = session.answers, session.empty_answers
    examples: list[dict[str, Any]] = []
    for done, image in enumerate(images, start=1):
        content = [
            {"type": "text", "text": CAPTION_PROMPT},
            {"type": "image_url", "image_url": {"url": _image_data_uri(fixture, image)}},
        ]
        caption = session.chat(content, max_tokens=cfg.max_tokens)
        for row in (r for r in rows if r["image"] == image):
            match = _QUESTION_RE.match(row["question"])
            if match is None:
                raise RealEngineError("the benchmark fixture is malformed")
            predicted = "yes" if caption_mentions(caption, match.group(1)) else "no"
            probes += 1
            if row["answer"] == "yes":
                tp, fn = (tp + 1, fn) if predicted == "yes" else (tp, fn + 1)
            else:
                fp, tn = (fp + 1, tn) if predicted == "yes" else (fp, tn + 1)
        if len(examples) < MAX_EXAMPLES:
            examples.append({"image": image, "caption": caption.strip()[:200]})
        control.update(task_samples_done=done)

    empty = ensure_answered(session, calls_before=calls_before, empty_before=empty_before)

    metrics = {k: round(v, 6) for k, v in score(tp, fp, tn, fn).items()}
    details = {
        "engine": "ollama-vision-adapter",
        "engine_note": "VLMEvalKit is not used: see matrix_server.benchmarks.vision_engine",
        "fixture": f"fixture:{fixture}",
        "fixture_note": "synthetic images, probes answered from the caption; not comparable with published POPE",
        "scoring": "caption_names_object",
        "model": session.model,
        "limit": cfg.limit,
        "images": len(images),
        "empty_answers": empty,
        "probes": probes,
        "confusion": {"tp": tp, "fp": fp, "tn": tn, "fn": fn},
        "max_tokens": cfg.max_tokens,
        "seed": cfg.seed,
        "examples": examples,
    }
    if task.primary_metric not in metrics:
        raise RealEngineError(f"the adapter does not report the metric '{task.primary_metric}'")
    result = BenchmarkTaskResult(
        project_id=run.project_id,
        benchmark_run_id=run.id,
        task_name=task.name,
        modality=task.modality,
        eval_mode="multimodal",
        num_fewshot=0,
        sample_count=probes,
        primary_metric=task.primary_metric,
        primary_score=round(metrics[task.primary_metric], 4),
        simulated=False,
        metrics=metrics,
        latency_ms_p50=percentile(session.latencies_ms, 50),
        latency_ms_p95=percentile(session.latencies_ms, 95),
    )
    return result, details
