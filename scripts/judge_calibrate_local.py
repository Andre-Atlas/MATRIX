#!/usr/bin/env python3
"""J2 (ciclo 5): roda a calibração do juiz (ADR-019) contra o Ollama local, para um ou mais modelos.

Usa o conjunto inicial da J1 (`calibration_starter.json`) e a mesma função `calibrate` do job
`judge.calibrate`, sem banco nem API. Grava um JSON por modelo. Exige `MATRIX_LOCAL_MODEL_ENDPOINTS` e
`MATRIX_LOCAL_LLM_URL` apontando para o Ollama (padrão `http://127.0.0.1:11434`).

    MATRIX_GATEWAY_LOCAL_MODELS=qwen2.5:7b \
      uv run --project server python scripts/judge_calibrate_local.py OUT_DIR qwen2.5:1.5b qwen2.5:7b

Modelos fora do padrão do operador (como o 7b) entram por `MATRIX_GATEWAY_LOCAL_MODELS`.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ENDPOINT = os.environ.get("MATRIX_LOCAL_LLM_URL", "http://127.0.0.1:11434")
os.environ.setdefault("MATRIX_LOCAL_LLM_URL", ENDPOINT)
os.environ.setdefault("MATRIX_LOCAL_MODEL_ENDPOINTS", ENDPOINT)

from matrix_server.evals import calibration as cal  # noqa: E402
from matrix_server.evals.providers import OpenAIEmbedder, get_provider  # noqa: E402
from matrix_server.evals.runner import resolve_judge_deps  # noqa: E402

STARTER = Path(cal.__file__).with_name("calibration_starter.json")


def run(model: str) -> dict:
    data = json.loads(STARTER.read_text(encoding="utf-8"))
    cases = [c for c in (cal.parse_case(item) for item in data["cases"]) if c is not None]
    deps = resolve_judge_deps("ollama", model, provider_factory=get_provider, openai_embedder=OpenAIEmbedder)
    metrics = list(cal.CALIBRATION_METRICS)
    rows = cal.calibrate(cases, metrics, deps)
    return {
        "judge_model": model,
        "starter": {"name": data["name"], "version": data["version"], "draft": data["draft"], "cases": len(cases)},
        "prompt_hash": cal.judge_prompt_hash(deps.judge, deps.embedder, metrics),
        "embedder": cal.embedder_identity(deps.embedder),
        "summary": cal.summarize(rows, metrics),
        "total_ms": sum(r.ms for r in rows),
        "rows": [r.__dict__ for r in rows],
    }


def main() -> int:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    for model in sys.argv[2:]:
        print(f"== {model}", flush=True)
        result = run(model)
        if not any(m["pairs"] for m in result["summary"].values()):
            print(f"error: o juiz {model!r} não pontuou nenhum par; o modelo precisa estar na lista do operador "
                  "(MATRIX_GATEWAY_LOCAL_MODELS) e baixado no Ollama", file=sys.stderr)
            return 1
        (out / f"{model.replace(':', '_')}.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
        )
        for metric, s in result["summary"].items():
            print(f"{metric:18} pairs={s['pairs']:>3} spearman={s['spearman']} kappa={s['weighted_kappa']} "
                  f"mae={s['mae']} not_eval={s['not_evaluated']} ms/case={s['mean_ms_per_case']}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
