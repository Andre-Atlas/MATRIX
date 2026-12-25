#!/usr/bin/env python3
"""Roteiro do escopo do MATRIX (S1, ciclo 11): prova, pela API e pelo SDK, os critérios de pronto do projeto.

    make verify-scope                       # instala o que o roteiro precisa e roda
    python scripts/verify_scope.py --only c6.egress-e-provedores

Parte 1 (esta): critério 2 (nada simulado fora do demo), critério 3 (laço de modelos: fine-tune MLX, versões,
serving, avaliação real, base contra ajustado, @champion pelo gateway) e critério 6 (tudo em endereço privado,
nenhum provedor pago). A parte 2 acrescenta o critério 4 e o ciclo 11.

Como roda: sobe nada sozinho; espera o compose com o Ollama nativo (`make up`, `make worker-host` se quiser
benchmarks reais). Entra com `MATRIX_EMAIL` e `MATRIX_PASSWORD` (variáveis de ambiente, nunca argumentos),
cria um projeto próprio `verify-scope-<hora>` e só mexe nele: dados de outros projetos nunca são lidos nem
alterados. Cada passo imprime OK ou FALHOU com o motivo e o tempo. **O que não pôde rodar conta como FALHOU,
nunca como pulado.** Sai com 1 se algum passo falhou. O relatório sai em Markdown e JSON.

Variáveis: MATRIX_ENDPOINT (padrão http://127.0.0.1:8000), MATRIX_EMAIL, MATRIX_PASSWORD, MATRIX_ORIGIN (padrão
http://localhost:3000), MATRIX_FINETUNE_BASE (pasta local do modelo base em formato MLX; sem ela o fine-tune
FALHOU com o motivo, e nada é baixado), OLLAMA_HOST.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

PAID_PROVIDERS = frozenset({"openai", "anthropic", "azure", "gemini", "google", "cohere", "mistral", "bedrock"})
PRIVATE_NAMES = frozenset({"localhost", "host.docker.internal", "gateway.docker.internal", "kubernetes.docker.internal"})
SKIP_STAND_IN_MODEL_PREFERENCE = ("qwen2.5:0.5b", "qwen2.5:1.5b", "qwen2.5:3b")


class StepFailed(Exception):
    """A step did not hold; the message is the reason printed after FALHOU."""


@dataclass
class StepResult:
    name: str
    criterion: str
    ok: bool
    seconds: float
    detail: str = ""


@dataclass
class Ctx:
    http: httpx.Client
    endpoint: str
    origin: str
    email: str | None
    password: str | None
    finetune_base: str | None
    judge_limit: int = 3
    transport: httpx.BaseTransport | None = None
    token: str | None = None
    project_id: str | None = None
    project_name: str | None = None
    api_key: str | None = None
    state: dict[str, Any] = field(default_factory=dict)

    # --- project and clients -------------------------------------------------------------------------

    def _free_old_runs(self) -> None:
        listed = self.http.get("/api/v1/projects", headers=self.session_headers())
        items = listed.json().get("items", []) if listed.status_code == 200 else []
        for item in items:
            project = item.get("project", {})
            if str(project.get("name", "")).startswith("verify-scope-") and item.get("role") == "owner":
                self.http.delete(f"/api/v1/projects/{project['id']}", headers=self.session_headers())

    def project(self) -> str:
        """Log in and create this run's own project (once). Everything else works inside it."""
        if self.project_id:
            return self.project_id
        if not self.email or not self.password:
            raise StepFailed("faltam MATRIX_EMAIL e MATRIX_PASSWORD (o roteiro cria o próprio projeto)")
        login = self.http.post(
            "/api/v1/auth/login", headers={"Origin": self.origin}, json={"email": self.email, "password": self.password}
        )
        if login.status_code != 200:
            raise StepFailed(f"login recusado (HTTP {login.status_code})")
        self.token = login.json()["token"]
        name = f"verify-scope-{int(time.time())}"
        created = self.http.post("/api/v1/projects", headers=self.session_headers(), json={"name": name})
        if created.status_code == 403 and "project_limit_reached" in created.text:
            # a user owns at most 5 projects: free the ones earlier runs of this script made (named verify-scope-*)
            self._free_old_runs()
            created = self.http.post("/api/v1/projects", headers=self.session_headers(), json={"name": name})
        if created.status_code != 201:
            raise StepFailed(f"não criou o projeto (HTTP {created.status_code}: {created.text[:160]})")
        self.project_id = created.json()["project"]["id"]
        self.project_name = name
        key = self.http.post(
            f"/api/v1/projects/{self.project_id}/keys", headers=self.session_headers(), json={"name": "verify-scope", "scopes": ["ingest", "read", "write"]},
        )
        if key.status_code != 201:
            raise StepFailed(f"não criou a chave do projeto (HTTP {key.status_code})")
        self.api_key = key.json()["api_key"]
        return self.project_id

    def session_headers(self) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {self.token}", "Origin": self.origin}
        if self.project_id:
            headers["X-Matrix-Project"] = self.project_id
        return headers

    def key_headers(self) -> dict[str, str]:
        self.project()
        return {"Authorization": f"Bearer {self.api_key}"}

    def sdk(self, *, admin: bool = False) -> Any:
        """A `matrix_sdk.MatrixClient` on the project's key (or the admin session for aliases)."""
        sys.path.insert(0, str(ROOT / "sdk" / "python" / "src"))
        import matrix_sdk as mx

        self.project()
        client = mx.MatrixClient(
            self.token if admin else self.api_key, self.endpoint, transport=self.transport, timeout=120.0
        )
        if admin:
            client._http.headers["X-Matrix-Project"] = self.project_id
            client._http.headers["Origin"] = self.origin
        return client


