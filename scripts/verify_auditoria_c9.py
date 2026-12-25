#!/usr/bin/env python3
"""Conferências da auditoria do Ciclo 9 que só o Mac prova (PRs #117 e #118), num Ollama real.

Cada passo cria o seu modelo e o seu projeto (reusa `verify_scope.Ctx`); nada é baixado: os pesos usados
são os já instalados (`qwen2.5:0.5b`, `qwen2.5:7b` só como manifesto, e a base MLX em MATRIX_FINETUNE_BASE).

  a117  tag ligada a uma versão e recriada com outros pesos -> 409 `model_version_changed`; ligar de novo resolve
  a118  `matrix-serve-version`: serve uma versão, recusa `--tag` alheia (só `--replace` passa) e recusa
        modelo base ausente do `ollama list`, sem baixar nada

Uso: MATRIX_EMAIL=... MATRIX_PASSWORD=... MATRIX_FINETUNE_BASE=/pasta/Qwen3-0.6B-bf16 \
     uv run --project server python scripts/verify_auditoria_c9.py [--only a117,a118] [--json saida.json]
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "sdk" / "python" / "src"))

import verify_scope as vs

Ctx, StepFailed = vs.Ctx, vs.StepFailed


def _ollama(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["ollama", *args], check=False, capture_output=True, text=True, timeout=900, input=stdin)


def _create(tag: str, modelfile: str) -> None:
    with tempfile.TemporaryDirectory() as d:
        mf = Path(d) / "Modelfile"
        mf.write_text(modelfile)
        made = _ollama("create", tag, "-f", str(mf))
    if made.returncode != 0:
        raise StepFailed(f"ollama create {tag}: {made.stderr.strip()[:160]}")


def _names() -> set[str]:
    rows = _ollama("list").stdout.splitlines()[1:]
    return {r.split()[0] for r in rows if r.strip()}


def _folder(text: str) -> str:
    d = Path(tempfile.mkdtemp(prefix="c9-aud-"))
    (d / "Modelfile").write_text(text)
    return str(d)


def _chat(ctx: Ctx, ref: str):
    return ctx.http.post(
        "/api/v1/gateway/chat/completions", headers=ctx.key_headers(), timeout=300,
        json={"model": f"matrix/{ref}", "messages": [{"role": "user", "content": "Diga oi."}], "max_tokens": 8},
    )


def step_a117(ctx: Ctx) -> str:
    name = f"c9-aud-{int(time.time())}"
    tag = f"{name}:v1"
    _create(tag, "FROM qwen2.5:0.5b\nSYSTEM \"Responda curto.\"\n")
    sdk, admin = ctx.sdk(), ctx.sdk(admin=True)
    model_id = (sdk.registry.log_model(_folder("FROM qwen2.5:0.5b\n"), name, base_model="qwen2.5:0.5b"))
    model_id = model_id.get("model_id") or model_id["model"]["id"]
    sdk.registry.serve(model_id, 1, tag)
    admin.registry.set_alias(model_id, "champion", 1)
    ref = f"{name}@champion"
    before = _chat(ctx, ref)
    if before.status_code != 200:
        raise StepFailed(f"antes de recriar a tag, o gateway respondeu HTTP {before.status_code}: {before.text[:140]}")
    # the tag now points at other weights (the 7b), as `ollama create` over a used name does
    _create(tag, "FROM qwen2.5:7b\n")
    time.sleep(3)  # recreating a tag does not clear the gateway's 2 s resolution cache (docs/serving.md)
    changed = _chat(ctx, ref)
    body = changed.json() if changed.headers.get("content-type", "").startswith("application/json") else {}
    code = json.dumps(body)[:200]
    if changed.status_code != 409 or "model_version_changed" not in changed.text:
        raise StepFailed(f"esperava 409 model_version_changed depois de recriar a tag, veio HTTP {changed.status_code}: {code}")
    admin.registry.serve(model_id, 1, tag)  # the version holds @champion: binding it again takes an admin
    after = _chat(ctx, ref)
    if after.status_code != 200:
        raise StepFailed(f"ligar a versão de novo não resolveu: HTTP {after.status_code}: {after.text[:140]}")
    _ollama("rm", tag)
    return (f"{ref}: 200 com a tag original; recriada sobre qwen2.5:7b -> 409 model_version_changed; "
            f"ligada de novo -> 200 (modelo {after.json().get('model')})")


def _serve_cli(ctx: Ctx, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "MATRIX_API_KEY": ctx.api_key or "", "MATRIX_ENDPOINT": ctx.endpoint}
    return subprocess.run(
        ["uv", "run", "--no-sync", "--project", str(ROOT / "sdk" / "python"), "matrix-serve-version", *args],
        check=False, capture_output=True, text=True, timeout=1800, env=env,
    )


def step_a118(ctx: Ctx) -> str:
    base = os.environ.get("MATRIX_FINETUNE_BASE")
    if not base or not Path(base).is_dir():
        raise StepFailed("MATRIX_FINETUNE_BASE (pasta do modelo base MLX) é preciso para registrar um modelo inteiro")
    ctx.project()
    sdk = ctx.sdk()
    stamp = int(time.time())
    name = f"c9-serve-{stamp}"
    notes: list[str] = []

    logged = sdk.registry.log_model(base, name, model_type="llm", base_model=Path(base).name)
    model_id = logged.get("model_id") or logged["model"]["id"]

    # 1. serve the version: the command creates the tag and binds it
    tag = f"{name}:v1"
    first = _serve_cli(ctx, model_id, "1", "--tag", tag, "--full-model")
    if first.returncode != 0:
        raise StepFailed(f"serve-version falhou: {(first.stderr or first.stdout).strip()[-300:]}")
    served = sdk.registry.get(model_id)
    bound = [v for v in served.get("versions", []) if (v.get("serving") or {}).get("model") == tag]
    if not bound:
        raise StepFailed(f"a versão não ficou ligada a {tag}")
    notes.append(f"serviu v1 como {tag} (digest {(bound[0]['serving'].get('digest') or '')[:12]})")

    # 2. a tag that exists and is not this version's: refused, and only --replace passes
    other = f"c9-other-{stamp}:v1"
    _create(other, "FROM qwen2.5:0.5b\n")
    digest_before = _ollama("show", other, "--modelfile").stdout
    refused = _serve_cli(ctx, model_id, "1", "--tag", other, "--full-model")
    digest_after = _ollama("show", other, "--modelfile").stdout
    if refused.returncode == 0 or digest_before != digest_after:
        raise StepFailed("a tag alheia foi aceita ou alterada sem --replace")
    notes.append(f"recusou a tag alheia {other} ({(refused.stderr or refused.stdout).strip().splitlines()[-1][:90]})")
    replaced = _serve_cli(ctx, model_id, "1", "--tag", other, "--full-model", "--replace")
    if replaced.returncode != 0:
        raise StepFailed(f"--replace não passou: {(replaced.stderr or replaced.stdout).strip()[-200:]}")
    notes.append("com --replace passou")

    # 3. an adapter whose base model is not in `ollama list`: refused before anything is pulled
    adapter_dir = Path(tempfile.mkdtemp(prefix="c9-adapter-"))
    (adapter_dir / "adapters.safetensors").write_bytes(b"x" * 64)
    (adapter_dir / "adapter_config.json").write_text(json.dumps({"r": 8}))
    ghost = "modelo-que-nao-existe:1b"
    adapter = sdk.registry.log_model(str(adapter_dir), f"{name}-ad", model_type="llm", base_model=ghost,
                                     lora_config={"base_model": ghost, "r": 8})
    adapter_id = adapter.get("model_id") or adapter["model"]["id"]
    before = _names()
    no_base = _serve_cli(ctx, adapter_id, "1", "--tag", f"{name}-ad:v1", "--adapter")
    after = _names()
    if no_base.returncode == 0:
        raise StepFailed("serviu um adaptador cujo modelo base não está instalado")
    if before != after or any(n.startswith(ghost.split(":")[0]) for n in after):
        raise StepFailed("o comando mudou o `ollama list` ao recusar o modelo base ausente")
    notes.append(f"recusou a base ausente ({(no_base.stderr or no_base.stdout).strip().splitlines()[-1][:110]}); `ollama list` igual")

    for t in (tag, other):
        _ollama("rm", t)
    return "; ".join(notes)


STEPS = {"a117": step_a117, "a118": step_a118}


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--only", default="")
    p.add_argument("--json", default="")
    args = p.parse_args()
    ctx = vs.make_ctx(argparse.Namespace(
        endpoint=os.environ.get("MATRIX_ENDPOINT", "http://127.0.0.1:8000"),
        origin=os.environ.get("MATRIX_ORIGIN", "http://localhost:3000"), timeout=60.0, judge_limit=3,
    ))
    chosen = [s for s in args.only.split(",") if s] or list(STEPS)
    results, failed = [], 0
    for key in chosen:
        t0 = time.time()
        try:
            msg, ok = STEPS[key](ctx), True
        except StepFailed as exc:
            msg, ok, failed = str(exc), False, failed + 1
        print(f"[{'OK' if ok else 'FALHOU'}] {key} [{time.time() - t0:.1f}s] {msg}")
        results.append({"step": key, "ok": ok, "detail": msg})
    if args.json:
        Path(args.json).write_text(json.dumps(results, ensure_ascii=False, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
