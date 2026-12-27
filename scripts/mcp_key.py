#!/usr/bin/env python3
"""Cria a chave de API do MCP do MATRIX e a guarda num arquivo que só o dono lê (docs/mcp.md, ADR-023).

Fala só com o `docker compose` desta máquina. A chave não aparece na tela, no histórico do terminal nem na configuração
dos programas de IA: vai direto da resposta do contêiner para `~/.config/matrix/mcp.key` (0600). Rodar de novo troca a
chave: a nova entra no arquivo e a anterior, a que estava nele, é revogada.

Só a biblioteca padrão: roda com o `python3` do sistema.
"""

from __future__ import annotations

import argparse
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

KEY = re.compile(r"^api_key: (mx_[0-9a-f]+_[A-Za-z0-9_-]+)$", re.MULTILINE)
PREFIX = re.compile(r"^mx_([0-9a-f]+)_")


class KeyScriptError(RuntimeError):
    pass


def admin(compose: list[str], *args: str) -> str:
    """`matrix-admin` dentro do contêiner da API. O erro nunca repete a saída padrão, que pode ter a chave."""
    try:
        result = subprocess.run(
            [*compose, "exec", "-T", "api", "matrix-admin", *args], capture_output=True, text=True, timeout=120
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise KeyScriptError(f"não consegui falar com o docker compose ({type(exc).__name__})") from exc
    if result.returncode != 0:
        lines = result.stderr.strip().splitlines()
        reason = lines[-1][:300] if lines else ""
        if "invalid choice" in reason or "unrecognized arguments" in reason:
            reason = "a imagem da API é antiga: rode `make start BUILD=1` e tente de novo"
        elif "not running" in reason:
            reason = "o MATRIX está desligado: rode `make start` e tente de novo"
        raise KeyScriptError(reason or f"matrix-admin saiu com o código {result.returncode}")
    return result.stdout


def save(path: Path, key: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(dir=str(path.parent), prefix=".mcp.key.")  # mkstemp cria com 0600
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(key + "\n")
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink()
        raise


def previous_prefix(path: Path) -> str | None:
    try:
        match = PREFIX.match(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return None
    return match.group(1) if match else None


def choose_project(compose: list[str], wanted: str) -> str:
    if wanted:
        return wanted
    names = [line.split("\t", 1)[1] for line in admin(compose, "list-projects").splitlines() if "\t" in line]
    if len(names) == 1:
        return names[0]
    if not names:
        raise KeyScriptError("o MATRIX ainda não tem projeto: crie um na web")
    options = "\n".join(f"  make mcp-key PROJECT={shlex.quote(n)}" for n in names)
    raise KeyScriptError(f"há mais de um projeto; escolha qual o MCP vai ver:\n{options}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Cria a chave de API do MCP do MATRIX.")
    parser.add_argument("--compose", default="docker compose -f deploy/compose.yaml")
    parser.add_argument("--project", default="", help="nome ou id do projeto (dispensável quando só há um)")
    parser.add_argument("--write", action="store_true", help="a chave também pode criar coisas")
    parser.add_argument("--file", default=os.environ.get("MATRIX_API_KEY_FILE") or "~/.config/matrix/mcp.key")
    args = parser.parse_args(argv)
    path = Path(args.file).expanduser()
    compose = shlex.split(args.compose)
    try:
        project = choose_project(compose, args.project)
        old = previous_prefix(path)
        scopes = "read,write" if args.write else "read"
        found = KEY.search(admin(compose, "create-key", project, "--name", "MCP", "--scopes", scopes))
        if found is None:
            raise KeyScriptError("o MATRIX não devolveu a chave")
        save(path, found.group(1))
        if old is not None:
            try:
                admin(compose, "revoke-key", old)
            except KeyScriptError:
                print(f"mcp-key: aviso: não revoguei a chave anterior ({old}); revogue na web", file=sys.stderr)
    except KeyScriptError as exc:
        print(f"mcp-key: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"mcp-key: não consegui gravar {path} ({exc.strerror})", file=sys.stderr)
        return 1
    can = "lê e cria" if args.write else "só lê"
    print(f"mcp-key: chave do projeto {project} guardada em {path} ({can}). Agora: make mcp-connect")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
