#!/usr/bin/env python3
"""Benchmark e flame graph do MATRIX, sempre do mesmo jeito, para o antes e o depois.

    make perf LABEL=antes                 # mede (rodadas limpas) e perfila (passada à parte)
    make perf LABEL=depois
    make perf-compare A=antes B=depois    # tabela com ganho, ruído e veredito

Uma medição tem duas partes, que nunca se misturam:
1. `--rounds` rodadas sem nenhuma sonda. Cada uma começa de bancos vazios e processos novos, grava os mesmos
   dados (semente fixa) e mede: gravação, leituras da API, telas da web, worker, SDK e a carga do gateway e do OTLP.
2. uma passada de perfil, com o amostrador, a contagem de comandos no banco e o perfil do Node. Dela saem o
   flame graph e as tabelas de comandos; nenhum tempo dela entra no antes e depois.

Bancos (`--store`): `compose` usa o PostgreSQL e o ClickHouse do compose, só nos bancos `matrix_perf`, criados e
apagados por este script (recusa qualquer outro nome); `sqlite` usa um arquivo temporário e a memória, e serve só
para testar a ferramenta. O plano está em docs/atlas/2026-12-25-otimizacao/plano-de-medicao.md.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import random
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent)]

import flame
import stats

TOOL_VERSION = 1  # suba quando mudar o que é medido: medições de versões diferentes não se comparam
WEB = ROOT / "apps" / "web"
DEFAULT_OUT = ROOT / "docs" / "atlas" / "2026-12-25-otimizacao" / "medidas"
PERF_DB = "matrix_perf"
FLOWS = ("gravacao", "leituras", "telas", "navegador", "worker", "sdk", "carga")
CONCURRENCY = (1, 16, 64)
DEAD_ENDPOINT = "http://127.0.0.1:9"  # porta fechada: nenhum modelo local entra nesta conta
LABEL = re.compile(r"^[a-z0-9][a-z0-9._-]{0,60}$")


# ---- ambiente -------------------------------------------------------------------------------------


def _run(cmd: list[str], **kw: Any) -> str:
    try:
        return subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=10, **kw).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def machine_name() -> str:
    if platform.system() == "Darwin":
        return _run(["sysctl", "-n", "machdep.cpu.brand_string"]) or platform.machine()
    return f"{platform.system()} {platform.machine()}"


def collect_meta(args: argparse.Namespace) -> dict[str, Any]:
    mac = platform.system() == "Darwin" and platform.machine() == "arm64"
    memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    dirty = _run(["git", "status", "--porcelain", "--", "server", "sdk", "apps"], cwd=ROOT)
    return {
        "label": args.label,
        "tool_version": TOOL_VERSION,
        "valid_baseline": mac and args.store == "compose" and not args.quick,
        "commit": _run(["git", "rev-parse", "HEAD"], cwd=ROOT) or "unknown",
        "dirty": bool(dirty),
        "taken_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "machine": machine_name(),
        "cpus": os.cpu_count(),
        "memory_gb": round(memory),
        "python": platform.python_version(),
        "node": _run(["node", "--version"]),
        "store": args.store,
        "scale": args.scale,
        "quick": args.quick,
        "rounds": args.rounds,
        "flows": args.flows,
        "load_average_at_start": round(os.getloadavg()[0], 2),
        "power": _run(["pmset", "-g", "batt"]).partition("\n")[0] if mac else "",
    }


class Store:
    """Os bancos descartáveis de uma rodada. `reset` só apaga o que tem o nome `matrix_perf`."""

    def __init__(self, kind: str, tmp: Path) -> None:
        self.kind, self.tmp = kind, tmp
        self.pg_url = os.environ.get("MATRIX_PERF_DATABASE_URL", "")
        self.ch_url = os.environ.get("MATRIX_PERF_CLICKHOUSE_URL", "")
        if kind != "compose":
            return
        from demo_db import read_env_file

        env = {**read_env_file(ROOT / "deploy" / ".env"), **os.environ}
        if not self.pg_url:
            password = env.get("POSTGRES_PASSWORD") or sys.exit(
                "defina POSTGRES_PASSWORD (a do compose, em deploy/.env) ou MATRIX_PERF_DATABASE_URL"
            )
            port = env.get("POSTGRES_PORT") or "5432"
            self.pg_url = f"postgresql+psycopg://matrix:{quote(password, safe='')}@127.0.0.1:{port}/{PERF_DB}"
        if not self.ch_url:
            password = env.get("CLICKHOUSE_PASSWORD", "")
            auth = f"default:{quote(password, safe='')}@" if password else ""
            self.ch_url = f"http://{auth}127.0.0.1:8123"
        check_disposable(self.pg_url)

    def reset(self) -> None:
        if self.kind != "compose":
            for path in self.tmp.glob("perf.db*"):
                path.unlink()
            shutil.rmtree(self.tmp / "artifacts", ignore_errors=True)
            return
        import clickhouse_connect
        import psycopg
        from sqlalchemy.engine import make_url

        url = make_url(self.pg_url)
        with psycopg.connect(host=url.host, port=url.port or 5432, user=url.username, password=url.password,
                             dbname=os.environ.get("MATRIX_PERF_ADMIN_DB", "matrix"), autocommit=True) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{PERF_DB}" WITH (FORCE)')
            conn.execute(f'CREATE DATABASE "{PERF_DB}"')
        parts = urlsplit(self.ch_url)
        client = clickhouse_connect.get_client(
            host=parts.hostname, port=parts.port or 8123, username=parts.username or "default",
            password=unquote(parts.password or ""),
        )
        client.command(f"DROP DATABASE IF EXISTS `{PERF_DB}` SYNC")
        client.close()
        shutil.rmtree(self.tmp / "artifacts", ignore_errors=True)

    def env(self) -> dict[str, str]:
        if self.kind != "compose":
            return {"MATRIX_DATABASE_URL": f"sqlite:///{self.tmp}/perf.db", "MATRIX_SPAN_STORE": "memory"}
        return {
            "MATRIX_DATABASE_URL": self.pg_url,
            "MATRIX_SPAN_STORE": "clickhouse",
            "MATRIX_CLICKHOUSE_URL": self.ch_url,
            "MATRIX_CLICKHOUSE_DATABASE": PERF_DB,
        }


def check_disposable(url: str) -> None:
    """O script apaga o banco no começo de cada rodada: só aceita o nome dele, e só nesta máquina."""
    parts = urlsplit(url)
    if parts.path != f"/{PERF_DB}":
        sys.exit(f"o banco do benchmark precisa se chamar {PERF_DB} (ele é apagado a cada rodada)")
    if parts.hostname not in ("127.0.0.1", "localhost", "::1"):
        sys.exit("o banco do benchmark precisa estar nesta máquina")


# ---- processos ------------------------------------------------------------------------------------


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def rss_mb(pid: int) -> float:
    out = _run(["ps", "-o", "rss=", "-p", str(pid)])
    return round(int(out) / 1024, 1) if out.isdigit() else 0.0


def stop(proc: subprocess.Popen | None, sig: int = signal.SIGTERM, wait: float = 20) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.send_signal(sig)
    try:
        proc.wait(wait)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


class Session:
    """Uma rodada: a API no ar, o usuário e o projeto dela, e os ids do que foi gravado."""

    def __init__(self, store: Store, tmp: Path, probe_out: Path | None) -> None:
        import httpx

        self.tmp, self.probe_out = tmp, probe_out
        self.api_port = free_port()
        self.base = f"http://127.0.0.1:{self.api_port}"
        self.admin_token = secrets.token_urlsafe(24)
        self.env = {
            **{k: v for k, v in os.environ.items() if not k.startswith("MATRIX_")},
            **store.env(),
            "MATRIX_ADMIN_TOKEN": self.admin_token,
            "MATRIX_SECRET_KEY": secrets.token_urlsafe(32),
            "MATRIX_ARTIFACT_BACKEND": "local",
            "MATRIX_ARTIFACT_LOCAL_DIR": str(tmp / "artifacts"),
            "MATRIX_JUDGE_PROVIDER": "fake",
            "MATRIX_LOCAL_MODEL_ENDPOINTS": DEAD_ENDPOINT,
            "MATRIX_LOCAL_LLM_URL": DEAD_ENDPOINT,
            "MATRIX_WORKER_HEALTH_FILE": str(tmp / "worker.alive"),
        }
        self.log = (tmp / "processos.log").open("ab")
        ready = tmp / "ready.json"
        ready.unlink(missing_ok=True)
        cmd = [sys.executable, str(HERE / "child.py"), "api", "--port", str(self.api_port), "--ready-file", str(ready)]
        if probe_out is not None:
            cmd += ["--profile", "--probe", "--out", str(probe_out)]
        started = time.perf_counter()
        self.api = subprocess.Popen(cmd, env=self.env, stdout=self.log, stderr=self.log)
        self.http = httpx.Client(base_url=self.base, timeout=60, trust_env=False)
        while True:
            if self.api.poll() is not None:
                sys.exit(f"a API saiu com código {self.api.returncode}:\n{(tmp / 'processos.log').read_text()[-3000:]}")
            if time.perf_counter() - started > 90:
                sys.exit("a API não subiu em 90 s")
            try:
                if ready.exists() and self.http.get("/health").status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.02)
        self.boot_seconds = time.perf_counter() - started
        self.load_meta = json.loads(ready.read_text())
        self.ids: dict[str, str] = {}
        self._account()

    def _account(self) -> None:
        admin = {"Authorization": f"Bearer {self.admin_token}"}
        email, password = "perf@matrix.local", secrets.token_urlsafe(24)
        self.http.post("/api/v1/admin/users", headers=admin, json={"email": email, "name": "Perf", "password": password}).raise_for_status()
        made = self.http.post("/api/v1/admin/projects", headers=admin, json={"name": "perf", "owner_email": email})
        made.raise_for_status()
        self.project_id = made.json()["project"]["id"]
        self.key = {"Authorization": f"Bearer {made.json()['api_key']}"}
        login = self.http.post("/api/v1/auth/login", json={"email": email, "password": password})
        login.raise_for_status()
        self.token = login.json()["token"]
        self.session = {"Authorization": f"Bearer {self.token}", "X-Matrix-Project": self.project_id}

    def phase(self, name: str) -> None:
        if self.probe_out is not None:
            self.http.post(f"/__perf__/phase/{name}").raise_for_status()

    def drain(self) -> list[dict[str, Any]]:
        if self.probe_out is None:
            return []
        return self.http.get("/__perf__/requests").json()

    def post(self, path: str, body: Any) -> Any:
        response = self.http.post(f"/api/v1{path}", headers=self.key, json=body)
        if response.status_code >= 400:
            sys.exit(f"POST {path}: {response.status_code} {response.text[:400]}")
        return response.json()

    def close(self) -> None:
        self.http.close()
        stop(self.api, signal.SIGINT)
        self.log.close()


# ---- fluxos ---------------------------------------------------------------------------------------

Metrics = dict[str, dict[str, Any]]


def put(metrics: Metrics, name: str, value: float, unit: str, flow: str, better: str = "lower") -> None:
    metrics[name] = {"value": round(float(value), 4), "unit": unit, "flow": flow, "better": better}


def otlp_traces(rng: random.Random, traces: int, spans: int, now: datetime) -> tuple[bytes, str, str]:
    """Um lote OTLP com conversas de agente dos últimos 6 dias. Devolve o corpo, um trace e uma sessão dele."""
    from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

    request = ExportTraceServiceRequest()
    scope = request.resource_spans.add()
    attribute = scope.resource.attributes.add()
    attribute.key, attribute.value.string_value = "service.name", "perf"
    out = scope.scope_spans.add()
    trace_hex = session = ""
    for _ in range(traces):
        trace_id = rng.randbytes(16)
        trace_hex, session = trace_id.hex(), f"sessao-{rng.randrange(400)}"
        start = int((now - timedelta(seconds=rng.randrange(6 * 86400))).timestamp() * 1e9)
        root = rng.randbytes(8)
        for i in range(spans):
            span = out.spans.add()
            span.trace_id, span.span_id = trace_id, root if i == 0 else rng.randbytes(8)
            if i:
                span.parent_span_id = root
            kind = "AGENT" if i == 0 else ("LLM", "RETRIEVER", "TOOL")[i % 3]
            span.name = "agente" if i == 0 else f"{kind.lower()} {i}"
            span.start_time_unix_nano = start + i * 5_000_000
            span.end_time_unix_nano = start + (spans * 5 if i == 0 else i * 5 + 4) * 1_000_000 + rng.randrange(10**6)
            values: dict[str, Any] = {
                "openinference.span.kind": kind,
                "session.id": session,
                "input.value": f"pergunta {rng.random()} " + "lorem ipsum dolor " * 30,
                "output.value": f"resposta {rng.random()} " + "sit amet consectetur " * 25,
            }
            if kind == "LLM":
                values |= {"llm.model_name": rng.choice(("qwen2.5:7b", "qwen2.5:0.5b", "gpt-4o-mini")),
                           "llm.token_count.prompt": rng.randrange(50, 900), "llm.token_count.completion": rng.randrange(10, 400)}
            for key, value in values.items():
                item = span.attributes.add()
                item.key = key
                if isinstance(value, int):
                    item.value.int_value = value
                else:
                    item.value.string_value = value
            if i and rng.random() < 0.01:
                span.status.code = 2
    return request.SerializeToString(), trace_hex, session


def seed(s: Session, metrics: Metrics, scale: float) -> None:
    """Os mesmos dados em toda rodada. `scale=1`: 4 000 traces de 8 spans, 40 runs de 1 000 pontos, 2 datasets."""
    rng = random.Random(20261225)
    now = datetime.now(UTC)
    s.ids["ontem"] = (now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    s.phase("gravacao")
    traces, batch = max(int(4000 * scale), 100), 100
    elapsed = 0.0
    for _ in range(traces // batch):
        body, s.ids["trace"], s.ids["session"] = otlp_traces(rng, batch, 8, now)
        started = time.perf_counter()
        reply = s.http.post("/v1/traces", headers={**s.key, "content-type": "application/x-protobuf"}, content=body)
        elapsed += time.perf_counter() - started
        reply.raise_for_status()
    put(metrics, "gravacao.otlp.spans_por_s", traces * 8 / elapsed, "spans/s", "gravação", "higher")

    runs = max(int(40 * scale), 4)
    elapsed = points = 0.0
    for r in range(runs):
        run = s.post("/runs", {"name": f"treino-{r}", "group": f"grupo-{r % 4}", "tags": ["perf"], "params": {"lr": 1e-4 * (r + 1), "camadas": 8}})
        s.ids["run"] = run["id"]
        for key in ("loss", "val_loss", "acc", "lr"):
            batch_points = [{"key": key, "step": i, "value": rng.random() / (1 + i / 50)} for i in range(250)]
            started = time.perf_counter()
            s.post(f"/runs/{run['id']}/metrics", {"points": batch_points})
            elapsed += time.perf_counter() - started
            points += len(batch_points)
    put(metrics, "gravacao.metricas.pontos_por_s", points / elapsed, "pontos/s", "gravação", "higher")

    items = max(int(120 * scale), 20)
    started = time.perf_counter()
    for side in ("referencia", "atual"):
        dataset = s.post("/datasets", {"name": f"casos-{side}", "description": "perf"})
        s.ids[f"dataset_{side}"] = dataset["id"]
        for i in range(items):
            s.post(f"/datasets/{dataset['id']}/items", {"input": {"question": f"{side} {i} " + "palavra " * rng.randrange(5, 40)}, "expected_output": "palavra " * rng.randrange(2, 20)})
    put(metrics, "gravacao.dataset.ms_por_item", (time.perf_counter() - started) * 1000 / (2 * items), "ms", "gravação")
    s.post("/prompts", {"name": "suporte", "type": "text", "template": "Responda: {{question}}"})


# As leituras que as telas principais fazem. `{x}` vem de `Session.ids`.
READS: dict[str, str] = {
    "auth-me": "/auth/me",
    "visao-geral": "/stats/overview?since=7d",
    "traces": "/traces?limit=50",
    "traces-24h": "/traces?limit=50&since={ontem}",
    "trace": "/traces/{trace}",
    "sessoes": "/sessions?limit=50",
    "sessao": "/sessions/{session}",
    "runs": "/runs?limit=50",
    "run": "/runs/{run}",
    "run-metricas": "/runs/{run}/metrics?keys=loss,val_loss,acc,lr",
    "datasets": "/datasets",
    "dataset": "/datasets/{dataset_atual}",
    "experimentos": "/experiments",
    "prompts": "/prompts",
    "gateway-stats": "/gateway/stats",
    "gateway-logs": "/gateway/logs",
    "gateway-provedores": "/gateway/providers",
    "anotacoes": "/annotations",
    "alertas": "/alerts",
    "drift": "/drift/reports",
    "modelos": "/mlops/models",
}


def reads(s: Session, metrics: Metrics, repeat: int, detail: dict[str, Any]) -> None:
    s.phase("leituras")
    s.drain()
    for name, template in READS.items():
        path = "/api/v1" + template.format(**s.ids)
        values, size = [], 0
        for i in range(repeat + 2):
            started = time.perf_counter()
            reply = s.http.get(path, headers=s.session)
            if i >= 2:  # as duas primeiras aquecem conexão e cache do banco
                values.append((time.perf_counter() - started) * 1000)
            if reply.status_code != 200:
                sys.exit(f"GET {path}: {reply.status_code} {reply.text[:300]}")
            size = len(reply.content)
        put(metrics, f"leitura.{name}.p50", stats.percentile(values, 50), "ms", "leituras")
        put(metrics, f"leitura.{name}.p95", stats.percentile(values, 95), "ms", "leituras")
        rows = s.drain()
        if rows:
            detail.setdefault("rotas", {})[name] = {"path": template, "bytes": size, **per_request(rows)}


def per_request(rows: list[dict[str, Any]]) -> dict[str, float]:
    n = len(rows)
    return {
        "ms": round(sum(r["ms"] for r in rows) / n, 2),
        "sql_n": round(sum(r.get("sql_n", 0) for r in rows) / n, 1),
        "sql_ms": round(sum(r.get("sql_ms", 0) for r in rows) / n, 2),
        "commits": round(sum(r.get("commit_n", 0) for r in rows) / n, 1),
        "clickhouse_n": round(sum(r.get("clickhouse_n", 0) for r in rows) / n, 1),
        "clickhouse_ms": round(sum(r.get("clickhouse_ms", 0) for r in rows) / n, 2),
    }


PAGES: dict[str, str] = {
    "overview": "/", "traces": "/traces", "trace": "/traces/{trace}", "sessions": "/sessions", "session": "/sessions/{session}",
    "prompts": "/prompts", "playground": "/playground", "datasets": "/datasets", "dataset": "/datasets/{dataset_atual}",
    "data-sets": "/data-sets", "experiments": "/experiments", "blind": "/blind-comparisons", "judge": "/judge",
    "runs": "/runs", "run": "/runs/{run}", "sweeps": "/sweeps", "training": "/training", "models": "/models",
    "lineage": "/lineage", "benchmarks": "/benchmarks", "sandboxes": "/sandboxes", "drift": "/drift", "safety": "/safety",
    "gateway": "/gateway", "annotations": "/annotations", "alerts": "/alerts", "settings": "/settings",
}


# Uma tela de cada área, para o navegador: as mais pesadas ou as mais usadas.
BROWSER_PAGES = ("overview", "traces", "trace", "experiments", "dataset", "run", "training", "models", "gateway", "lineage")


def browser(s: Session, metrics: Metrics, origin: str, repeat: int, profile_dir: Path | None) -> None:
    """O que a pessoa espera no navegador (`apps/web/e2e/perf-browser.cjs`, Chromium do Playwright)."""
    payload = {"base": origin, "repeat": repeat, "profileDir": str(profile_dir) if profile_dir else None,
               "cookies": [{"name": "matrix_session", "value": s.token}, {"name": "matrix_project", "value": s.project_id}],
               "screens": {name: PAGES[name].format(**s.ids) for name in BROWSER_PAGES}}
    done = subprocess.run(["node", "e2e/perf-browser.cjs"], cwd=WEB, input=json.dumps(payload), capture_output=True, text=True, timeout=300, check=False)
    if done.returncode:
        sys.exit("o fluxo `navegador` falhou (precisa do Chromium do Playwright; tire com --flows):\n" + done.stderr[-1500:])
    units = {"fcp": "ms", "lcp": "ms", "script": "ms", "layout": "ms", "cls": "índice", "dom": "nós"}
    for name, values in json.loads(done.stdout.splitlines()[-1]).items():
        for key, unit in units.items():
            put(metrics, f"navegador.{name}.{key}", values[key], unit, "navegador")


def pages(s: Session, metrics: Metrics, flows: list[str], repeat: int, detail: dict[str, Any], probe_out: Path | None) -> None:
    """A web de produção (`next start`) sobre a API real: tempo até o HTML inteiro, e o JavaScript de cada tela."""
    import httpx

    s.phase("telas")
    node_profile = probe_out / "node" if probe_out else None
    port = free_port()
    origin = f"http://127.0.0.1:{port}"
    cmd = ["node", *(["--cpu-prof", f"--cpu-prof-dir={node_profile}"] if node_profile else []),
           str(WEB / "node_modules/next/dist/bin/next"), "start", "-H", "127.0.0.1", "-p", str(port)]
    env = {**s.env, "MATRIX_MOCK": "0", "MATRIX_API_URL": s.base, "MATRIX_WEB_ORIGIN": origin,
           "MATRIX_INSECURE_COOKIES": "1", "NEXT_TELEMETRY_DISABLED": "1"}
    proc = subprocess.Popen(cmd, cwd=WEB, env=env, stdout=s.log, stderr=s.log)
    try:
        with httpx.Client(base_url=origin, timeout=60, trust_env=False,
                          cookies={"matrix_session": s.token, "matrix_project": s.project_id}) as web:
            deadline = time.monotonic() + 60
            while True:
                if proc.poll() is not None or time.monotonic() > deadline:
                    sys.exit("a web não subiu (rode `npm ci && npm run build` em apps/web)")
                try:
                    if httpx.get(f"{origin}/login", timeout=2, trust_env=False).status_code == 200:
                        break
                except httpx.HTTPError:
                    time.sleep(0.05)
            sizes: dict[str, int] = {}
            s.drain()
            for name, template in PAGES.items() if "telas" in flows else ():
                path = template.format(**s.ids)
                values, html = [], ""
                for i in range(repeat + 1):
                    started = time.perf_counter()
                    reply = web.get(path)
                    if i:
                        values.append((time.perf_counter() - started) * 1000)
                    if reply.status_code != 200:
                        sys.exit(f"tela {path}: {reply.status_code} -> {reply.headers.get('location', '')}")
                    html = reply.text
                put(metrics, f"tela.{name}.p50", stats.percentile(values, 50), "ms", "telas")
                scripts = sorted(set(re.findall(r'/_next/static/[^"\\ ]+?\.js', html)))
                for script in scripts:
                    if script not in sizes:
                        with web.stream("GET", script, headers={"accept-encoding": "gzip"}) as response:
                            sizes[script] = sum(len(chunk) for chunk in response.iter_raw())
                put(metrics, f"tela.{name}.js", sum(sizes[x] for x in scripts) / 1024, "KB gzip", "telas")
                rows = s.drain()
                if rows:
                    # As telas repetem as mesmas chamadas em cada visita: o total dividido pelas visitas.
                    visits = repeat + 1
                    calls = Counter(re.sub(r"/[0-9a-f]{32}(?=/|$)", "/*", r["path"]) for r in rows)
                    detail.setdefault("telas", {})[name] = {
                        "path": template, "html_kb": round(len(html.encode()) / 1024, 1),
                        "api_calls": round(len(rows) / visits, 1),
                        "api_ms": round(sum(r["ms"] for r in rows) / visits, 1),
                        "sql_n": round(sum(r.get("sql_n", 0) for r in rows) / visits, 1),
                        "routes": {path: round(n / visits, 1) for path, n in calls.most_common()},
                    }
        if "navegador" in flows:
            s.phase("navegador")
            browser(s, metrics, origin, 1 if repeat == 1 else 3, probe_out / "navegador" if probe_out else None)
        put(metrics, "memoria.web_mb", rss_mb(proc.pid), "MB", "memória")
    finally:
        stop(proc, signal.SIGINT)


def _seconds(start: str, end: str) -> float:
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()


def worker(s: Session, metrics: Metrics, scale: float, picks: int) -> None:
    """Um `matrix-worker` novo esvazia uma fila pronta; depois, com ele parado, quanto demora para pegar um job."""
    sources = {"reference": {"type": "golden_dataset", "ref": s.ids["dataset_referencia"]},
               "current": {"type": "golden_dataset", "ref": s.ids["dataset_atual"]}}
    drift = [s.post("/drift/reports", {"name": f"perf-{i}", **sources})["id"] for i in range(max(int(6 * scale), 2))]
    variants = [{"label": label, "prompt": {"template": "{{question}}"}, "model": {"provider": "fake", "name": label}} for label in ("a", "b")]
    experiments = [
        s.post("/experiments", {"name": f"perf-{i}", "dataset_id": s.ids["dataset_atual"], "variants": variants,
                                "metrics": [{"type": "contains"}]})["id"]
        for i in range(max(int(3 * scale), 1))
    ]
    cmd = [sys.executable, str(HERE / "child.py"), "worker"]
    if s.probe_out is not None:
        cmd += ["--profile", "--out", str(s.probe_out)]
    proc = subprocess.Popen(cmd, env=s.env, stdout=s.log, stderr=s.log)

    def finished(path: str, job: str) -> dict[str, Any] | None:
        body = s.http.get(f"/api/v1{path}/{job}", headers=s.key).json()
        body = body.get("experiment", body)
        if body["status"] == "failed":
            sys.exit(f"{path}/{job} falhou: {body.get('error')}")
        return body if body["status"] in ("done", "completed") else None

    def wait(path: str, job: str, timeout: float = 180) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while (body := finished(path, job)) is None:
            if proc.poll() is not None or time.monotonic() > deadline:
                sys.exit(f"o worker não terminou {path}/{job}")
            time.sleep(0.05)
        return body

    try:
        done = [wait("/drift/reports", j) for j in drift]
        ran = [wait("/experiments", j) for j in experiments]
        put(metrics, "worker.drift.ms", stats.percentile([_seconds(d["started_at"], d["finished_at"]) * 1000 for d in done], 50), "ms", "worker")
        put(metrics, "worker.experimento.ms", stats.percentile([_seconds(d["started_at"], d["finished_at"]) * 1000 for d in ran], 50), "ms", "worker")
        first = min(d["started_at"] for d in done + ran)
        put(metrics, "worker.fila.s", _seconds(first, max(d["finished_at"] for d in done + ran)), "s", "worker")
        waits = []
        for i in range(picks):
            time.sleep(1.1 + (i % 5) * 0.2)  # pega o worker em pontos diferentes do intervalo de busca
            body = wait("/drift/reports", s.post("/drift/reports", {"name": f"espera-{i}", **sources})["id"])
            waits.append(_seconds(body["created_at"], body["started_at"]) * 1000)
        put(metrics, "worker.espera_para_comecar.media", sum(waits) / len(waits), "ms", "worker")
        put(metrics, "memoria.worker_mb", rss_mb(proc.pid), "MB", "memória")
    finally:
        stop(proc)


def sdk(metrics: Metrics) -> None:
    python = subprocess.run([sys.executable, str(HERE / "sdk_bench.py")], capture_output=True, text=True, timeout=120, check=False)
    if python.returncode:
        sys.exit(f"sdk_bench.py: {python.stderr[-1500:]}")
    for name, value in json.loads(python.stdout.splitlines()[-1]).items():
        put(metrics, f"sdk.python.{name}", value, "µs", "SDK")
    if (ROOT / "sdk/typescript/dist/index.js").exists():
        node = subprocess.run(["node", str(HERE / "sdk_bench.mjs")], capture_output=True, text=True, timeout=120, check=False)
        if node.returncode:
            sys.exit(f"sdk_bench.mjs: {node.stderr[-1500:]}")
        for name, value in json.loads(node.stdout.splitlines()[-1]).items():
            put(metrics, f"sdk.typescript.{name}", value, "µs", "SDK")


def load(s: Session, metrics: Metrics, duration: float, warmup: float, levels: tuple[int, ...]) -> None:
    """A carga da C1 (`load_gateway_otlp.py`), com o mesmo gerador, no projeto que ela cria."""
    import load_gateway_otlp as c1

    headers = {"Authorization": f"Bearer {s.load_meta['write_key']}", "X-Matrix-Project": s.load_meta["project_id"]}
    for scenario in c1.SCENARIOS:
        s.phase(f"carga-{scenario}")
        for level in levels:
            row = asyncio.run(c1.run_scenario(s.base, headers, scenario, level, warmup, duration))
            name = f"carga.{scenario}.c{level}"
            put(metrics, f"{name}.rps", row["rps"], "req/s", "carga", "higher")
            put(metrics, f"{name}.p50", row["p50_ms"], "ms", "carga")
            put(metrics, f"{name}.p99", row["p99_ms"], "ms", "carga")
            put(metrics, f"{name}.erros", row["errors"], "erros", "carga")
    put(metrics, "memoria.api_mb", rss_mb(s.api.pid), "MB", "memória")


# ---- medição --------------------------------------------------------------------------------------


def one_pass(store: Store, args: argparse.Namespace, tmp: Path, probe_out: Path | None) -> tuple[Metrics, dict[str, Any]]:
    metrics: Metrics = {}
    detail: dict[str, Any] = {}
    store.reset()
    session = Session(store, tmp, probe_out)
    quick = args.quick
    try:
        put(metrics, "api.partida.s", session.boot_seconds, "s", "memória")
        seed(session, metrics, args.scale)
        if "leituras" in args.flows:
            reads(session, metrics, 5 if quick else 30, detail)
        if {"telas", "navegador"} & set(args.flows):
            pages(session, metrics, args.flows, 1 if quick else 6, detail, probe_out)
        if "worker" in args.flows:
            session.phase("worker")
            worker(session, metrics, args.scale, 2 if quick else 5)
        if "sdk" in args.flows and probe_out is None:
            sdk(metrics)
        if "carga" in args.flows:
            load(session, metrics, 1.0 if quick else 6.0, 0.3 if quick else 1.5, (1, 8) if quick else CONCURRENCY)
    finally:
        session.close()
    return metrics, detail


def preflight(args: argparse.Namespace) -> None:
    """O que falta aparece aqui, antes de gastar minutos de medição. Nada é instalado."""
    if {"telas", "navegador"} & set(args.flows) and not (WEB / "node_modules/next").is_dir():
        sys.exit("faltam os pacotes da web: rode `npm ci` em apps/web")
    if "navegador" in args.flows:
        # MATRIX_CHROMIUM aponta para um Chromium já instalado (o cache pode ter outra revisão que a do pacote).
        check = "process.exit(require('fs').existsSync(process.env.MATRIX_CHROMIUM || require('@playwright/test').chromium.executablePath()) ? 0 : 1)"
        if subprocess.run(["node", "-e", check], cwd=WEB, capture_output=True, check=False).returncode:
            sys.exit("falta o Chromium do Playwright (`npx playwright install chromium` em apps/web), ou tire `navegador` de --flows")
    if "sdk" in args.flows and not (ROOT / "sdk/typescript/node_modules").is_dir() and not (ROOT / "sdk/typescript/dist/index.js").exists():
        sys.exit("faltam os pacotes do SDK TypeScript: rode `npm ci` em sdk/typescript, ou tire `sdk` de --flows")


def build(args: argparse.Namespace) -> None:
    if args.skip_build:
        return
    projects = [WEB] if {"telas", "navegador"} & set(args.flows) else []
    if "sdk" in args.flows and (ROOT / "sdk/typescript/node_modules").is_dir():
        projects.append(ROOT / "sdk/typescript")
    env = {**os.environ, "NEXT_TELEMETRY_DISABLED": "1"}
    for project in projects:
        name = project.relative_to(ROOT)
        print(f"compilando {name} (npm run build)…", file=sys.stderr, flush=True)
        if subprocess.run(["npm", "run", "build"], cwd=project, env=env, stdout=subprocess.DEVNULL, check=False).returncode:
            sys.exit(f"npm run build falhou em {name}")


COMPONENTS = (
    ("gravacao", "API · gravação"), ("leituras", "API · leituras"), ("telas", "API · telas da web"), ("worker", "API · com o worker"),
    ("carga-chat-miss", "API · gateway sem cache"), ("carga-chat-hit", "API · gateway com cache"),
    ("carga-stream", "API · gateway em stream"), ("carga-otlp", "API · ingestão OTLP"),
)


def write_flames(raw: Path, out: Path, label: str) -> dict[str, Any]:
    """Um HTML por fase e o `matrix.html`, com o sistema inteiro em milissegundos por componente."""
    out.mkdir(parents=True, exist_ok=True)
    whole: Counter[str] = Counter()
    top: dict[str, Any] = {}
    for phase, title in (*COMPONENTS, ("processo-worker", "Worker")):
        source = raw / ("worker-processo.folded" if phase == "processo-worker" else f"{phase}.folded")
        if not source.exists():
            continue
        stacks = flame.read_folded(source)
        meta = json.loads(source.with_name(source.name.replace(".folded", ".meta.json")).read_text())
        if not stacks:
            continue
        note = f"{label} · {meta['seconds']} s · amostra a cada {meta['interval_ms']:g} ms · threads paradas fora do gráfico"
        (out / f"{phase}.html").write_text(flame.render_html(stacks, f"MATRIX · {title}", note), encoding="utf-8")
        flame.write_folded(out / f"{phase}.folded.gz", stacks)
        top[title] = {"meta": meta, "top": flame.top_functions(stacks)}
        for stack, count in stacks.items():
            whole[f"{title};{stack}"] += round(count * meta["interval_ms"])
    profiles = sorted((raw / "node").glob("*.cpuprofile"), key=lambda p: p.stat().st_size) if (raw / "node").is_dir() else []
    if profiles:
        stacks = flame.cpuprofile_to_folded(json.loads(profiles[-1].read_text(encoding="utf-8")))
        functions = flame.top_functions(stacks)
        stacks = flame.prune(stacks)  # o do Next passa de 4 MB inteiro
        flame.write_folded(out / "web.folded.gz", stacks)
        (out / "web.html").write_text(flame.render_html(stacks, "MATRIX · Web (Next.js no servidor)", f"{label} · peso em µs"), encoding="utf-8")
        top["Web (Next.js no servidor)"] = {"meta": {"source": "node --cpu-prof"}, "top": functions}
        for stack, micros in stacks.items():
            if micros >= 1000:
                whole[f"Web (Next.js no servidor);{stack}"] += round(micros / 1000)
    client: Counter[str] = Counter()
    for path in sorted((raw / "navegador").glob("*.cpuprofile")) if (raw / "navegador").is_dir() else []:
        for stack, micros in flame.cpuprofile_to_folded(json.loads(path.read_text(encoding="utf-8"))).items():
            client[f"tela {path.stem};{stack}"] += micros
    if client:
        title = "Web (navegador)"
        top[title] = {"meta": {"source": "Profiler do Chromium"}, "top": flame.top_functions(client)}
        client = flame.prune(client)
        flame.write_folded(out / "navegador.folded.gz", client)
        (out / "navegador.html").write_text(flame.render_html(client, f"MATRIX · {title}", f"{label} · peso em µs"), encoding="utf-8")
        for stack, micros in client.items():
            whole[f"{title};{stack}"] += round(micros / 1000)
    whole = flame.prune(Counter({k: v for k, v in whole.items() if v}), 0.0003)
    if whole:
        flame.write_folded(out / "matrix.folded.gz", whole)
        (out / "matrix.html").write_text(
            flame.render_html(whole, "MATRIX · sistema inteiro", f"{label} · peso em ms de relógio por thread, por componente"), encoding="utf-8")
    return top


def render_result(meta: dict[str, Any], metrics: dict[str, dict[str, Any]], detail: dict[str, Any], top: dict[str, Any], statements: list[dict[str, Any]]) -> str:
    n = stats.number
    lines = [f"# Medição `{meta['label']}`", ""]
    if not meta["valid_baseline"]:
        lines += ["**TESTE DA FERRAMENTA. Não vale como antes nem como depois:** só conta a medição completa, no Mac, com os bancos do compose.", ""]
    lines += [
        (f"{meta['machine']}, {meta['cpus']} CPUs, {meta['memory_gb']} GB, Python {meta['python']}, Node {meta['node']}. "
        f"Bancos: {meta['store']}. Escala {meta['scale']:g}. {meta['rounds']} rodada(s). Commit `{meta['commit'][:7]}`"
        f"{' com mudanças locais' if meta['dirty'] else ''}. Carga da máquina no começo: {n(meta['load_average_at_start'])}."), "",
        "Ruído é a faixa entre a menor e a maior rodada, em relação à mediana.", "",
        "| Fluxo | Métrica | Mediana | Menor | Maior | Ruído |", "|---|---|---:|---:|---:|---:|",
    ]
    lines += [f"| {m['flow']} | `{name}` ({m['unit']}) | {n(m['median'])} | {n(m['min'])} | {n(m['max'])} | {n(m['noise_pct'])} % |" for name, m in metrics.items()]
    if detail.get("telas"):
        lines += ["", "## O que cada tela pede à API (passada de perfil)", "", "| Tela | Chamadas | Tempo somado na API (ms) | Comandos SQL | HTML (KB) |", "|---|---:|---:|---:|---:|"]
        for name, d in sorted(detail["telas"].items(), key=lambda kv: -kv[1]["api_calls"]):
            lines.append(f"| {name} | {n(d['api_calls'])} | {n(d['api_ms'])} | {n(d['sql_n'])} | {n(d['html_kb'])} |")
    if detail.get("rotas"):
        lines += ["", "## Banco por rota (passada de perfil)", "", "| Rota | Tempo (ms) | SQL | SQL (ms) | ClickHouse | ClickHouse (ms) | Resposta (KB) |", "|---|---:|---:|---:|---:|---:|---:|"]
        for name, d in sorted(detail["rotas"].items(), key=lambda kv: -kv[1]["ms"]):
            lines.append(f"| {name} | {n(d['ms'])} | {n(d['sql_n'])} | {n(d['sql_ms'])} | {n(d['clickhouse_n'])} | {n(d['clickhouse_ms'])} | {n(d['bytes'] / 1024)} |")
    if statements:
        lines += ["", "## Comandos que mais pesam (passada de perfil)", "", "| Fase | Banco | Vezes | Total (ms) | Maior (ms) | Comando |", "|---|---|---:|---:|---:|---|"]
        for row in statements:
            text = row["statement"][:180].replace("|", "\\|").replace("`", "'")
            lines.append(f"| {row['phase']} | {row['kind']} | {n(row['count'])} | {n(row['total_ms'])} | {n(row['max_ms'])} | `{text}` |")
    for title, data in top.items():
        lines += ["", f"## Funções no topo: {title}", "", "| Função | No topo | Em qualquer ponto |", "|---|---:|---:|"]
        lines += [f"| `{r['function']}` | {n(r['self_pct'])} % | {n(r['total_pct'])} % |" for r in data["top"][:12]]
    return "\n".join(lines) + "\n"


def measure(args: argparse.Namespace) -> int:
    if not LABEL.match(args.label):
        sys.exit("LABEL: letras minúsculas, números, ponto, traço e sublinhado")
    out: Path = args.out / args.label
    if (out / "resultado.json").exists() and not args.force:
        sys.exit(f"{out} já tem uma medição; use outro LABEL ou FORCE=1")
    meta = collect_meta(args)
    if meta["load_average_at_start"] > 0.3 * (meta["cpus"] or 1):
        print(f"AVISO: a máquina já está ocupada (carga {meta['load_average_at_start']}); o ruído vai subir", file=sys.stderr)
    if "Battery" in meta["power"]:
        print("AVISO: o Mac está na bateria; ligue na tomada, senão o processador muda de ritmo", file=sys.stderr)
    preflight(args)
    build(args)
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="matrix-perf-") as tmp_name:
        tmp = Path(tmp_name)
        store = Store(args.store, tmp)
        rounds = []
        for i in range(args.rounds):
            metrics, _ = one_pass(store, args, tmp, None)
            rounds.append(metrics)
            print(f"rodada {i + 1}/{args.rounds} pronta ({time.monotonic() - started:.0f} s)", file=sys.stderr, flush=True)
        raw = tmp / "perfil"
        detail: dict[str, Any] = {}
        top: dict[str, Any] = {}
        statements: list[dict[str, Any]] = []
        if not args.no_profile:
            raw.mkdir()
            _, detail = one_pass(store, args, tmp, raw)
            for path in sorted(raw.glob("*.probe.json")):
                phase = path.name.removesuffix(".probe.json")
                statements += [{"phase": phase, **row} for row in json.loads(path.read_text())["statements"]]
            statements = sorted((r for r in statements if r["kind"] != "commit"), key=lambda r: -r["total_ms"])[:25]
            top = write_flames(raw, out / "flame", args.label)
            print(f"perfil pronto ({time.monotonic() - started:.0f} s)", file=sys.stderr, flush=True)
        store.reset()
    out.mkdir(parents=True, exist_ok=True)
    metrics = stats.aggregate(rounds)
    meta["seconds"] = round(time.monotonic() - started)
    result = {"meta": meta, "metrics": metrics, "detail": detail, "statements": statements, "top": top}
    (out / "resultado.json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "resultado.md").write_text(render_result(meta, metrics, detail, top, statements), encoding="utf-8")
    print(out / "resultado.md")
    return 0


def compare(args: argparse.Namespace) -> int:
    sides = [json.loads((args.out / label / "resultado.json").read_text(encoding="utf-8")) for label in (args.before, args.after)]
    result = stats.compare(*sides)
    target = args.out / f"{args.before}-contra-{args.after}"
    target.mkdir(parents=True, exist_ok=True)
    (target / "comparacao.json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (target / "comparacao.md").write_text(stats.render_comparison(result), encoding="utf-8")
    for after in sorted((args.out / args.after / "flame").glob("*.folded.gz")):
        name = after.name.removesuffix(".folded.gz")
        before = args.out / args.before / "flame" / after.name
        if before.exists():
            page = flame.render_html(flame.read_folded(after), f"MATRIX · {name} · diferença",
                                     f"largura: {args.after}; vermelho: participação maior que em {args.before}; azul: menor",
                                     base=flame.read_folded(before))
            (target / f"{name}.html").write_text(page, encoding="utf-8")
    print(target / "comparacao.md")
    return 1 if result["not_comparable"] else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    sub = parser.add_subparsers(dest="command", required=True)
    m = sub.add_parser("medir")
    m.add_argument("--label", required=True)
    m.add_argument("--rounds", type=int, default=5)
    m.add_argument("--store", choices=("compose", "sqlite"), default="compose")
    m.add_argument("--scale", type=float, default=1.0)
    m.add_argument("--flows", type=lambda v: [x for x in v.split(",") if x], default=list(FLOWS))
    m.add_argument("--quick", action="store_true", help="teste curto da ferramenta; o resultado não vale como medição")
    m.add_argument("--no-profile", action="store_true")
    m.add_argument("--skip-build", action="store_true")
    m.add_argument("--force", action="store_true")
    c = sub.add_parser("comparar")
    c.add_argument("before")
    c.add_argument("after")
    args = parser.parse_args(argv)
    if args.command == "comparar":
        return compare(args)
    if unknown := set(args.flows) - set(FLOWS):
        parser.error(f"fluxo desconhecido: {', '.join(sorted(unknown))}")
    if args.rounds < 1:
        parser.error("--rounds precisa ser 1 ou mais")
    if args.quick and args.scale == 1.0:
        args.scale = 0.1
    return measure(args)


if __name__ == "__main__":
    sys.exit(main())
