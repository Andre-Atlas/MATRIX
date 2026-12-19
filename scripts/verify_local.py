#!/usr/bin/env python3
"""Local end-to-end verification for MATRIX (ADR-016, L10/A2).

Brings up PostgreSQL, ClickHouse, RustFS (dev S3), and Ollama via `deploy/compose.yaml`,
verifies chat + embedding smoke calls against Ollama, runs the `server` pytest suite
against real Postgres/ClickHouse/RustFS/Docker/Ollama in an isolated database (`matrix_test_c`),
enforces `scripts/check_skips.py --strict-local`, runs `ruff check .`, and prints a step summary.
"""

from __future__ import annotations

import importlib.util
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

import boto3
import httpx
import psycopg
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from psycopg import sql

ROOT = Path(__file__).resolve().parent.parent
COMPOSE_FILE = ROOT / "deploy" / "compose.yaml"
SERVER_DIR = ROOT / "server"
DEFAULT_MODELS = ("qwen2.5:0.5b", "all-minilm", "moondream")
# Local judge model (ADR-020); pulled too so the live judge test (`engines`) runs instead of skipping.
DEFAULT_JUDGE_MODEL = "qwen2.5:7b"
RESERVED_DBS = frozenset({"matrix", "postgres", "template0", "template1"})


@dataclass
class StepResult:
    name: str
    passed: bool
    elapsed_s: float
    detail: str = ""


def _parse_env_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        out[key] = val
    return out


def _resolve_model(primary: str, fallback: str, default: str, cfg: dict[str, str]) -> str:
    return (
        os.environ.get(primary, "").strip()
        or cfg.get(primary, "").strip()
        or os.environ.get(fallback, "").strip()
        or default
    )


def _has_model(present: list[str], model: str) -> bool:
    return any(name == model or (":" not in model and name == f"{model}:latest") for name in present)


def _run(
    cmd: list[str],
    *,
    cwd: Path = ROOT,
    env: dict[str, str] | None = None,
    capture: bool = False,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        env=env,
        text=True,
        capture_output=capture,
        check=False,
    )


