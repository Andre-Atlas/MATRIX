#!/usr/bin/env python3
"""V1 do Ciclo 10 no Mac (AND-128): as conferências que só o Mac prova, pela API, num projeto `verify-c10-<hora>`.

Reusa o `Ctx` do `verify_scope.py` (login, projeto próprio, chave). Passos: `n1` (experimento com as 4 métricas de
RAG e tempo por caso, mais a rejulgada), `c1` (duas variantes reais e comparação cega), `p1` (playground com
`qwen2.5:7b` e `@champion`), `d1` (job sintético com texto próprio), `x1` (`trace_mode` por chave).
Uso: MATRIX_EMAIL=... MATRIX_PASSWORD=... python scripts/verify_ciclo10_mac.py [--only n1,p1] [--json out.json]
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
RAG_METRICS = ["context_recall", "context_entities_recall", "noise_sensitivity", "factual_correctness"]
RAG_ITEMS = [
    ("Qual é a capital da França?", "Paris é a capital da França.",
     ["Paris é a capital e a maior cidade da França.", "A França fica na Europa Ocidental."]),
    ("Quem escreveu Dom Casmurro?", "Machado de Assis escreveu Dom Casmurro, publicado em 1899.",
     ["Dom Casmurro é um romance de Machado de Assis publicado em 1899.", "Machado de Assis nasceu no Rio de Janeiro."]),
    ("Qual o ponto de ebulição da água ao nível do mar?", "A água ferve a 100 graus Celsius ao nível do mar.",
     ["Ao nível do mar a água ferve a 100 °C.", "No topo de montanhas a água ferve a temperaturas menores."]),
    ("Quantos planetas tem o Sistema Solar?", "O Sistema Solar tem oito planetas.",
     ["O Sistema Solar tem oito planetas, de Mercúrio a Netuno.", "Plutão é classificado como planeta anão."]),
    ("Em que ano o Brasil foi descoberto pelos portugueses?", "O Brasil foi alcançado pelos portugueses em 1500.",
     ["Pedro Álvares Cabral chegou ao Brasil em 1500.", "A capital do Brasil é Brasília."]),
    ("Qual é o maior oceano do mundo?", "O oceano Pacífico é o maior oceano do mundo.",
     ["O Pacífico é o maior e mais profundo oceano da Terra.", "O Atlântico separa a América da Europa e da África."]),
]


def _wait_experiment(ctx: vs.Ctx, exp_id: str, timeout: float = 1500.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        r = ctx.http.get(f"/api/v1/experiments/{exp_id}", headers=ctx.key_headers())
        if r.status_code != 200:
            raise vs.StepFailed(f"GET experimento HTTP {r.status_code}: {r.text[:200]}")
        body = r.json()
        if (body.get("experiment") or body).get("status") in ("done", "failed", "error"):
            return body
        time.sleep(5)
    raise vs.StepFailed(f"experimento {exp_id} não terminou em {int(timeout)} s")


def _rag_dataset(ctx: vs.Ctx) -> str:
    if "rag_ds" in ctx.state:
        return ctx.state["rag_ds"]
    made = ctx.http.post("/api/v1/datasets", headers=ctx.key_headers(), json={"name": "c10-rag"})
    ds = made.json()["id"]
    for q, a, c in RAG_ITEMS:
        r = ctx.http.post(f"/api/v1/datasets/{ds}/items", headers=ctx.key_headers(),
                          json={"input": {"question": q}, "expected_output": a, "context": c})
        if r.status_code not in (200, 201):
            raise vs.StepFailed(f"item RAG HTTP {r.status_code}: {r.text[:200]}")
    ctx.state["rag_ds"] = ds
    return ds


def _create_experiment(ctx: vs.Ctx, name: str, model: str, metrics: list[dict[str, Any]], dataset: str,
                       baseline: str | None = None) -> str:
    body = {
        "name": name, "dataset_id": dataset, "baseline_experiment_id": baseline,
        "variants": [{"label": "candidato", "prompt": {"template": "Responda em uma frase, em português: {{question}}", "type": "text"},
                      "model": {"provider": "ollama", "name": model, "params": {}}}],
        "metrics": metrics,
    }
    r = ctx.http.post("/api/v1/experiments", headers=ctx.key_headers(), json=body)
    if r.status_code not in (200, 201):
        raise vs.StepFailed(f"criar experimento HTTP {r.status_code}: {r.text[:300]}")
    return r.json().get("id") or r.json()["experiment"]["id"]


def step_n1(ctx: vs.Ctx) -> str:
    ds = _rag_dataset(ctx)
    metrics = [{"type": m} for m in RAG_METRICS]
    t0 = time.monotonic()
    exp_id = _create_experiment(ctx, "n1-rag-4-metricas", JUDGE, metrics, ds)
    done = _wait_experiment(ctx, exp_id)
    secs = time.monotonic() - t0
    exp = done.get("experiment") or done
    if exp.get("status") != "done":
        raise vs.StepFailed(f"experimento terminou como {exp.get('status')}: {exp.get('error')}")
    ctx.state["n1_exp"] = exp_id
    ctx.state["n1_detail"] = done
    if os.environ.get("MATRIX_DEBUG_DIR"):
        Path(os.environ["MATRIX_DEBUG_DIR"], "n1-detail.json").write_text(json.dumps(done, ensure_ascii=False, indent=1))
    summary = exp.get("summary") or {}
    cells = {k: {m: (c.get("mean"), c.get("n")) for m, c in v.items()} for k, v in summary.items() if k != "_meta"}
    ne = 0
    for res in (done.get("results") or []):
        for sc in (res.get("scores") or {}).values():
            if isinstance(sc, dict) and (sc.get("details") or {}).get("not_evaluated"):
                ne += 1
    n = len(RAG_ITEMS)
    return f"{n} casos, juiz {JUDGE}: {secs:.0f} s no total, {secs / n:.0f} s por caso; médias {json.dumps(cells, ensure_ascii=False)}; not_evaluated={ne}"


def step_n1_regression(ctx: vs.Ctx) -> str:
    """N1.4: o mesmo dataset com um modelo menor contra a linha de base; a regressão da noise_sensitivity só vale
    quando o valor SOBE (menor é melhor)."""
    ds = _rag_dataset(ctx)
    base = ctx.state.get("n1_exp") or step_n1_id(ctx)
    small = os.environ.get("MATRIX_C10_SMALL", "qwen2.5:0.5b")
    exp_id = _create_experiment(ctx, "n1-rag-pequeno", small, [{"type": m} for m in RAG_METRICS], ds, baseline=base)
    done = _wait_experiment(ctx, exp_id)
    exp = done.get("experiment") or done
    if exp.get("status") != "done":
        raise vs.StepFailed(f"{small}: experimento terminou como {exp.get('status')}: {str(exp.get('error'))[:200]}")
    ctx.state["n1_small"] = exp_id
    regs = done.get("regressions") or []
    inc = done.get("regressions_incomparable") or []
    names = sorted({(r.get("metric") or r.get("metric_type") or "?") for r in regs})
    means = {k: {m: round(c.get("mean"), 3) for m, c in v.items()} for k, v in (exp.get("summary") or {}).items() if k != "_meta"}
    return (f"{small} contra a base {JUDGE}: regressões {names or 'nenhuma'} ({len(regs)}), incomparáveis {len(inc)}; "
            f"juiz {exp.get('judge_model')}; médias {json.dumps(means, ensure_ascii=False)}")


def step_n1_id(ctx: vs.Ctx) -> str:
    step_n1(ctx)
    return ctx.state["n1_exp"]


def step_rejudge(ctx: vs.Ctx) -> str:
    base = ctx.state.get("n1_exp") or step_n1_id(ctx)
    r = ctx.http.post(f"/api/v1/experiments/{base}/rejudge", headers=ctx.key_headers(), json={"name": "n1-rejulgado"})
    if r.status_code not in (200, 201):
        raise vs.StepFailed(f"rejulgar HTTP {r.status_code}: {r.text[:200]}")
    new_id = r.json().get("id") or r.json()["experiment"]["id"]
    done = _wait_experiment(ctx, new_id)
    exp = done.get("experiment") or done
    if exp.get("status") != "done" or exp.get("rejudged_from_experiment_id") != base:
        raise vs.StepFailed(f"rejulgado: status {exp.get('status')}, origem {exp.get('rejudged_from_experiment_id')}")
    ctx.state["n1_rejudged"] = new_id
    return f"experimento {new_id} rejulgado a partir de {base} (rejudged_from preenchido)"


def _champion(ctx: vs.Ctx) -> str:
    if "champion_ref" in ctx.state:
        return ctx.state["champion_ref"]
    ctx.finetune_base = None
    versions = vs._ensure_versions(ctx)
    client, admin = ctx.sdk(), ctx.sdk(admin=True)
    for n, tag in versions["tags"].items():
        client.registry.serve(versions["model_id"], int(n), tag)
    admin.registry.set_alias(versions["model_id"], "champion", 2)
    ctx.state["champion_ref"] = f"matrix/{versions['name']}@champion"
    return ctx.state["champion_ref"]


def step_p1(ctx: vs.Ctx) -> str:
    ref = _champion(ctx)
    body = {"messages": [{"role": "user", "content": "Explique em duas frases o que é um embedding."}],
            "models": [{"model": JUDGE}, {"model": ref}], "max_tokens": 120, "timeout_seconds": 300}
    r = ctx.http.post("/api/v1/playground/runs", headers=ctx.session_headers(), json=body, timeout=700)
    if r.status_code not in (200, 201):
        raise vs.StepFailed(f"playground HTTP {r.status_code}: {r.text[:300]}")
    run = r.json()
    rid = run.get("id") or run["run"]["id"]
    results = run.get("results") or run.get("run", {}).get("results") or []
    rows = [f"{x.get('model')}: {x.get('status')} {x.get('latency_ms')}ms ttft={x.get('ttft_ms')}ms tok={x.get('prompt_tokens')}+{x.get('completion_tokens')} served={x.get('served')} sim={x.get('simulated')}"
            for x in results]
    if not results or any(x.get("status") != "ok" or x.get("simulated") for x in results):
        raise vs.StepFailed("playground com resultado ruim: " + " | ".join(rows))
    ds = _rag_dataset(ctx)
    case = ctx.http.post(f"/api/v1/playground/runs/{rid}/cases", headers=ctx.session_headers(),
                         json={"dataset_id": ds, "result_index": 0})
    if case.status_code not in (200, 201):
        raise vs.StepFailed(f"salvar como caso HTTP {case.status_code}: {case.text[:200]}")
    ctx.state["pg_run"] = rid
    return "; ".join(rows) + f"; salvo como caso (item {str(case.json())[:80]})"


def step_x1_trace_mode(ctx: vs.Ctx) -> str:
    made = ctx.http.post("/api/v1/gateway/keys", headers=ctx.session_headers(), json={"name": "c10-trace", "trace_mode": "full"})
    if made.status_code != 201:
        raise vs.StepFailed(f"criar chave virtual HTTP {made.status_code}: {made.text[:200]}")
    key_id, secret = made.json()["key"]["id"], made.json()["secret"]
    out: list[str] = []

    def call(tag: str) -> str:
        r = ctx.http.post("/api/v1/gateway/chat/completions", headers={"Authorization": f"Bearer {secret}"}, timeout=300,
                          json={"model": "qwen2.5:7b", "messages": [{"role": "user", "content": f"Diga só: {tag}"}], "max_tokens": 12})
        if r.status_code != 200:
            raise vs.StepFailed(f"gateway HTTP {r.status_code}: {r.text[:200]}")
        return tag

    def spans_with(tag: str) -> tuple[int, bool]:
        time.sleep(8)
        r = ctx.http.get("/api/v1/traces", headers=ctx.key_headers(), params={"name": "gateway.chat_completions", "limit": 50})
        items = r.json().get("items", [])
        found_content = False
        for t in items[:5]:
            d = ctx.http.get(f"/api/v1/traces/{t['trace_id']}", headers=ctx.key_headers()).json()
            if tag in json.dumps(d, ensure_ascii=False):
                found_content = True
        return len(items), found_content

    n_full, content_full = spans_with(call("alfa-full"))
    for mode in ("metadata", "off"):
        p = ctx.http.patch(f"/api/v1/gateway/keys/{key_id}", headers=ctx.session_headers(), json={"trace_mode": mode})
        if p.status_code != 200:
            raise vs.StepFailed(f"PATCH trace_mode={mode} HTTP {p.status_code}: {p.text[:200]}")
        n, content = spans_with(call(f"beta-{mode}"))
        out.append(f"{mode}: spans={n} conteúdo_da_chamada_visível={content}")
    return f"full: spans={n_full} conteúdo_visível={content_full}; " + "; ".join(out)


def step_d1(ctx: vs.Ctx) -> str:
    text = Path(__file__).resolve().parent.parent.joinpath("docs", "drift.md").read_text(encoding="utf-8")[:4500]
    base = {"name": "d1-texto-proprio", "source": {"type": "texts", "texts": [text]}, "num_samples": 10,
            "generator": {"provider": "ollama", "name": JUDGE}}
    dry = ctx.http.post("/api/v1/synthetic/jobs", headers=ctx.session_headers(), json={**base, "dry_run": True})
    if dry.status_code != 200:
        raise vs.StepFailed(f"dry_run HTTP {dry.status_code}: {dry.text[:300]}")
    est = dry.json()["estimate"]
    t0 = time.monotonic()
    job = ctx.http.post("/api/v1/synthetic/jobs", headers=ctx.session_headers(), json={**base, "output_name": f"d1-{int(t0)}"})
    if job.status_code != 202:
        raise vs.StepFailed(f"job HTTP {job.status_code}: {job.text[:300]}")
    jid = job.json()["id"]
    deadline = time.monotonic() + 1500
    while time.monotonic() < deadline:
        d = ctx.http.get(f"/api/v1/synthetic/jobs/{jid}", headers=ctx.session_headers()).json()
        if d.get("status") in ("done", "failed", "error", "canceled"):
            break
        time.sleep(5)
    secs = time.monotonic() - t0
    if d.get("status") != "done":
        raise vs.StepFailed(f"job terminou como {d.get('status')}: {str(d.get('error'))[:200]}")
    summ = d.get("summary") or {}
    if os.environ.get("MATRIX_DEBUG_DIR"):
        Path(os.environ["MATRIX_DEBUG_DIR"], "d1-detail.json").write_text(json.dumps(d, ensure_ascii=False, indent=1))
    return (f"estimativa calls={est.get('calls_expected')} segundos={est.get('seconds_expected')}; real {secs:.0f} s; "
            f"pares={summ.get('generated') or summ.get('kept')}; descartes={json.dumps(summ.get('discarded_by_reason'), ensure_ascii=False)}")


def step_sandbox(ctx: vs.Ctx) -> str:
    """W2.4: uma execução de sandbox de verdade (container Docker) e o trace gravado a partir da transcrição."""
    ctx.project()
    body = {"name": "c10-sandbox", "runner_backend": "docker", "sandbox_policy": {}, "sync_exec": False,
            "solver_config": {"tasks": [{"task_key": "ola", "prompt": "criar arquivo",
                                         "steps": [{"tool_name": "bash", "tool_args": {"cmd": "echo oi > a.py && ls"}}]}]},
            "scorer_config": {"name": "file_exists", "files": ["a.py"]}}
    r = ctx.http.post("/api/v1/sandboxes/runs", headers=ctx.session_headers(), json=body)
    if r.status_code not in (200, 201, 202):
        raise vs.StepFailed(f"criar run HTTP {r.status_code}: {r.text[:300]}")
    rid = r.json().get("id") or r.json()["run"]["id"]
    deadline = time.monotonic() + 600
    state: dict[str, Any] = {}
    while time.monotonic() < deadline:
        state = ctx.http.get(f"/api/v1/sandboxes/runs/{rid}", headers=ctx.session_headers()).json()
        if (state.get("run") or state).get("status") not in ("queued", "running", "pending", "starting"):
            break
        time.sleep(4)
    st = (state.get("run") or state)
    tr = ctx.http.get(f"/api/v1/sandboxes/runs/{rid}/transcripts", headers=ctx.session_headers()).json()
    items = tr if isinstance(tr, list) else tr.get("items", [])
    trace_ids = [i.get("trace_id") for i in items]
    ctx.state["sandbox_run"] = rid
    ctx.state["sandbox_trace"] = trace_ids[0] if trace_ids else None
    if st.get("status") in ("failed", "error", "canceled") or not any(trace_ids):
        raise vs.StepFailed(f"run {rid}: status={st.get('status')} erro={str(st.get('error'))[:160]} trace_ids={trace_ids}")
    return f"run {rid} {st.get('status')}; transcrição com trace_id {trace_ids[0]}"


STEPS = {"n1": step_n1, "n1b": step_n1_regression, "rejudge": step_rejudge, "p1": step_p1, "x1": step_x1_trace_mode, "d1": step_d1, "sandbox": step_sandbox}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--json", type=Path)
    args = ap.parse_args(argv)
    ns = argparse.Namespace(
        endpoint=os.environ.get("MATRIX_ENDPOINT", "http://127.0.0.1:8000"),
        origin=os.environ.get("MATRIX_ORIGIN", "http://localhost:3000"), timeout=120.0, judge_limit=3,
    )
    ctx = vs.make_ctx(ns)
    wanted = [s for s in args.only.split(",") if s] or list(STEPS)
    out = []
    for name in wanted:
        t = time.monotonic()
        try:
            detail, ok = STEPS[name](ctx), True
        except vs.StepFailed as exc:
            detail, ok = str(exc), False
        out.append({"step": name, "ok": ok, "seconds": round(time.monotonic() - t, 1), "detail": detail})
        print(f"[{'OK' if ok else 'FALHOU'}] {name} [{out[-1]['seconds']}s] {detail}")
    if args.json:
        args.json.write_text(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if all(o["ok"] for o in out) else 1


if __name__ == "__main__":
    raise SystemExit(main())
