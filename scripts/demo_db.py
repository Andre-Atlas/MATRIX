#!/usr/bin/env python3
"""Banco do `make demo` (auditoria P-14): garante o banco `matrix_demo` no PostgreSQL do compose e imprime
a URL SQLAlchemy dele. A senha vem de `MATRIX_DEMO_DATABASE_URL` (URL completa, nada é criado) ou de
`POSTGRES_PASSWORD` (ambiente ou `deploy/.env`, a mesma do compose). Sem ela, falha dizendo o que falta.
`--clickhouse` imprime a URL do ClickHouse do compose (usuário `default`, senha de `CLICKHOUSE_PASSWORD`),
ou `MATRIX_CLICKHOUSE_URL` se já definida."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
DEMO_DB = "matrix_demo"


def read_env_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            out[key.strip()] = value.strip().strip("'\"")
    return out


def demo_urls(password: str, host: str = "localhost", port: str = "5432") -> tuple[str, str]:
    """(admin URL do banco `matrix`, URL do banco `matrix_demo`)."""
    base = f"postgresql+psycopg://matrix:{quote(password, safe='')}@{host}:{port}"
    return f"{base}/matrix", f"{base}/{DEMO_DB}"


def clickhouse_url(password: str, host: str = "localhost", port: str = "8123") -> str:
    """URL HTTP do ClickHouse do compose, como `MATRIX_CLICKHOUSE_URL` da api (usuário `default`)."""
    return f"http://default:{quote(password, safe='')}@{host}:{port}"


def _clickhouse_main() -> int:
    explicit = os.environ.get("MATRIX_CLICKHOUSE_URL")
    if explicit:
        print(explicit)
        return 0
    env = read_env_file(ROOT / "deploy" / ".env")
    password = os.environ.get("CLICKHOUSE_PASSWORD") or env.get("CLICKHOUSE_PASSWORD", "")
    if not password:
        print(
            "error: defina CLICKHOUSE_PASSWORD (a do compose, em deploy/.env) ou MATRIX_CLICKHOUSE_URL",
            file=sys.stderr,
        )
        return 1
    print(clickhouse_url(password))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if "--clickhouse" in args:
        return _clickhouse_main()
    explicit = os.environ.get("MATRIX_DEMO_DATABASE_URL")
    if explicit:
        print(explicit)
        return 0
    env = read_env_file(ROOT / "deploy" / ".env")
    password = os.environ.get("POSTGRES_PASSWORD") or env.get("POSTGRES_PASSWORD", "")
    if not password:
        print(
            "error: defina POSTGRES_PASSWORD (a do compose, em deploy/.env) ou MATRIX_DEMO_DATABASE_URL",
            file=sys.stderr,
        )
        return 1
    port = os.environ.get("POSTGRES_PORT") or env.get("POSTGRES_PORT") or "5432"
    admin_url, demo_url = demo_urls(password, port=port)
    import psycopg
    from sqlalchemy.engine import make_url

    info = make_url(admin_url)
    with psycopg.connect(
        host=info.host, port=info.port, user=info.username, password=info.password, dbname=info.database,
        autocommit=True,
    ) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (DEMO_DB,)).fetchone()
        if not exists:
            conn.execute(f'CREATE DATABASE "{DEMO_DB}"')
    print(demo_url)
    return 0


if __name__ == "__main__":
    sys.exit(main())