def _terminate_process_group(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            return
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass


def _poll(fn: Callable[[], tuple[bool, str]], *, timeout_s: float = 90.0, interval_s: float = 1.5) -> tuple[bool, str]:
    deadline = time.monotonic() + timeout_s
    last_err = ""
    while time.monotonic() < deadline:
        ok, err = fn()
        if ok:
            return True, ""
        last_err = err
        time.sleep(interval_s)
    return False, last_err


def _record(results: list[StepResult], name: str, fn: Callable[[], tuple[bool, str]]) -> bool:
    print(f"\n==> {name}", flush=True)
    t0 = time.monotonic()
    try:
        ok, detail = fn()
    except Exception as exc:  # noqa: BLE001 - top-level step harness
        ok, detail = False, f"{type(exc).__name__}: {exc}"
    elapsed = time.monotonic() - t0
    results.append(StepResult(name=name, passed=ok, elapsed_s=elapsed, detail=detail))
    badge = "PASS" if ok else "FAIL"
    suffix = f" ({detail})" if detail else ""
    print(f"[{badge}] {name} [{elapsed:.1f}s]{suffix}", flush=True)
    return ok


def main() -> int:
    if shutil.which("docker") is None:
        print("FAIL  docker CLI not found in PATH.", file=sys.stderr)
        return 1

    extra_pytest_args = sys.argv[1:]
    if extra_pytest_args and extra_pytest_args[0] == "--":
        extra_pytest_args = extra_pytest_args[1:]

    repo_env_file = ROOT / "deploy" / ".env"
    has_repo_env = repo_env_file.exists()
    cfg: dict[str, str] = {}

    verify_db = os.environ.get("MATRIX_VERIFY_DB", "matrix_test_c").strip() or "matrix_test_c"
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", verify_db) or verify_db.lower() in RESERVED_DBS:
        print(f"FAIL  invalid or reserved MATRIX_VERIFY_DB '{verify_db}'", file=sys.stderr)
        return 1

    if has_repo_env:
        cfg = _parse_env_file(repo_env_file)
        missing_keys = [
            key
            for key in ("POSTGRES_PASSWORD", "CLICKHOUSE_PASSWORD", "RUSTFS_ACCESS_KEY", "RUSTFS_SECRET_KEY")
            if not cfg.get(key)
        ]
        if missing_keys:
            print(
                f"FAIL  missing required keys in deploy/.env: {', '.join(missing_keys)}",
                file=sys.stderr,
            )
            return 1
        pg_pw = cfg["POSTGRES_PASSWORD"]
        ch_pw = cfg["CLICKHOUSE_PASSWORD"]
        s3_key = cfg["RUSTFS_ACCESS_KEY"]
        s3_secret = cfg["RUSTFS_SECRET_KEY"]
        pg_port = os.environ.get("POSTGRES_PORT") or cfg.get("POSTGRES_PORT") or "5432"
    else:
        pg_pw = secrets.token_urlsafe(16)
        ch_pw = secrets.token_urlsafe(16)
        s3_key = secrets.token_urlsafe(12)
        s3_secret = secrets.token_urlsafe(18)
        pg_port = os.environ.get("POSTGRES_PORT") or "5432"

    if not pg_port.isdigit() or not (1 <= int(pg_port) <= 65535):
        print(f"FAIL  invalid POSTGRES_PORT '{pg_port}'", file=sys.stderr)
        return 1

    chat_model = _resolve_model("MATRIX_LOCAL_CHAT_MODEL", "LOCAL_CHAT_MODEL", DEFAULT_MODELS[0], cfg)
    embed_model = _resolve_model("MATRIX_LOCAL_EMBED_MODEL", "LOCAL_EMBED_MODEL", DEFAULT_MODELS[1], cfg)
    vision_model = _resolve_model("MATRIX_LOCAL_VISION_MODEL", "LOCAL_VISION_MODEL", DEFAULT_MODELS[2], cfg)
    models = [chat_model, embed_model, vision_model]
    # The judge model only belongs to Ollama when the judge provider is empty (local default) or ollama.
    judge_provider = os.environ.get("MATRIX_JUDGE_PROVIDER", "").strip() or cfg.get("MATRIX_JUDGE_PROVIDER", "")
    if judge_provider.strip() in ("", "ollama"):
        models.append(_resolve_model("MATRIX_JUDGE_MODEL", "LOCAL_JUDGE_MODEL", DEFAULT_JUDGE_MODEL, cfg))
    required_models = list(dict.fromkeys(models))
    llm_url = os.environ.get("MATRIX_LOCAL_LLM_URL", "http://127.0.0.1:11434").rstrip("/")
    keep_up = os.environ.get("MATRIX_VERIFY_KEEP_UP") == "1"

    pg_pw_enc = quote(pg_pw, safe="")
    ch_pw_enc = quote(ch_pw, safe="")
    results: list[StepResult] = []
    started_ephemeral_infra = False
    started_ephemeral_ollama = False
    ollama_managed_by_compose = False
    ephemeral_project = "matrix-verify"

    def _on_sigterm(_signum: int, _frame: Any) -> None:
        raise SystemExit(143)

    with tempfile.TemporaryDirectory(prefix="matrix-verify-local-") as tmp_dir_name:
        tmp_dir = Path(tmp_dir_name)
        if has_repo_env:
            env_file = repo_env_file
            infra_project_args: list[str] = []
        else:
            env_file = tmp_dir / "verify.env"
            env_file.write_text(
                "\n".join(
                    [
                        f"POSTGRES_PASSWORD={pg_pw}",
                        f"POSTGRES_PORT={pg_port}",
                        f"CLICKHOUSE_PASSWORD={ch_pw}",
                        "MATRIX_WEB_ORIGIN=http://localhost:3000",
                        "MATRIX_INSECURE_COOKIES=1",
                        f"RUSTFS_ACCESS_KEY={s3_key}",
                        f"RUSTFS_SECRET_KEY={s3_secret}",
                        "MATRIX_LOCAL_MODEL_ENDPOINTS=http://ollama:11434,http://127.0.0.1:11434",
                        "MATRIX_LOCAL_LLM_URL=http://ollama:11434",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            infra_project_args = ["-p", ephemeral_project]

        base_compose = ["docker", "compose", *infra_project_args, "-f", str(COMPOSE_FILE), "--env-file", str(env_file)]
        ollama_compose = ["docker", "compose", "-f", str(COMPOSE_FILE), "--env-file", str(env_file), "--profile", "llm"]
        prev_sigterm = signal.signal(signal.SIGTERM, _on_sigterm)

        try:
            # 1. check_compose.py
            def _check_compose() -> tuple[bool, str]:
                proc = _run([sys.executable, str(ROOT / "scripts" / "check_compose.py")], capture=True)
                return proc.returncode == 0, proc.stdout.strip() or proc.stderr.strip()

            if not _record(results, "check_compose.py", _check_compose):
                return 1

            # 2. Ensure the engine extras are installed (lm-eval, umap, sklearn)
            def _ensure_extras() -> tuple[bool, str]:
                if all(importlib.util.find_spec(m) is not None for m in ("lm_eval", "umap", "sklearn")):
                    return True, "engine extras already installed"
                proc = _run(
                    ["uv", "sync", "--frozen", "--extra", "engines", "--extra", "vectors-engines"], cwd=SERVER_DIR
                )
                return proc.returncode == 0, "synced engine extras" if proc.returncode == 0 else "uv sync failed"

            if not _record(results, "server extras (engines, vectors-engines)", _ensure_extras):
                return 1

            with httpx.Client(trust_env=False) as http:
                # 3. Start Postgres, ClickHouse, RustFS, and Ollama
                def _up_services() -> tuple[bool, str]:
                    nonlocal started_ephemeral_infra, started_ephemeral_ollama, ollama_managed_by_compose
                    if not has_repo_env:
                        _run([*base_compose, "--profile", "dev", "down", "-v"], capture=True)
                        started_ephemeral_infra = True
                    proc = _run([*base_compose, "--profile", "dev", "up", "-d", "postgres", "clickhouse", "rustfs"])
                    if proc.returncode != 0:
                        return False, "docker compose up postgres/clickhouse/rustfs failed"

                    already_up = False
                    try:
                        already_up = http.get(f"{llm_url}/api/tags", timeout=2.0).is_success
                    except httpx.HTTPError:
                        already_up = False

                    if not already_up:
                        oproc = _run([*ollama_compose, "up", "-d", "--wait", "ollama"])
                        if oproc.returncode != 0:
                            return False, "docker compose --profile llm up ollama failed"
                        ollama_managed_by_compose = True
                        started_ephemeral_ollama = True
                    else:
                        check_container = _run([*ollama_compose, "ps", "-q", "ollama"], capture=True)
                        ollama_managed_by_compose = bool(check_container.stdout.strip())
                    return True, "postgres, clickhouse, rustfs, ollama started"

                if not _record(results, "docker compose up (infra + dev + llm)", _up_services):
                    return 1

                # 4. Wait for service health
                pg_admin_url = f"postgresql://matrix:{pg_pw_enc}@127.0.0.1:{pg_port}/postgres"
                ch_url = f"http://default:{ch_pw_enc}@127.0.0.1:8123"
                s3_endpoint = "http://127.0.0.1:9000"

                def _wait_health() -> tuple[bool, str]:
                    def check_pg() -> tuple[bool, str]:
                        try:
                            with psycopg.connect(pg_admin_url, connect_timeout=2) as conn:
                                conn.execute("SELECT 1")
                            return True, ""
                        except (psycopg.Error, OSError) as exc:
                            return False, f"postgres: {exc}"

                    def check_ch() -> tuple[bool, str]:
                        try:
                            r = http.get("http://127.0.0.1:8123/ping", timeout=2.0)
                            if not r.is_success:
                                return False, f"clickhouse ping HTTP {r.status_code}"
                            q = http.post(
                                "http://127.0.0.1:8123/",
                                params={"query": "SELECT 1"},
                                headers={"X-ClickHouse-User": "default", "X-ClickHouse-Key": ch_pw},
                                timeout=2.0,
                            )
                            return q.is_success, "" if q.is_success else f"clickhouse auth HTTP {q.status_code}"
                        except (httpx.HTTPError, OSError) as exc:
                            return False, f"clickhouse: {exc}"

                    s3 = boto3.client(
                        "s3",
                        endpoint_url=s3_endpoint,
                        region_name="us-east-1",
                        aws_access_key_id=s3_key,
                        aws_secret_access_key=s3_secret,
                        config=Config(s3={"addressing_style": "path"}, connect_timeout=2, read_timeout=3),
                    )

                    def check_rustfs() -> tuple[bool, str]:
                        try:
                            s3.list_buckets()
                            return True, ""
                        except (ClientError, BotoCoreError, OSError) as exc:
                            return False, f"rustfs: {exc}"

                    def check_ollama() -> tuple[bool, str]:
                        try:
                            r = http.get(f"{llm_url}/api/tags", timeout=2.0)
                            return r.is_success, "" if r.is_success else f"ollama HTTP {r.status_code}"
                        except (httpx.HTTPError, OSError) as exc:
                            return False, f"ollama: {exc}"

                    try:
                        for label, fn in (
                            ("postgres", check_pg),
                            ("clickhouse", check_ch),
                            ("rustfs", check_rustfs),
                            ("ollama", check_ollama),
                        ):
                            ok, err = _poll(fn, timeout_s=90.0)
                            if not ok:
                                return False, f"{label} unhealthy ({err})"
                        return True, "all 4 services healthy"
                    finally:
                        s3.close()

                if not _record(results, "service health checks", _wait_health):
                    return 1

                # 5. Pull missing Ollama models + sandbox image
                def _ensure_models_and_sandbox_image() -> tuple[bool, str]:
                    tags_resp = http.get(f"{llm_url}/api/tags", timeout=5.0)
                    tags_resp.raise_for_status()
                    present = [m.get("name", "") for m in (tags_resp.json().get("models") or [])]

                    pulled: list[str] = []
                    for model in required_models:
                        if _has_model(present, model):
                            continue
                        print(f"  pulling Ollama model {model}...", flush=True)
                        if ollama_managed_by_compose:
                            p = _run([*ollama_compose, "exec", "-T", "ollama", "ollama", "pull", model])
                            if p.returncode != 0:
                                return False, f"ollama pull {model} failed"
                        else:
                            r = http.post(f"{llm_url}/api/pull", json={"name": model, "stream": False}, timeout=600.0)
                            if not r.is_success:
                                return False, f"ollama /api/pull {model} returned HTTP {r.status_code}"
                            payload = r.json()
                            if isinstance(payload, dict) and payload.get("error"):
                                return False, f"ollama /api/pull {model} failed: {payload['error']}"
                        pulled.append(model)

                    img_check = _run(["docker", "image", "inspect", "python:3.12-slim"], capture=True)
                    if img_check.returncode != 0:
                        print("  pulling python:3.12-slim for Docker sandboxes...", flush=True)
                        p = _run(["docker", "pull", "python:3.12-slim"])
                        if p.returncode != 0:
                            return False, "docker pull python:3.12-slim failed"

                    summary = f"models ready ({', '.join(required_models)})"
                    if pulled:
                        summary += f"; pulled: {', '.join(pulled)}"
                    return True, summary

                if not _record(results, "ollama models & sandbox image", _ensure_models_and_sandbox_image):
                    return 1

                # 6. Smoke test Ollama chat + embedding
                def _smoke_ollama() -> tuple[bool, str]:
                    chat_resp = http.post(
                        f"{llm_url}/v1/chat/completions",
                        json={
                            "model": chat_model,
                            "messages": [{"role": "user", "content": "Reply with one word: ok"}],
                            "max_tokens": 16,
                            "temperature": 0,
                        },
                        timeout=120.0,
                    )
                    if not chat_resp.is_success:
                        return False, f"chat HTTP {chat_resp.status_code}: {chat_resp.text[:200]}"
                    choices = chat_resp.json().get("choices") or []
                    content = ((choices[0].get("message") or {}).get("content") or "").strip() if choices else ""
                    if not content:
                        return False, "empty chat completion from Ollama"

                    emb_resp = http.post(
                        f"{llm_url}/v1/embeddings",
                        json={"model": embed_model, "input": ["MATRIX local verification embedding check"]},
                        timeout=60.0,
                    )
                    if not emb_resp.is_success:
                        return False, f"embeddings HTTP {emb_resp.status_code}: {emb_resp.text[:200]}"
                    data = emb_resp.json().get("data") or []
                    vec = data[0].get("embedding") if data else None
                    if not isinstance(vec, list) or not vec:
                        return False, f"expected non-empty embedding vector, got {type(vec).__name__}"
                    if embed_model.split(":", 1)[0] == "all-minilm" and len(vec) != 384:
                        return False, f"expected 384-dim all-minilm embedding, got {len(vec)}"
                    return True, f"chat='{content[:30]}' embed_dim={len(vec)}"

                if not _record(results, "ollama chat + embedding smoke", _smoke_ollama):
                    return 1

            # 7. Ensure isolated test DB exists
            def _ensure_test_db() -> tuple[bool, str]:
                with psycopg.connect(pg_admin_url, autocommit=True) as conn:
                    exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (verify_db,)).fetchone()
                    if not exists:
                        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(verify_db)))
                return True, f"db={verify_db}"

            if not _record(results, f"isolated postgres db ({verify_db})", _ensure_test_db):
                return 1

            # 8. Run server pytest suite + check_skips --strict-local
            pytest_log = tmp_dir / "pytest.out"

            def _run_server_pytest() -> tuple[bool, str]:
                test_env = {k: v for k, v in os.environ.items() if k not in {
                    "PY_COLORS",
                    "FORCE_COLOR",
                    "NO_COLOR",
                    "CLICOLOR",
                    "CLICOLOR_FORCE",
                    "PYTEST_ADDOPTS",
                }}
                test_env.update(
                    {
                        "MATRIX_TEST_DATABASE_URL": f"postgresql+psycopg://matrix:{pg_pw_enc}@127.0.0.1:{pg_port}/{verify_db}",
                        "MATRIX_TEST_CLICKHOUSE_URL": ch_url,
                        "MATRIX_TEST_S3_ENDPOINT": s3_endpoint,
                        "MATRIX_TEST_S3_ACCESS_KEY": s3_key,
                        "MATRIX_TEST_S3_SECRET_KEY": s3_secret,
                        "MATRIX_LOCAL_MODEL_ENDPOINTS": llm_url,
                        "MATRIX_LOCAL_LLM_URL": llm_url,
                        "MATRIX_LOCAL_CHAT_MODEL": chat_model,
                        "MATRIX_LOCAL_EMBED_MODEL": embed_model,
                        "MATRIX_LOCAL_VISION_MODEL": vision_model,
                    }
                )
                lines: list[str] = []
                cmd = [
                    "uv",
                    "run",
                    "--frozen",
                    "--extra",
                    "engines",
                    "--extra",
                    "vectors-engines",
                    "pytest",
                    *extra_pytest_args,
                    "-q",
                    "-rxXs",
                    "--color=no",
                ]
                with subprocess.Popen(
                    cmd,
                    cwd=str(SERVER_DIR),
                    env=test_env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                    start_new_session=True,
                ) as proc:
                    try:
                        assert proc.stdout is not None
                        for line in proc.stdout:
                            sys.stdout.write(line)
                            sys.stdout.flush()
                            lines.append(line)
                        proc.wait()
                    finally:
                        _terminate_process_group(proc)
                    rc = proc.returncode
                output = "".join(lines)
                pytest_log.write_text(output, encoding="utf-8")
                summary_line = next(
                    (ln.strip() for ln in reversed(output.splitlines()) if "passed" in ln or "failed" in ln),
                    f"exit={rc}",
                )
                has_summary = bool(re.search(r"\b\d+\s+(passed|failed|skipped|errors?)\b", output))
                return rc == 0 and has_summary, summary_line

            pytest_ok = _record(results, "server pytest (PG + ClickHouse + RustFS + Docker + Ollama)", _run_server_pytest)

            def _run_check_skips() -> tuple[bool, str]:
                if not pytest_log.exists():
                    return False, "pytest log missing"
                proc = _run(
                    [sys.executable, str(ROOT / "scripts" / "check_skips.py"), "--strict-local", str(pytest_log)],
                    capture=True,
                )
                detail = " | ".join(proc.stdout.strip().splitlines()[-2:]) if proc.stdout.strip() else proc.stderr.strip()
                return proc.returncode == 0, detail

            skips_ok = _record(results, "check_skips --strict-local", _run_check_skips)

            # 9. Ruff check
            def _run_ruff() -> tuple[bool, str]:
                proc = _run(
                    ["uv", "run", "--frozen", "--extra", "engines", "--extra", "vectors-engines", "ruff", "check", "."],
                    cwd=SERVER_DIR,
                    capture=True,
                )
                return proc.returncode == 0, proc.stdout.strip() or proc.stderr.strip() or "clean"

            ruff_ok = _record(results, "server ruff check", _run_ruff)

            return 0 if (pytest_ok and skips_ok and ruff_ok) else 1
        finally:
            if started_ephemeral_infra and not keep_up:
                print(f"\n==> Cleaning up ephemeral compose project '{ephemeral_project}'", flush=True)
                _run([*base_compose, "--profile", "dev", "down", "-v"], capture=True)
            if started_ephemeral_ollama and not keep_up:
                print("\n==> Stopping ephemeral Ollama container (preserving ollama-data volume)", flush=True)
                _run([*ollama_compose, "stop", "ollama"], capture=True)

            print("\n=== MATRIX Local Verification Summary ===")
            for r in results:
                badge = "PASS" if r.passed else "FAIL"
                info = f" — {r.detail}" if r.detail else ""
                print(f"  [{badge}] {r.name:<58} ({r.elapsed_s:5.1f}s){info}")
            passed_cnt = sum(1 for r in results if r.passed)
            print(f"Total: {passed_cnt}/{len(results)} steps passed")
            signal.signal(signal.SIGTERM, prev_sigterm)


if __name__ == "__main__":
    sys.exit(main())
