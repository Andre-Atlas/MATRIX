#!/usr/bin/env python3
"""Turn on the application role `matrix_app` on `make up` (R1 do Ciclo 7, resíduo da B1).

Sem `POSTGRES_APP_PASSWORD`, a API e o worker conectam como `matrix`, o superusuário do contêiner. Este
script roda antes do `docker compose up` do `make up`:

- linha ausente no `deploy/.env` (instalação de antes da B1): gera uma senha aleatória (48 caracteres hex,
  seguros em URL) e acrescenta a linha. O serviço `migrate` cria a role no mesmo `up`, no volume que já existe;
- linha presente e vazia: escolha explícita de quem editou o arquivo; nada muda, só um aviso claro;
- linha com valor, ou a variável no ambiente (que o compose usa no lugar do arquivo): nada a fazer.

A senha nunca é impressa. O arquivo mantém as permissões e as outras linhas.

Uso: python3 scripts/ensure_app_password.py [deploy/.env]
"""

from __future__ import annotations

import os
import re
import secrets
import sys
from pathlib import Path

VAR = "POSTGRES_APP_PASSWORD"
_LINE = re.compile(rf"^\s*(?:export\s+)?{VAR}\s*=(.*)$")


def _value(raw: str) -> str:
    value = raw.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        value = value[1:-1]
    return value.strip()


def ensure(path: Path, environ: dict[str, str]) -> str:
    """`generated`, `empty`, `set` or `environment`; writes the file only for `generated`."""
    if environ.get(VAR, "").strip():
        return "environment"
    text = path.read_text(encoding="utf-8")
    found = [_value(m.group(1)) for line in text.splitlines() if (m := _LINE.match(line))]
    if found:
        return "set" if found[-1] else "empty"
    password = secrets.token_hex(24)
    addition = (
        "# Gerada pelo `make up` (R1 do Ciclo 7): senha da role `matrix_app`, com que a API e o worker conectam\n"
        f"# sem superusuário. Para trocar, edite e rode `make up` de novo.\n{VAR}={password}\n"
    )
    separator = "" if not text or text.endswith("\n") else "\n"
    mode = path.stat().st_mode & 0o777
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text + separator + addition)
    os.chmod(tmp, mode)
    os.replace(tmp, path)
    return "generated"


def main(argv: list[str]) -> int:
    path = Path(argv[1] if len(argv) > 1 else "deploy/.env")
    if not path.is_file():
        print(f"{path} não existe. Rode: cp deploy/.env.example deploy/.env (e troque change-me)", file=sys.stderr)
        return 1
    status = ensure(path, dict(os.environ))
    if status == "generated":
        print(
            f"{VAR} não estava em {path}: gerei uma senha aleatória e acrescentei a linha. A API e o worker "
            "passam a conectar como `matrix_app`, sem superusuário (o serviço `migrate` cria a role neste `up`)."
        )
    elif status == "empty":
        print(
            f"AVISO: {VAR} está vazia em {path}: a API e o worker conectam como `matrix`, o superusuário. Para "
            f"usar a role `matrix_app`, apague a linha (o `make up` gera a senha) ou ponha uma senha nela.",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
