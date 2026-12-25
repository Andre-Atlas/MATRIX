"""Real evaluation of a registry version (A1, ciclo 9, AND-113).

`POST /api/v1/models/{id}/versions/{v}/evaluate` used to queue a fixed `local_sim` benchmark (`gsm8k`,
`simulated=True`): a trained model was never actually called. Now the evaluation runs against the local model
that serves the version (S1, `serving`):

- a **benchmark** on the real engine (`lm_eval`, own fixtures of B1, `require_real`: a task that cannot run for
  real fails the run instead of turning into a simulation), with `target_model` = the served tag;
- an **experiment** with the local judge over a golden dataset the caller picks (optional), one variant whose
  model is the served tag on `ollama`.

Both are linked to the version (`evaluated_by` in the lineage), carry the served tag and digest, and the
experiment carries the judge's provenance as every experiment does. A version without `serving` is refused
(409): there is nothing to call, and a silent simulation would look like a result. The simulation stays only as
the labelled demo mode (`demo: true`).

The served tag is not in the operator's list of approved models (`MATRIX_LOCAL_BENCHMARK_MODELS`, the judge's
list): it is approved here because the version is bound to it in this project, and the binding was checked on the
local Ollama when it was made (S1). The engines check the binding again when they run (`served_model_for`), so a
binding cleared or moved in between is not called, and neither is a tag that was recreated with other weights
since (`check_served_weights`, Z1): its score would be recorded as this version's.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from matrix_server.benchmarks.catalog import OWN_FIXTURE_LABEL, TASK_CATALOG
from matrix_server.benchmarks.local_engine import MAX_SAMPLES
from matrix_server.mlops.serving import check_served_weights
from matrix_server.storage.models import ModelVersion

# Harness tasks on the own fixtures (B1). `humaneval` (code_mini) is real too but needs the Docker sandbox, so
# it runs only when asked for.
DEFAULT_EVAL_TASKS: tuple[str, ...] = ("gsm8k", "ifeval", "mmlu_pro", "bbh")
EVAL_SUITE = "lm_eval"
EVAL_BACKEND = "lm_eval"
MAX_EVAL_LIMIT = MAX_SAMPLES  # the engine's own cap: a higher limit was queued and then failed the run (Z1)

DEFAULT_EVAL_PROMPT: dict[str, Any] = {
    "template": "Answer the user's request. Be correct and concise.",
    "type": "text",
}
DEFAULT_EVAL_METRICS: list[dict[str, Any]] = [
    {
        "type": "g_eval",
        "name": "correctness",
        "params": {
            "criteria": (
                "Correctness: the answer does what the input asks and agrees with the expected output when "
                "one is given; no invented facts."
            )
        },
    },
]
DEMO_LABEL = "demo: deterministic simulation, the model was not called"


def real_eval_tasks() -> list[str]:
    """Catalog tasks a version evaluation may ask for: text tasks with an own fixture (B1)."""
    return sorted(t.name for t in TASK_CATALOG.values() if t.suite == EVAL_SUITE and t.real_fixture is not None)


def validate_eval_tasks(tasks: list[str]) -> list[str]:
    allowed = set(real_eval_tasks())
    out: list[str] = []
    for name in tasks:
        if name not in allowed:
            raise ValueError(
                f"task {name!r} has no real engine for a version evaluation; available: {sorted(allowed)}"
            )
        if name not in out:
            out.append(name)
    return out


def served_model_for(db: Session, project_id: str, model_version_id: str | None, model: str) -> str | None:
    """The served tag of `model_version_id` when it is `model` (Ollama names, `:latest` implied), else None.

    The engines call this when they run, so the approval of a served tag holds only while the version is
    still bound to it in this project. `ServingError("changed")` when the local Ollama says the tag now holds
    other weights than the ones bound."""
    if not model_version_id or not model:
        return None
    mv = db.scalars(
        select(ModelVersion).where(ModelVersion.id == model_version_id, ModelVersion.project_id == project_id)
    ).first()
    if mv is None or mv.serving_provider != "ollama" or not mv.serving_model:
        return None
    if _norm(mv.serving_model) != _norm(model):
        return None
    check_served_weights(mv.serving_model, mv.serving_digest, project_id=project_id)
    return mv.serving_model


def _norm(name: str) -> str:
    lowered = name.strip().lower()
    return lowered if ":" in lowered.rsplit("/", 1)[-1] else f"{lowered}:latest"


__all__ = [
    "DEFAULT_EVAL_METRICS",
    "DEFAULT_EVAL_PROMPT",
    "DEFAULT_EVAL_TASKS",
    "DEMO_LABEL",
    "EVAL_BACKEND",
    "EVAL_SUITE",
    "MAX_EVAL_LIMIT",
    "OWN_FIXTURE_LABEL",
    "real_eval_tasks",
    "served_model_for",
    "validate_eval_tasks",
]
