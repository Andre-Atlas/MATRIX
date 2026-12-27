#!/usr/bin/env python3
"""Valida deploy/compose.yaml sem Docker: depends_on e volumes consistentes, portas só em 127.0.0.1,
web sem MATRIX_API_KEY e com MATRIX_WEB_ORIGIN obrigatória, nenhum network_mode host, ollama só no
perfil llm com tag fixa e sem OLLAMA_ORIGINS/OLLAMA_HOST; prometheus e backup-status só no perfil observability, o
token do /metrics só como secret (arquivo) e nunca no ambiente deles nem no prometheus.yml (Ciclo 8 P1); as variáveis de operador (OPERATOR_VARS) chegam
a api e worker, toda variável MATRIX_* citada no código chega a eles ou está em NOT_PASSED, e toda variável
repassada por `${...}` aparece em deploy/.env.example (auditoria P-4).
Avisos (não falham, Ciclo 6 B1, auditoria S-6): sem MATRIX_MIGRATION_DATABASE_URL em nenhum serviço, com ela
em api/worker, ou com api/worker conectando como o superusuário do contêiner do PostgreSQL.
`--pins` lista as imagens sem digest `@sha256:` (auditoria S-7); o teste do repositório exige que não haja nenhuma.
deploy/compose.ollama-native.yaml (Ollama nativo no Mac, Ciclo 9 M0) só pode trocar o padrão das duas URLs do servidor de
modelo de api e worker para http://host.docker.internal:11434 e mapear esse nome ao host-gateway (check_native_override).
deploy/compose.light.yaml (perfil leve, opcional) só pode mudar a memória e a configuração do ClickHouse e o ritmo dos
healthchecks (check_light_override).
Requer PyYAML. Saída 1 se algo falhar."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

import yaml

_ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
PATH = Path(_ARGS[0]) if _ARGS else Path(__file__).resolve().parent.parent / "deploy" / "compose.yaml"

# Variáveis que o operador define em deploy/.env e que o código lê (auditoria P-4): sem estar aqui, na lista
# fechada do compose, elas não chegam ao contêiner e a mensagem de erro da API manda usá-las em vão.
OPERATOR_VARS = (
    "MATRIX_SANDBOX_IMAGES",
    "MATRIX_SANDBOX_INSPECT_IMAGE",
    "MATRIX_API_DOCS",
    "MATRIX_GATEWAY_LOCAL_MODELS",
    "MATRIX_GATEWAY_LOCAL_TIMEOUT_SECONDS",
    "MATRIX_GATEWAY_LOCAL_STREAM_IDLE_SECONDS",
    "MATRIX_LOCAL_BENCHMARK_MODELS",
    "MATRIX_DATA_SET_MAX_FILES",
    "MATRIX_DATA_SET_MAX_PROJECT_FILES",
    "MATRIX_VECTOR_CACHE_SECONDS",
    "MATRIX_EGRESS_MODE",
    "MATRIX_EGRESS_ALLOW_PRIVATE",
    "MATRIX_EGRESS_ALLOWED_PORTS",
    "MATRIX_RULE_WEBHOOK_ENDPOINTS",
    "MATRIX_MAX_EXPERIMENT_CELLS",
    "MATRIX_EXPERIMENT_CONCURRENCY",
    "MATRIX_JUDGE_BASE_URL",
    "MATRIX_JUDGE_CELL_TIMEOUT_S",
    "MATRIX_JUDGE_JOB_TIMEOUT_S",
    "MATRIX_SYNTHETIC_MODEL",
    "MATRIX_SYNTHETIC_JOB_TIMEOUT_S",
    "MATRIX_PRICES_FILE",
    "MATRIX_ALLOW_PROJECT_CREATION",
    "MATRIX_MAX_PROJECTS_PER_USER",
    "MATRIX_MAX_ARTIFACT_BYTES",
    "MATRIX_PROJECT_QUOTA_BYTES",
    "MATRIX_SANDBOX_CPUS",
    "MATRIX_SANDBOX_MEMORY",
    "MATRIX_SANDBOX_PIDS_LIMIT",
    "MATRIX_BENCHMARK_ALLOWED_ENV_VARS",
)
_INTERNAL = "limite interno: vale o padrão do código; para mudar, acrescente-a ao server-env do compose"
# Variáveis que o código lê e que o compose deixa de fora de propósito (README: "não repassadas pelo
# compose"). Toda outra variável MATRIX_* lida pelo código precisa estar no ambiente de api/worker.
NOT_PASSED: dict[str, str] = {
    "MATRIX_MIGRATION_DATABASE_URL": "URL da dona do schema (B1): só o serviço migrate a recebe, nunca api/worker",
    "MATRIX_HOST": "bind do contêiner, fixo na imagem",
    "MATRIX_PORT": "porta do contêiner, fixa na imagem e no healthcheck",
    "MATRIX_ENV": "só test/dev liberam o sandbox `fake`; a pilha de produção não o define",
    "MATRIX_BENCHMARK_DATA_DIR": "desligado (B1, ADR-017): dados de benchmark do operador, só à mão e com o OK do dono",
    "MATRIX_CLICKHOUSE_DATABASE": "banco do ClickHouse da própria pilha",
    "MATRIX_WORKER_HEALTH_FILE": "arquivo de vida do worker, lido pelo healthcheck da imagem",
    "MATRIX_WORKER_HEALTH_MAX_AGE": "idade máxima do arquivo de vida, casada com o healthcheck",
    "MATRIX_WORKER_SHUTDOWN_SECONDS": "precisa ficar abaixo de stop_grace_period do worker; mude os dois juntos",
    "MATRIX_S3_ACCESS_KEY": "S3 fora do compose (não validado)",
    "MATRIX_S3_AUTO_CREATE_BUCKET": "S3 fora do compose (não validado)",
    "MATRIX_S3_BUCKET": "S3 fora do compose (não validado)",
    "MATRIX_S3_ENDPOINT": "S3 fora do compose (não validado)",
    "MATRIX_S3_PUBLIC_ENDPOINT": "S3 fora do compose (não validado)",
    "MATRIX_S3_REGION": "S3 fora do compose (não validado)",
    "MATRIX_S3_SECRET_KEY": "S3 fora do compose (não validado)",
    "MATRIX_S3_TRUST_CHECKSUM": "S3 fora do compose (não validado)",
    "MATRIX_ARTIFACT_URL_TTL_SECONDS": _INTERNAL,
    "MATRIX_VERIFY_HASH_MAX_BYTES": _INTERNAL,
    "MATRIX_MAX_BODY_BYTES": _INTERNAL,
    "MATRIX_MAX_JSON_BODY_BYTES": _INTERNAL,
    "MATRIX_MAX_ATTRIBUTE_CHARS": _INTERNAL,
    "MATRIX_MAX_POINTS_PER_KEY": _INTERNAL,
    "MATRIX_MAX_POINTS_PER_RUN": _INTERNAL,
    "MATRIX_MAX_NORMALIZED_FACTOR": _INTERNAL,
    "MATRIX_MAX_DATASET_COMMIT_ITEMS": _INTERNAL,
    "MATRIX_SESSION_ABSOLUTE_TTL_SECONDS": _INTERNAL,
    "MATRIX_SESSION_IDLE_TTL_SECONDS": _INTERNAL,
    "MATRIX_SESSION_REMEMBER_ABSOLUTE_TTL_SECONDS": _INTERNAL,
    "MATRIX_SESSION_REMEMBER_IDLE_TTL_SECONDS": _INTERNAL,
    "MATRIX_EGRESS_CONNECT_TIMEOUT": _INTERNAL,
    "MATRIX_EGRESS_MAX_REQUEST_BYTES": _INTERNAL,
    "MATRIX_GATEWAY_STATS_TTL_S": _INTERNAL,
}
_CODE_VAR_RE = re.compile(r"[\"`](MATRIX_[A-Z0-9_]*[A-Z0-9])[\"`]")
_ENV_ASSIGN_RE = re.compile(r"^#?\s*([A-Z][A-Z0-9_]*)=", re.M)
_VAR_REF_RE = re.compile(r"\$\{([A-Z][A-Z0-9_]*)")


def unpinned_images(doc: dict) -> list[str]:
    """Imagens de `services` sem digest `@sha256:` (S-7). Informativo: o digest só se obtém com rede/Docker."""
    return sorted(
        str(svc.get("image")) for svc in (doc.get("services") or {}).values()
        if svc.get("image") and "@sha256:" not in str(svc["image"])
    )


def code_env_vars(src: Path) -> set[str]:
    """Nomes MATRIX_* citados entre aspas no código do servidor (leituras diretas do ambiente e mensagens
    que mandam o operador usá-los). Os campos das classes de Settings o teste do script cobre importando-as."""
    names: set[str] = set()
    for path in src.rglob("*.py"):
        names |= set(_CODE_VAR_RE.findall(path.read_text(encoding="utf-8")))
    return names


def _env_map(raw: Any) -> dict[str, str]:
    if isinstance(raw, dict):
        return {str(k): "" if v is None else str(v) for k, v in raw.items()}
    out: dict[str, str] = {}
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str) and "=" in item:
                k, v = item.split("=", 1)
                out[k] = v
    return out


def check(doc: dict, env_example: str | None = None, code_vars: set[str] | None = None) -> list[str]:
    errors: list[str] = []
    services = doc.get("services") or {}
    volumes = set((doc.get("volumes") or {}).keys())
    used: set[str] = set()
    for name, svc in services.items():
        deps = svc.get("depends_on") or []
        for dep in deps if isinstance(deps, list) else deps.keys():
            if dep not in services:
                errors.append(f"{name}: depends_on aponta para serviço inexistente '{dep}'")
        for vol in svc.get("volumes") or []:
            src = vol.split(":")[0] if isinstance(vol, str) else vol.get("source", "")
            if src and not src.startswith(("/", ".", "~")):
                used.add(src)
                if src not in volumes:
                    errors.append(f"{name}: volume nomeado '{src}' não declarado em volumes:")
        for port in svc.get("ports") or []:
            if not str(port).startswith("127.0.0.1:"):
                errors.append(f"{name}: porta publicada fora de 127.0.0.1: {port}")
        if str(svc.get("network_mode", "")).strip() == "host":
            errors.append(f"{name}: network_mode host publica todas as portas fora de 127.0.0.1")
    for v in volumes - used:
        errors.append(f"volume '{v}' declarado mas não usado")
    web = _env_map((services.get("web") or {}).get("environment"))
    if "MATRIX_API_KEY" in web:
        errors.append("web não deve receber MATRIX_API_KEY")
    if not re.search(r"\$\{MATRIX_WEB_ORIGIN:\?", web.get("MATRIX_WEB_ORIGIN", "")):
        errors.append("web: MATRIX_WEB_ORIGIN deve ser obrigatória (${MATRIX_WEB_ORIGIN:?...})")
    for key in ("MATRIX_WEB_TRUST_FORWARDED_FOR", "MATRIX_TRUSTED_PROXY_HEADER"):
        if key not in web:
            errors.append(f"web: falta {key}")
    api = _env_map((services.get("api") or {}).get("environment"))
    worker = _env_map((services.get("worker") or {}).get("environment"))
    for key in (
        "MATRIX_TRUSTED_PROXY_HEADER",
        "MATRIX_PASSWORD_HASH_CONCURRENCY",
        "MATRIX_MAX_RUNS_PER_PROJECT",
        "MATRIX_MAX_ACTIVE_RUNS_PER_PROJECT",
        "MATRIX_ARTIFACT_BACKEND",
        "MATRIX_ARTIFACT_LOCAL_DIR",
        "MATRIX_SECRET_KEY",
        "MATRIX_SANDBOX_IMAGES",
        "OPENAI_API_KEY",
        "OPENAI_BASE_URL",
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_BASE_URL",
    ):
        if key not in api:
            errors.append(f"api: falta {key}")
    # R2 do Ciclo 8 (M1-L1): fora do compose o /metrics do worker escuta só em 127.0.0.1; no compose ele precisa
    # de todas as interfaces do contêiner para o Prometheus e a web o alcançarem pela rede interna.
    if "worker" in services and worker.get("MATRIX_WORKER_METRICS_HOST") != "0.0.0.0":
        errors.append("worker: MATRIX_WORKER_METRICS_HOST deve ser 0.0.0.0 (o padrão do código é 127.0.0.1)")
    for svc_name, env_map in (("api", api), ("worker", worker)):
        for secret_key in ("MATRIX_ADMIN_TOKEN", "MATRIX_SECRET_KEY", "MATRIX_RULE_SECRET_DEFAULT", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
            val = env_map.get(secret_key, "")
            if val and not re.fullmatch(r"\$\{[A-Z0-9_]+(?::-|:\?[^}]+)?\}", val):
                errors.append(f"{svc_name}: {secret_key} não pode conter valor literal")
        if any(k.startswith("MATRIX_S3_") for k in env_map):
            errors.append(f"{svc_name}: MATRIX_S3_* não deve estar no compose (não validado)")
    if "minio" in services or "s3" in services:
        errors.append("nenhum serviço S3/MinIO padrão deve estar no compose")
    if "rustfs" in services:
        rustfs = services["rustfs"] or {}
        if rustfs.get("profiles") != ["dev"]:
            errors.append("rustfs deve restringir-se a profiles: ['dev']")
        rustfs_env = _env_map(rustfs.get("environment"))
        for k, v in rustfs_env.items():
            if not re.fullmatch(r"\$\{[A-Z0-9_]+:\?[^}]+\}", v):
                errors.append(f"rustfs: variável {k} deve vir do ambiente sem valor hardcoded")
        for svc_name, svc in services.items():
            deps = svc.get("depends_on") or []
            dep_names = deps if isinstance(deps, list) else deps.keys()
            if "rustfs" in dep_names:
                errors.append(f"{svc_name}: não deve depender de rustfs (perfil dev apenas)")
    for key in OPERATOR_VARS:
        for svc_name, env_map in (("api", api), ("worker", worker)):
            if key not in env_map:
                errors.append(f"{svc_name}: falta {key} (variável de operador, P-4)")
            elif f"${{{key}" not in env_map[key]:
                errors.append(f"{svc_name}: {key} deve vir do ambiente (${{{key}:-padrão}})")
    for var in sorted((code_vars or set()) - set(api) - set(worker) - set(NOT_PASSED)):
        errors.append(f"api/worker: o código lê {var}, que não chega ao contêiner (P-4; ou liste em NOT_PASSED)")
    if env_example is not None:
        documented = set(_ENV_ASSIGN_RE.findall(env_example))
        referenced = {v for svc in services.values() for v in _VAR_REF_RE.findall(str(svc.get("environment") or ""))}
        for var in sorted(referenced - documented):
            errors.append(f"deploy/.env.example não documenta {var}")
    for key in ("MATRIX_LOCAL_MODEL_ENDPOINTS", "MATRIX_LOCAL_LLM_URL"):
        for svc_name, env_map in (("api", api), ("worker", worker)):
            if key not in env_map:
                errors.append(f"{svc_name}: falta {key}")
    if "ollama" in services:
        ollama = services["ollama"] or {}
        if ollama.get("profiles") != ["llm"]:
            errors.append("ollama deve restringir-se a profiles: ['llm']")
        image = str(ollama.get("image", ""))
        # The digest pin (S-7) goes after the tag: `ollama/ollama:X.Y.Z@sha256:<64 hex>`.
        ref, _, digest = image.partition("@")
        if digest and not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            errors.append(f"ollama: digest inválido em '{image}'")
        repo, _, tag = ref.rpartition(":")
        if not repo.endswith("ollama/ollama") or not re.fullmatch(r"\d+\.\d+\.\d+", tag):
            errors.append(f"ollama: imagem precisa de tag fixa (ollama/ollama:X.Y.Z), não '{image}'")
        if not any(str(v).startswith("ollama-data:") for v in ollama.get("volumes") or []):
            errors.append("ollama: modelos devem ficar no volume nomeado ollama-data")
        if "healthcheck" not in ollama:
            errors.append("ollama: falta healthcheck")
        for k, v in _env_map(ollama.get("environment")).items():
            if k in ("OLLAMA_ORIGINS", "OLLAMA_HOST"):
                # ORIGINS abre CORS a sites arbitrários; HOST muda o bind (a API não tem autenticação).
                errors.append(f"ollama: {k} não deve ser definida no compose (API sem autenticação)")
            if not re.fullmatch(r"\$\{[A-Z0-9_]+(?::-[^}]*|:\?[^}]+)?\}", v):
                errors.append(f"ollama: variável {k} deve vir do ambiente")
        for svc_name, svc in services.items():
            deps = svc.get("depends_on") or []
            if "ollama" in (deps if isinstance(deps, list) else deps.keys()):
                errors.append(f"{svc_name}: não deve depender de ollama (perfil llm opcional)")
    errors += check_observability(doc)
    return errors


OBSERVABILITY = ("prometheus", "backup-status")
METRICS_SECRET = "matrix_metrics_token"


def check_observability(doc: dict) -> list[str]:
    """Perfil observability (Ciclo 8 P1, AND-103): opcional, sem porta fora do Prometheus, config só leitura, e o
    token do /metrics chegando ao Prometheus apenas como arquivo (secret), nunca como variável de ambiente."""
    errors: list[str] = []
    services = doc.get("services") or {}
    for name in OBSERVABILITY:
        if name not in services:
            continue
        svc = services[name] or {}
        if svc.get("profiles") != ["observability"]:
            errors.append(f"{name} deve restringir-se a profiles: ['observability']")
        for key in ("environment", "env_file"):
            if svc.get(key):
                errors.append(f"{name}: sem {key} (o token do /metrics só chega como secret, P1)")
        for vol in svc.get("volumes") or []:
            if isinstance(vol, dict):
                bind, read_only = vol.get("type") == "bind", bool(vol.get("read_only"))
            else:
                bind = not str(vol).split(":")[0].replace("_", "").replace("-", "").isalnum()
                read_only = str(vol).endswith(":ro")
            if bind and not read_only:
                errors.append(f"{name}: montagem do host precisa ser só leitura (:ro): {vol}")
        for other, other_svc in services.items():
            deps = (other_svc or {}).get("depends_on") or []
            if name in (deps if isinstance(deps, list) else deps.keys()):
                errors.append(f"{other}: não deve depender de {name} (perfil observability opcional)")
    if (services.get("backup-status") or {}).get("ports"):
        errors.append("backup-status: não publica porta (só a rede do compose)")
    if "prometheus" in services:
        wanted = [s if isinstance(s, str) else (s or {}).get("source") for s in services["prometheus"].get("secrets") or []]
        if METRICS_SECRET not in wanted:
            errors.append(f"prometheus: falta o secret {METRICS_SECRET} (token do /metrics por arquivo)")
        secret = (doc.get("secrets") or {}).get(METRICS_SECRET) or {}
        if secret.get("environment") != "MATRIX_METRICS_TOKEN":
            errors.append(f"secrets.{METRICS_SECRET} deve vir de environment: MATRIX_METRICS_TOKEN")
    for name, svc in services.items():
        if name in ("api", "worker", "web"):  # web: tela de operação (W1), lê o /metrics no servidor
            continue
        rest = {k: v for k, v in (svc or {}).items() if k != "secrets"}
        if "MATRIX_METRICS_TOKEN" in str(rest):
            errors.append(f"{name}: MATRIX_METRICS_TOKEN só em api, worker e web (o Prometheus lê o secret)")
    return errors


def check_prometheus_config(cfg: dict) -> list[str]:
    """deploy/observability/prometheus.yml: api e worker lidos com Bearer de credentials_file, nunca com o token no
    próprio arquivo (credentials, bearer_token, senha)."""
    errors: list[str] = []
    jobs = {str(j.get("job_name")): j for j in cfg.get("scrape_configs") or []}
    for job in ("matrix-api", "matrix-worker"):
        auth = (jobs.get(job) or {}).get("authorization") or {}
        if job not in jobs:
            errors.append(f"prometheus.yml: falta o job {job}")
        elif not auth.get("credentials_file", "").startswith("/run/secrets/"):
            errors.append(f"prometheus.yml: {job} precisa de authorization.credentials_file em /run/secrets/")
        if job in jobs and jobs[job].get("follow_redirects") is not False:
            errors.append(f"prometheus.yml: {job} precisa de follow_redirects: false (o token seguiria o redirect)")
    text = str(cfg)  # scrape, remote_write/read, alerting e global: nenhum segredo no próprio arquivo
    for key in ("'credentials'", "'bearer_token'", "'password'"):
        if key in text:
            errors.append(f"prometheus.yml: {key.strip(chr(39))} no próprio arquivo; use um *_file")
    return errors


def warnings(doc: dict) -> list[str]:
    """Banco sem superusuário (Ciclo 6, B1; auditoria S-6). Só avisos: sem a URL de migração o comportamento
    antigo (Alembic e aplicação na mesma role) continua funcionando."""
    found: list[str] = []
    services = doc.get("services") or {}
    envs = {name: _env_map((svc or {}).get("environment")) for name, svc in services.items()}
    if not any("MATRIX_MIGRATION_DATABASE_URL" in env for env in envs.values()):
        found.append(
            "nenhum serviço define MATRIX_MIGRATION_DATABASE_URL: Alembic e aplicação usam a mesma role do banco"
        )
    pg_user = _env_map((services.get("postgres") or {}).get("environment")).get("POSTGRES_USER", "")
    for name in ("api", "worker"):
        env = envs.get(name, {})
        if "MATRIX_MIGRATION_DATABASE_URL" in env:
            found.append(
                f"{name}: recebe MATRIX_MIGRATION_DATABASE_URL (a senha da dona do schema); deixe-a só no migrate"
            )
        url = env.get("MATRIX_DATABASE_URL", "")
        if pg_user and re.search(rf"://{re.escape(pg_user)}[:@]", url):
            found.append(
                f"{name}: MATRIX_DATABASE_URL conecta como '{pg_user}', o superusuário do contêiner do PostgreSQL"
            )
    return found


NATIVE_OVERRIDE = "compose.ollama-native.yaml"
NATIVE_URL = "http://host.docker.internal:11434"
_NATIVE_ENV = ("MATRIX_LOCAL_MODEL_ENDPOINTS", "MATRIX_LOCAL_LLM_URL")


def check_native_override(doc: dict) -> list[str]:
    """deploy/compose.ollama-native.yaml (Ciclo 9 M0, AND-112; ADR-016): somado ao compose.yaml no Mac, aponta api e
    worker para o Ollama nativo (Metal). Ele só pode trocar o padrão das duas URLs do servidor de modelo, que continuam
    vindo do ambiente (`${VAR:-http://host.docker.internal:11434}`), e mapear host.docker.internal ao host-gateway.
    Nada mais: nem serviço novo, porta, rede, volume ou variável (MATRIX_EGRESS_ALLOW_PRIVATE abriria toda rede privada)."""
    errors: list[str] = []
    services = doc.get("services") or {}
    extra = sorted(set(services) - {"api", "worker"})
    if extra:
        errors.append(f"{NATIVE_OVERRIDE}: só api e worker, não {', '.join(extra)}")
    if set(doc) - {"services"}:
        errors.append(f"{NATIVE_OVERRIDE}: só a chave services, não {', '.join(sorted(set(doc) - {'services'}))}")
    for name in ("api", "worker"):
        svc = services.get(name)
        if not isinstance(svc, dict):
            errors.append(f"{NATIVE_OVERRIDE}: falta o serviço {name}")
            continue
        keys = set(svc) - {"environment", "extra_hosts"}
        if keys:
            errors.append(f"{NATIVE_OVERRIDE}: {name} só pode ter environment e extra_hosts, não {', '.join(sorted(keys))}")
        env = _env_map(svc.get("environment"))
        if set(env) != set(_NATIVE_ENV):
            errors.append(f"{NATIVE_OVERRIDE}: {name} só pode definir {' e '.join(_NATIVE_ENV)}")
        for key in _NATIVE_ENV:
            if key in env and env[key] != f"${{{key}:-{NATIVE_URL}}}":
                errors.append(f"{NATIVE_OVERRIDE}: {name}: {key} deve ser ${{{key}:-{NATIVE_URL}}}")
        hosts = svc.get("extra_hosts") or []
        if hosts not in ([], ["host.docker.internal:host-gateway"]):
            errors.append(f"{NATIVE_OVERRIDE}: {name}: extra_hosts só pode mapear host.docker.internal:host-gateway")
    return errors


LIGHT_OVERRIDE = "compose.light.yaml"
LIGHT_MEMORY = "${MATRIX_LIGHT_CLICKHOUSE_MEMORY:-3g}"
LIGHT_MOUNTS = (
    "./clickhouse/light.xml:/etc/clickhouse-server/config.d/matrix-light.xml:ro",
    "./clickhouse/light-users.xml:/etc/clickhouse-server/users.d/matrix-light.xml:ro",
)
_LIGHT_SERVICES = ("clickhouse", "postgres", "api", "worker")
_LIGHT_HEALTH = {"start_period", "start_interval", "interval", "timeout", "retries"}


def check_light_override(doc: dict) -> list[str]:
    """deploy/compose.light.yaml (perfil leve, MATRIX_LIGHT=1): somado ao compose.yaml, deixa o ClickHouse menor e os
    healthchecks menos frequentes. Só isso: nem serviço novo, porta, rede, variável ou volume de dados, e o teste de cada
    healthcheck continua o do compose.yaml. Só o ClickHouse tem limite de memória (em api e worker, derrubaria um job)."""
    errors: list[str] = []
    extra_top = sorted(k for k in doc if k != "services" and not str(k).startswith("x-"))
    if extra_top:
        errors.append(f"{LIGHT_OVERRIDE}: só a chave services, não {', '.join(extra_top)}")
    services = doc.get("services") or {}
    extra = sorted(set(services) - set(_LIGHT_SERVICES))
    if extra:
        errors.append(f"{LIGHT_OVERRIDE}: só {', '.join(_LIGHT_SERVICES)}, não {', '.join(extra)}")
    for name in _LIGHT_SERVICES:
        svc = services.get(name)
        if not isinstance(svc, dict):
            errors.append(f"{LIGHT_OVERRIDE}: falta o serviço {name}")
            continue
        allowed = {"healthcheck", "mem_limit", "volumes"} if name == "clickhouse" else {"healthcheck"}
        keys = set(svc) - allowed
        if keys:
            errors.append(f"{LIGHT_OVERRIDE}: {name} só pode ter {', '.join(sorted(allowed))}, não {', '.join(sorted(keys))}")
        health = set(svc.get("healthcheck") or {}) - _LIGHT_HEALTH
        if health:
            errors.append(f"{LIGHT_OVERRIDE}: {name}: o healthcheck só pode mudar de ritmo, não {', '.join(sorted(health))}")
    clickhouse = services.get("clickhouse")
    if isinstance(clickhouse, dict):
        if clickhouse.get("mem_limit") != LIGHT_MEMORY:
            errors.append(f"{LIGHT_OVERRIDE}: clickhouse: mem_limit deve ser {LIGHT_MEMORY}")
        if sorted(map(str, clickhouse.get("volumes") or [])) != sorted(LIGHT_MOUNTS):
            errors.append(f"{LIGHT_OVERRIDE}: clickhouse: só pode montar {' e '.join(LIGHT_MOUNTS)}")
    return errors


def main() -> int:
    doc = yaml.safe_load(PATH.read_text())
    example = PATH.parent / ".env.example"
    src = PATH.resolve().parent.parent / "server" / "src"
    code_vars = code_env_vars(src) if src.is_dir() else None
    errors = check(doc, example.read_text() if example.exists() else None, code_vars)
    native = PATH.parent / NATIVE_OVERRIDE
    if native.exists():
        errors += check_native_override(yaml.safe_load(native.read_text()) or {})
    light = PATH.parent / LIGHT_OVERRIDE
    if light.exists():
        errors += check_light_override(yaml.safe_load(light.read_text()) or {})
    prom = PATH.parent / "observability" / "prometheus.yml"
    if prom.exists():
        errors += check_prometheus_config(yaml.safe_load(prom.read_text()) or {})
    for e in errors:
        print(f"FAIL  {e}")
    for w in warnings(doc):
        print(f"WARN  {w}")
    if "--pins" in sys.argv:
        for image in unpinned_images(doc):
            print(f"INFO  sem digest: {image}")
    print("compose OK" if not errors else f"{len(errors)} problema(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