# --- helpers -----------------------------------------------------------------------------------------


def is_private_host(host: str | None) -> bool:
    """True for loopback, private and link-local addresses and for names that cannot leave the machine or the
    compose network (`localhost`, `host.docker.internal`, a single-label service name such as `ollama`)."""
    if not host:
        return False
    host = host.strip().strip("[]").lower()
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host in PRIVATE_NAMES or host.endswith((".localhost", ".internal", ".local")) or "." not in host
    return ip.is_private or ip.is_loopback or ip.is_link_local


def simulated_hits(node: Any, where: str = "$") -> list[str]:
    from scan_simulated import simulated_paths

    return simulated_paths(node, where)


def sweep(ctx: Ctx, routes: list[str] | None = None) -> tuple[int, dict[str, list[str]]]:
    """GET every parameterless read route with the project's key; returns (routes checked, findings)."""
    from scan_simulated import read_routes

    checked, findings = 0, {}
    for path in routes if routes is not None else read_routes():
        resp = ctx.http.get(path, headers=ctx.key_headers())
        if resp.status_code != 200:
            continue
        try:
            body = resp.json()
        except json.JSONDecodeError:
            continue
        checked += 1
        hits = simulated_hits(body)
        if hits:
            findings[path] = hits
    return checked, findings


def ollama_host() -> str:
    host = os.environ.get("OLLAMA_HOST", "").strip() or "http://127.0.0.1:11434"
    return host if "://" in host else f"http://{host}"


def installed_models() -> list[str]:
    try:
        resp = httpx.get(f"{ollama_host()}/api/tags", timeout=10)
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise StepFailed(f"Ollama do host fora do ar em {ollama_host()} ({type(exc).__name__})") from None
    return [m["name"] for m in resp.json().get("models", [])]


# --- criterion 2 -------------------------------------------------------------------------------------


def step_c2_fresh(ctx: Ctx) -> str:
    ctx.project()
    checked, findings = sweep(ctx)
    if findings:
        raise StepFailed("simulated=true em " + "; ".join(f"{p}: {h[0]}" for p, h in list(findings.items())[:5]))
    if checked == 0:
        raise StepFailed("nenhuma rota de leitura respondeu 200: a varredura não provou nada")
    return f"{checked} rotas, nenhuma simulada, num projeto novo"


def step_c2_with_data(ctx: Ctx) -> str:
    ctx.project()
    checked, findings = sweep(ctx)
    if findings:
        raise StepFailed("simulated=true em " + "; ".join(f"{p}: {h[0]}" for p, h in list(findings.items())[:5]))
    if checked == 0:
        raise StepFailed("nenhuma rota de leitura respondeu 200: a varredura não provou nada")
    made = ctx.state.get("data_made", [])
    if not made:
        raise StepFailed("o projeto ainda não tem dados dos passos do critério 3: rode sem --only ou rode antes c3.*")
    return f"{checked} rotas, nenhuma simulada, com dados ({', '.join(made)})"


