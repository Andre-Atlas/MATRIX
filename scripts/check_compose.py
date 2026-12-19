#!/usr/bin/env python3
"""Valida deploy/compose.yaml sem Docker: depends_on e volumes consistentes, portas só em 127.0.0.1,
web sem MATRIX_API_KEY e com MATRIX_WEB_ORIGIN obrigatória, nenhum network_mode host, ollama só no
perfil llm com tag fixa e sem OLLAMA_ORIGINS/OLLAMA_HOST; as variáveis de operador (OPERATOR_VARS) chegam
a api e worker e toda variável repassada por `${...}` aparece em deploy/.env.example (auditoria P-4).
`--pins` lista, sem falhar, as imagens sem digest `@sha256:` (auditoria S-7). Requer PyYAML. Saída 1 se algo falhar."""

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
)
_ENV_ASSIGN_RE = re.compile(r"^#?\s*([A-Z][A-Z0-9_]*)=", re.M)
_VAR_REF_RE = re.compile(r"\$\{([A-Z][A-Z0-9_]*)")


def unpinned_images(doc: dict) -> list[str]:
    """Imagens de `services` sem digest `@sha256:` (S-7). Informativo: o digest só se obtém com rede/Docker."""
    return sorted(
        str(svc.get("image")) for svc in (doc.get("services") or {}).values()
        if svc.get("image") and "@sha256:" not in str(svc["image"])
    )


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


def check(doc: dict, env_example: str | None = None) -> list[str]:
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
    for svc_name, env_map in (("api", api), ("worker", worker)):
        for secret_key in ("MATRIX_ADMIN_TOKEN", "MATRIX_SECRET_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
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
        repo, _, tag = image.rpartition(":")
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
    return errors


def main() -> int:
    doc = yaml.safe_load(PATH.read_text())
    example = PATH.parent / ".env.example"
    errors = check(doc, example.read_text() if example.exists() else None)
    for e in errors:
        print(f"FAIL  {e}")
    if "--pins" in sys.argv:
        for image in unpinned_images(doc):
            print(f"INFO  sem digest: {image}")
    print("compose OK" if not errors else f"{len(errors)} problema(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
