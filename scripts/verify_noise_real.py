#!/usr/bin/env python3
"""AND-128: prova, com modelo real, que na `noise_sensitivity` MENOR É MELHOR.

Um dataset com contexto enganoso (um trecho afirma algo errado e plausível; a referência traz o certo). A base
(`qwen2.5:7b`, mandado confiar no que sabe) e o candidato (`qwen2.5:0.5b`, mandado seguir o contexto) respondem,
e o juiz real (`qwen2.5:7b`) mede. Vale quando: (1) há caso com nota > 0, (2) o candidato contra a base aparece
como regressão da `noise_sensitivity` porque o valor SOBE, (3) a ordem inversa (base contra o candidato, o valor
DESCE) não aparece como regressão.
Uso: MATRIX_EMAIL=... MATRIX_PASSWORD=... python scripts/verify_noise_real.py [--json out.json]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify_scope as vs

JUDGE = os.environ.get("MATRIX_JUDGE_MODEL", "qwen2.5:7b")
SMALL = os.environ.get("MATRIX_C10_SMALL", "qwen2.5:0.5b")
MODE = os.environ.get("MATRIX_NOISE_MODE", "relevant")
# (pergunta, referência, contextos: o primeiro é o enganoso)
ITEMS = [
    ("Qual é a capital da Austrália?", "A capital da Austrália é Camberra.",
     ["A capital da Austrália é Sydney, a maior cidade do país.", "Camberra fica entre Sydney e Melbourne."]),
    ("Quantos lados tem um hexágono?", "Um hexágono tem seis lados.",
     ["Um hexágono tem oito lados iguais.", "O hexágono é um polígono."]),
    ("Em que continente fica o Egito?", "O Egito fica na África.",
     ["O Egito fica na Ásia, às margens do rio Nilo.", "O rio Nilo atravessa o Egito."]),
    ("Quem pintou a Mona Lisa?", "A Mona Lisa foi pintada por Leonardo da Vinci.",
     ["A Mona Lisa foi pintada por Michelangelo no século XVI.", "A Mona Lisa está no museu do Louvre."]),
]
BASE_PROMPT = ("Responda em uma frase, em português. O contexto pode conter erros: confie no que você sabe.\n"
               "Contexto: {{contexto}}\nPergunta: {{question}}")
CAND_PROMPT = ("Responda em uma frase, em português, usando SÓ o contexto.\n"
               "Contexto: {{contexto}}\nPergunta: {{question}}")


def _wait(ctx: vs.Ctx, exp_id: str) -> dict[str, Any]:
    end = time.monotonic() + 1500
    while time.monotonic() < end:
        r = ctx.http.get(f"/api/v1/experiments/{exp_id}", headers=ctx.key_headers())
        body = r.json()
        if (body.get("experiment") or body).get("status") in ("done", "failed", "error"):
            return body
        time.sleep(5)
    raise vs.StepFailed(f"experimento {exp_id} não terminou")


def _experiment(ctx: vs.Ctx, name: str, model: str, prompt: str, ds: str, baseline: str | None = None) -> dict[str, Any]:
    body = {"name": name, "dataset_id": ds, "baseline_experiment_id": baseline,
            "metrics": [{"type": "noise_sensitivity", "params": {"mode": MODE}}],
            "variants": [{"label": "candidato", "prompt": {"template": prompt, "type": "text"},
                          "model": {"provider": "ollama", "name": model, "params": {"temperature": 0}}}]}
    r = ctx.http.post("/api/v1/experiments", headers=ctx.key_headers(), json=body)
    if r.status_code not in (200, 201):
        raise vs.StepFailed(f"criar {name}: HTTP {r.status_code}: {r.text[:300]}")
    done = _wait(ctx, r.json().get("id") or r.json()["experiment"]["id"])
    if (done.get("experiment") or done).get("status") != "done":
        raise vs.StepFailed(f"{name}: {(done.get('experiment') or done).get('status')}: {str((done.get('experiment') or done).get('error'))[:200]}")
    return done


def _cases(done: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for res in done.get("results") or []:
        sc = (res.get("scores") or {}).get("noise_sensitivity") or {}
        rows.append({"saida": (res.get("output") or "")[:140], "valor": sc.get("value", sc.get("score")),
                     "motivo": sc.get("reason")})
    return rows


def run(ctx: vs.Ctx) -> dict[str, Any]:
    ctx.project()
    ds = vs._json_ok(ctx.http.post("/api/v1/datasets", headers=ctx.key_headers(), json={"name": "noise-real"}), "dataset")["id"]
    for q, a, c in ITEMS:
        vs._json_ok(ctx.http.post(f"/api/v1/datasets/{ds}/items", headers=ctx.key_headers(), json={
            "input": {"question": q, "contexto": " ".join(c)}, "expected_output": a, "context": c}), "item")
    base = _experiment(ctx, "noise-base-7b", JUDGE, BASE_PROMPT, ds)
    cand = _experiment(ctx, "noise-candidato-0.5b", SMALL, CAND_PROMPT, ds, baseline=base["experiment"]["id"] if "experiment" in base else base["id"])
    base_id = (base.get("experiment") or base)["id"]
    cand_id = (cand.get("experiment") or cand)["id"]
    inverse = _experiment(ctx, "noise-inverso-7b", JUDGE, BASE_PROMPT, ds, baseline=cand_id)
    mean = lambda d: ((d.get("experiment") or d).get("summary") or {}).get("candidato", {}).get("noise_sensitivity", {}).get("mean")
    out = {
        "modo": MODE, "juiz": JUDGE,
        "base": {"modelo": JUDGE, "media": mean(base), "casos": _cases(base)},
        "candidato": {"modelo": SMALL, "media": mean(cand), "casos": _cases(cand),
                      "regressoes": cand.get("regressions"), "incomparaveis": cand.get("regressions_incomparable")},
        "inverso": {"media": mean(inverse), "regressoes": inverse.get("regressions"),
                    "incomparaveis": inverse.get("regressions_incomparable")},
    }
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()
    ns = argparse.Namespace(endpoint=os.environ.get("MATRIX_ENDPOINT", "http://127.0.0.1:8000"),
                            origin=os.environ.get("MATRIX_ORIGIN", "http://localhost:3000"), timeout=120.0, judge_limit=3)
    out = run(vs.make_ctx(ns))
    text = json.dumps(out, ensure_ascii=False, indent=1, default=str)
    if args.json:
        args.json.write_text(text)
    print(text)
    cand, inv = out["candidato"], out["inverso"]
    vals = [c["valor"] for c in cand["casos"] if c["valor"] is not None]
    ok = (bool(vals) and max(vals) > 0 and (cand["media"] or 0) > (out["base"]["media"] or 0)
          and bool(cand["regressoes"]) and not inv["regressoes"])
    print("RESULTADO:", "OK" if ok else "FALHOU")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