# --- criterion 3 -------------------------------------------------------------------------------------

_TINY_SFT = [
    ("Qual a capital da França?", "Paris."),
    ("Quanto é 2 mais 2?", "4."),
    ("Qual a cor do céu limpo?", "Azul."),
    ("Qual o maior planeta do sistema solar?", "Júpiter."),
    ("Quantos dias tem uma semana?", "Sete."),
    ("Qual a capital do Brasil?", "Brasília."),
    ("Quanto é 3 vezes 3?", "9."),
    ("Qual o oposto de quente?", "Frio."),
]


FINETUNE_ITERS = 150
BENCHMARK_LIMIT = 20
BENCHMARK_WAIT_S = 1500.0


def step_c3_finetune(ctx: Ctx) -> str:
    base = ctx.finetune_base
    if not base:
        raise StepFailed(
            "sem MATRIX_FINETUNE_BASE: o modelo base do fine-tune (formato MLX, pasta local) não está baixado; "
            "nada é baixado pelo roteiro"
        )
    if not Path(base).is_dir():
        raise StepFailed(f"MATRIX_FINETUNE_BASE não é uma pasta: {base}")
    sys.path.insert(0, str(ROOT / "sdk" / "python" / "src"))
    try:
        from matrix_sdk.integrations import mlx as mx_mlx
    except Exception as exc:  # noqa: BLE001 - the SDK says what to install
        raise StepFailed(f"MLX indisponível: {str(exc)[:200]}") from None
    ctx.project()
    work = Path(tempfile.mkdtemp(prefix="verify-scope-sft-"))
    keep = False
    try:
        data = work / "data"
        data.mkdir()
        rows = [{"messages": [{"role": "user", "content": q}, {"role": "assistant", "content": a}]} for q, a in _TINY_SFT]
        for name, part in (("train", rows), ("valid", rows[:2]), ("test", rows[:2])):
            (data / f"{name}.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in part) + "\n")
        os.environ["MATRIX_API_KEY"], os.environ["MATRIX_ENDPOINT"] = ctx.api_key or "", ctx.endpoint
        from matrix_sdk import tracking

        # sampling every second: a short run would end before the default 10 s sample and carry no Metal telemetry
        run = tracking.start_run(name="verify-scope-ft", tags=["mlx", "verify-scope"], system_interval=1.0)
        result = mx_mlx.finetune(
            run=run, model=base, data=str(data), adapter_path=str(work / "adapter"), iters=FINETUNE_ITERS, batch_size=2,
            num_layers=8, steps_per_report=10, steps_per_eval=50, val_batches=2, save_every=1000, max_seq_length=128,
            lora_parameters={"rank": 8}, register_as="verify-scope-ft",
        )
        run.finish()
        ctx.state["finetune"] = {"base": base, "adapter": str(result.adapter_path), "work": str(work)}
        keep = True
    finally:
        if not keep:
            shutil.rmtree(work, ignore_errors=True)
    run_id = getattr(result, "run_id", None) or (result.get("run_id") if isinstance(result, dict) else None)
    if not run_id:
        raise StepFailed("o fine-tune terminou sem run")
    keys = ctx.http.get(f"/api/v1/runs/{run_id}/metric-keys", headers=ctx.key_headers())
    listed = keys.json().get("keys", []) if keys.status_code == 200 else []
    names = {str(n.get("key") if isinstance(n, dict) else n) for n in listed}
    missing = [k for k in ("train/loss", "val/loss", "mlx/peak_memory_gb") if k not in names]
    if not any(n.startswith("sys/") and ("metal" in n or "gpu" in n) for n in names):
        missing.append("sys/metal.* ou sys/gpu.* (telemetria do Metal)")
    if missing:
        raise StepFailed(f"run {run_id} sem as curvas/telemetria esperadas: {', '.join(missing)} (tem: {', '.join(sorted(names))[:300]})")
    ctx.state.setdefault("data_made", []).append("run de fine-tune")
    ctx.state["finetune"]["run_id"] = run_id
    metal = sorted(n for n in names if n.startswith("sys/") and ("metal" in n or "gpu" in n))
    return f"run {run_id}: {FINETUNE_ITERS} iterações LoRA, curvas train/val loss e mlx/peak_memory_gb, telemetria {', '.join(metal[:4])}"


def _stand_in_models() -> tuple[str, str]:
    present = installed_models()
    for tag in SKIP_STAND_IN_MODEL_PREFERENCE:
        if tag in present:
            return tag, tag
    raise StepFailed(
        "nenhum modelo pequeno do Ollama para as versões de teste (esperado um de: "
        + ", ".join(SKIP_STAND_IN_MODEL_PREFERENCE) + ")"
    )


def _ensure_versions(ctx: Ctx) -> dict[str, Any]:
    """Two registry versions of one model, served by Ollama tags built here from an installed model with another
    SYSTEM each. Stand-ins for the base and the fine-tune while the MLX base model is not downloaded: they
    exercise the same registry, serving, evaluation and gateway path with real calls."""
    if "versions" in ctx.state:
        return ctx.state["versions"]
    if shutil.which("ollama") is None:
        raise StepFailed("o comando `ollama` não está no PATH deste computador")
    real = ctx.state.get("finetune")
    base_tag = _stand_in_models()[0] if not real else str(real["base"])
    client = ctx.sdk()
    name = os.environ.get("MATRIX_SCOPE_MODEL_NAME") or f"verify-scope-{int(time.time())}"
    versions: dict[str, Any] = {"name": name, "tags": {}, "real": bool(real)}
    work = Path(tempfile.mkdtemp(prefix="verify-scope-models-"))
    try:
        for n, system in ((1, "Responda em português, em uma frase curta."), (2, "Responda em inglês, em uma frase.")):
            folder = work / f"v{n}"
            folder.mkdir()
            if real and n == 1:  # the base model, as it was before the fine-tune
                (folder / "Modelfile").write_text(f"FROM {real['base']}\n")
            elif real:  # the fine-tune: the adapter fused into the base, in the format Ollama imports
                sys.path.insert(0, str(ROOT / "sdk" / "python" / "src"))
                from matrix_sdk.integrations import mlx as mx_mlx

                export = mx_mlx.export_for_ollama(
                    real["adapter"], tag=f"{name}:v2", out_dir=str(Path(real["work"]) / "ollama"), base_model=real["base"]
                )
                (folder / "Modelfile").write_text(export.modelfile.read_text())
            else:
                (folder / "Modelfile").write_text(f'FROM {base_tag}\nSYSTEM "{system}"\n')
            tag = f"{name}:v{n}"
            made = subprocess.run(
                ["ollama", "create", tag, "-f", str(folder / "Modelfile")], check=False, capture_output=True, text=True, timeout=900
            )
            if made.returncode != 0:
                raise StepFailed(f"ollama create {tag} falhou: {made.stderr.strip()[:160]}")
            versions["tags"][n] = tag
            logged = client.registry.log_model(
                str(folder), name, base_model=base_tag, run_id=(real or {}).get("run_id") if n == 2 else None
            )
            versions["model_id"] = logged.get("model_id") or logged["model"]["id"]
            versions.setdefault("created", []).append(tag)
    finally:
        shutil.rmtree(work, ignore_errors=True)
        if real:  # Ollama keeps its own copy of the imported weights
            shutil.rmtree(real["work"], ignore_errors=True)
    ctx.state["versions"] = versions
    ctx.state.setdefault("data_made", []).append("duas versões de modelo")
    return versions


def step_c3_register_and_serve(ctx: Ctx) -> str:
    versions = _ensure_versions(ctx)
    client = ctx.sdk()
    for n, tag in versions["tags"].items():
        bound = client.registry.serve(versions["model_id"], int(n), tag)
        if not (bound.get("serving") or bound):
            raise StepFailed(f"versão {n} não ficou ligada a {tag}")
    return f"modelo {versions['name']}: v1 e v2 registradas e ligadas a {', '.join(versions['tags'].values())}"


def _golden(ctx: Ctx) -> str:
    if "dataset" in ctx.state:
        return ctx.state["dataset"]
    made = ctx.http.post("/api/v1/datasets", headers=ctx.key_headers(), json={"name": "verify-scope-golden"})
    if made.status_code not in (200, 201):
        raise StepFailed(f"não criou o dataset de referência (HTTP {made.status_code})")
    ds = made.json()["id"]
    for q, a in [("Qual a capital da França?", "Paris"), ("Quanto é 2+2?", "4"), ("Qual a cor do céu limpo?", "azul")]:
        item = ctx.http.post(
            f"/api/v1/datasets/{ds}/items", headers=ctx.key_headers(), json={"input": {"question": q}, "expected_output": a}
        )
        if item.status_code not in (200, 201):
            raise StepFailed(f"não criou item do dataset (HTTP {item.status_code})")
    ctx.state["dataset"] = ds
    return ds


def _wait_evaluation(client: Any, handle: dict[str, Any], timeout: float = 900.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    state: dict[str, Any] = {}
    while time.monotonic() < deadline:
        state = client.registry.evaluation(handle)
        if state.get("done"):
            return state
        time.sleep(5)
    raise StepFailed(f"a avaliação não terminou em {int(timeout)} s")


def _judged(experiment: dict[str, Any], version: int) -> float:
    """The mean correctness of an evaluation, after checking it finished, was judged by the real LLM judge and
    simulated nothing."""
    exp = experiment.get("experiment") or {}
    if exp.get("status") != "done":
        raise StepFailed(f"avaliação da versão {version} não terminou: {exp.get('status')} {exp.get('error') or ''}")
    summary = exp.get("summary") or {}
    meta = summary.get("_meta") or {}
    if meta.get("simulated") or exp.get("simulated"):
        raise StepFailed(f"avaliação da versão {version} saiu simulada")
    if meta.get("judge_kind") != "llm":
        raise StepFailed(f"avaliação da versão {version} não usou o juiz LLM real (judge_kind={meta.get('judge_kind')})")
    if meta.get("cells_failed"):
        raise StepFailed(f"avaliação da versão {version}: {meta['cells_failed']} células falharam")
    means = [
        float(cell["mean"])
        for label, cells in summary.items()
        if label != "_meta"
        for cell in cells.values()
        if isinstance(cell.get("mean"), (int, float))
    ]
    if not means:
        raise StepFailed(f"avaliação da versão {version} sem nota de correção")
    return sum(means) / len(means)


def step_c3_evaluate(ctx: Ctx) -> str:
    versions = _ensure_versions(ctx)
    client = ctx.sdk()
    for n, tag in versions["tags"].items():  # idempotent: bind again if this step runs alone
        client.registry.serve(versions["model_id"], int(n), tag)
    dataset = _golden(ctx)
    scores: dict[int, float] = {}
    for n in (1, 2):
        handle = client.registry.evaluate(
            versions["model_id"], n, dataset_id=dataset, tasks=[], limit=ctx.judge_limit, name=f"verify-scope v{n}"
        )
        scores[n] = _judged(_wait_evaluation(client, handle).get("experiment") or {}, n)
    ctx.state["scores"] = scores
    ctx.state.setdefault("data_made", []).append("avaliações reais")
    return (
        f"juiz LLM real, nada simulado; correção v1={scores[1]:.2f} (modelo base) "
        f"contra v2={scores[2]:.2f} (versão 2, a ajustada quando há fine-tune)"
    )


def step_c3_benchmark(ctx: Ctx) -> str:
    """Real benchmark of the base and of the fine-tune, on the own fixtures, by the `lm_eval` engine. That engine
    is installed only on the host (docs/local.md): the job waits in the queue for `matrix-worker` run on the host,
    and with none the step times out saying so; nothing is simulated in its place."""
    versions = _ensure_versions(ctx)
    client = ctx.sdk()
    for n, tag in versions["tags"].items():
        client.registry.serve(versions["model_id"], int(n), tag)
    scores: dict[int, dict[str, float]] = {}
    for n in (1, 2):
        handle = client.registry.evaluate(versions["model_id"], n, tasks=None, limit=BENCHMARK_LIMIT, name=f"verify-scope bench v{n}")
        if not handle.get("benchmark_run_id"):
            raise StepFailed(f"a versão {n} não gerou benchmark: {handle}")
        try:
            state = _wait_evaluation(client, handle, timeout=BENCHMARK_WAIT_S)
        except StepFailed:
            raise StepFailed(
                f"o benchmark da v{n} não terminou em {BENCHMARK_WAIT_S} s: o motor `lm_eval` só existe no worker do host "
                "(`make worker-host` com `uv sync --extra engines`); o compose deixa o job na fila"
            ) from None
        bench = state.get("benchmark") or {}
        if bench.get("status") != "completed":
            raise StepFailed(f"benchmark da v{n}: {bench.get('status')} {str(bench.get('error') or bench.get('waiting_reason') or '')[:160]}")
        results = bench.get("task_results") or []
        if not results:
            raise StepFailed(f"benchmark da v{n} terminou sem resultado por tarefa")
        simulated = [r["task_name"] for r in results if r.get("simulated")]
        if simulated:
            raise StepFailed(f"benchmark da v{n} saiu simulado em: {', '.join(simulated)}")
        scores[n] = {r["task_name"]: r.get("primary_score") for r in results}
    ctx.state["benchmark"] = scores
    ctx.state.setdefault("data_made", []).append("benchmarks reais")

    def show(d: dict[str, Any]) -> str:
        return ", ".join(f"{k} {v:.2f}" if isinstance(v, (int, float)) else f"{k} -" for k, v in d.items())

    return f"lm_eval real, fixtures próprias, nada simulado; base: {show(scores[1])}; ajustado: {show(scores[2])}"


def step_c3_champion(ctx: Ctx) -> str:
    versions = _ensure_versions(ctx)
    client = ctx.sdk()
    admin = ctx.sdk(admin=True)
    for n, tag in versions["tags"].items():
        client.registry.serve(versions["model_id"], int(n), tag)
    ref = f"{versions['name']}@champion"
    served: dict[int, str] = {}
    for n in (1, 2):
        admin.registry.set_alias(versions["model_id"], "champion", n)
        resolved = client.registry.resolve(ref)
        resp = ctx.http.post(
            "/api/v1/gateway/chat/completions", headers=ctx.key_headers(), timeout=180,
            json={"model": f"matrix/{ref}", "messages": [{"role": "user", "content": "O que é um byte?"}], "max_tokens": 40},
        )
        if resp.status_code != 200:
            raise StepFailed(f"gateway recusou matrix/{ref} com champion=v{n} (HTTP {resp.status_code}: {resp.text[:140]})")
        body = resp.json()
        x = body.get("x_matrix") or {}
        if x.get("simulated"):
            raise StepFailed(f"o gateway respondeu simulado com champion=v{n}")
        if not (body.get("choices") or [{}])[0].get("message", {}).get("content"):
            raise StepFailed(f"resposta vazia com champion=v{n}")
        served[n] = str(body.get("model") or resolved.get("model") or "")
    if served[1] == served[2] or not all(served.values()):
        raise StepFailed(f"trocar o @champion não trocou o modelo que respondeu: {served}")
    ctx.state.setdefault("data_made", []).append("chamadas pelo @champion")
    return f"champion=v1 respondeu por {served[1]}; trocado para v2, a próxima chamada foi para {served[2]}"


# --- criterion 6 -------------------------------------------------------------------------------------


def step_c6_egress(ctx: Ctx) -> str:
    pid = ctx.project()
    seen_hosts: set[str] = set()
    cursor: str | None = None
    for _ in range(20):
        params: dict[str, Any] = {"limit": 200, "action": "egress.request"}
        if cursor:
            params["cursor"] = cursor
        resp = ctx.http.get(f"/api/v1/projects/{pid}/audit-log", headers=ctx.session_headers(), params=params)
        if resp.status_code != 200:
            raise StepFailed(f"não leu a auditoria de egress (HTTP {resp.status_code})")
        page = resp.json()
        for row in page.get("items", []):
            seen_hosts.add(str(row.get("target") or ""))
        cursor = page.get("next_cursor")
        if not cursor:
            break
    public = sorted(h for h in seen_hosts if not is_private_host(h))
    if public:
        raise StepFailed("chamada de saída para endereço não privado: " + ", ".join(public[:5]))
    logs = ctx.http.get("/api/v1/gateway/logs", headers=ctx.key_headers(), params={"limit": 200})
    if logs.status_code != 200:
        raise StepFailed(f"não leu os logs do gateway (HTTP {logs.status_code})")
    rows = logs.json().get("logs", [])
    paid = sorted({str(r.get("provider")) for r in rows if str(r.get("provider", "")).lower() in PAID_PROVIDERS})
    if paid:
        raise StepFailed("provedor pago nos logs do gateway: " + ", ".join(paid))
    simulated = sum(1 for r in rows if r.get("simulated"))
    if simulated:
        raise StepFailed(f"{simulated} chamadas do gateway marcadas como simuladas")
    if not rows:
        raise StepFailed("o gateway não registrou nenhuma chamada neste projeto: a prova não cobre nada")
    return (
        f"{len(rows)} chamadas do gateway sem provedor pago; "
        f"{len(seen_hosts)} destinos de egress auditados, todos privados"
    )


# --- runner ------------------------------------------------------------------------------------------

STEPS: list[tuple[str, str, Callable[[Ctx], str]]] = [
    ("c2.varredura-projeto-novo", "2", step_c2_fresh),
    ("c3.finetune-mlx", "3", step_c3_finetune),
    ("c3.registro-e-serving", "3", step_c3_register_and_serve),
    ("c3.avaliacao-real", "3", step_c3_evaluate),
    ("c3.benchmark-real", "3", step_c3_benchmark),
    ("c3.champion-pelo-gateway", "3", step_c3_champion),
    ("c2.varredura-com-dados", "2", step_c2_with_data),
    ("c6.egress-e-provedores", "6", step_c6_egress),
]


def run_steps(ctx: Ctx, only: list[str] | None = None, out: Callable[[str], None] = print) -> list[StepResult]:
    results: list[StepResult] = []
    known = {name for name, _, _ in STEPS}
    for wanted in only or []:
        if wanted not in known:
            raise SystemExit(f"passo desconhecido: {wanted} (disponíveis: {', '.join(sorted(known))})")
    for name, criterion, fn in STEPS:
        if only and name not in only:
            continue
        out(f"\n==> {name}")
        started = time.monotonic()
        try:
            detail = fn(ctx)
            ok = True
        except StepFailed as exc:
            ok, detail = False, str(exc)
        except Exception as exc:  # noqa: BLE001 - a step that crashes is a failed step, with its reason
            ok, detail = False, f"{type(exc).__name__}: {str(exc)[:240]}"
        seconds = time.monotonic() - started
        results.append(StepResult(name, criterion, ok, round(seconds, 1), detail))
        out(f"[{'OK' if ok else 'FALHOU'}] {name} [{seconds:.1f}s] {detail}")
    return results


def markdown(results: list[StepResult], project: str | None) -> str:
    lines = [
        "# Roteiro do escopo (verify-scope, parte 1)",
        "",
        f"Projeto da rodada: `{project or 'não criado'}`.",
        "",
        "| Passo | Critério | Resultado | Tempo | Detalhe |",
        "|---|---|---|---|---|",
    ]
    for r in results:
        lines.append(f"| `{r.name}` | {r.criterion} | {'OK' if r.ok else 'FALHOU'} | {r.seconds:.1f}s | {r.detail} |")
    failed = [r for r in results if not r.ok]
    lines += ["", f"**{len(results) - len(failed)} de {len(results)} passos OK.**" + (" Falharam: " + ", ".join(r.name for r in failed) if failed else "")]
    return "\n".join(lines) + "\n"


def make_ctx(args: argparse.Namespace, transport: httpx.BaseTransport | None = None) -> Ctx:
    http = httpx.Client(base_url=args.endpoint, timeout=args.timeout, transport=transport)
    return Ctx(
        http=http, endpoint=args.endpoint, origin=args.origin, email=os.environ.get("MATRIX_EMAIL"),
        password=os.environ.get("MATRIX_PASSWORD"), finetune_base=os.environ.get("MATRIX_FINETUNE_BASE") or None,
        judge_limit=args.judge_limit, transport=transport,
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--endpoint", default=os.environ.get("MATRIX_ENDPOINT", "http://127.0.0.1:8000"))
    ap.add_argument("--origin", default=os.environ.get("MATRIX_ORIGIN", "http://localhost:3000"))
    ap.add_argument("--only", action="append", help="roda só este passo (repita para vários)")
    ap.add_argument("--judge-limit", type=int, default=3, help="itens por avaliação (padrão 3)")
    ap.add_argument("--timeout", type=float, default=60.0)
    ap.add_argument("--report", default=None, help="prefixo dos arquivos de relatório (.md e .json)")
    args = ap.parse_args(argv)
    ctx = make_ctx(args)
    try:
        results = run_steps(ctx, args.only)
    finally:
        ctx.http.close()
    report = markdown(results, ctx.project_name)
    print("\n" + report)
    if args.report:
        Path(f"{args.report}.md").write_text(report, encoding="utf-8")
        Path(f"{args.report}.json").write_text(
            json.dumps({"project": ctx.project_name, "steps": [asdict(r) for r in results]}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
    return 0 if results and all(r.ok for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
