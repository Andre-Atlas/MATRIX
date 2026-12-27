#!/usr/bin/env python3
"""Uma operação por vez na stack local: ligar, desligar, fazer backup ou restaurar.

    python3 scripts/stack_lock.py COMANDO...   # espera a vez, roda o comando e sai com o código dele

O backup para `api` e `worker` e os liga de novo no fim. Sem esta trava, um `make stop` no meio dele deixaria o MATRIX
ligado depois de dizer que desligou. A trava é um `flock` em `backups/.lock`: some sozinha se o processo morrer.
"""

from __future__ import annotations

import contextlib
import fcntl
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

LOCK = Path(__file__).resolve().parents[1] / "backups" / ".lock"
MAX_WAIT_SECONDS = 1800


class Busy(RuntimeError):
    """Outra operação está com a stack."""


@contextlib.contextmanager
def hold(wait: float = MAX_WAIT_SECONDS, path: Path | None = None) -> Iterator[None]:
    path = path or LOCK
    path.parent.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        limit = time.monotonic() + wait
        told = False
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= limit:
                    raise Busy("outro backup, make start ou make stop ainda está rodando") from None
            if not told:
                print("Um backup, make start ou make stop está em andamento; espero ele terminar.", flush=True)
                told = True
            time.sleep(0.2)
        yield
    finally:
        os.close(fd)


def main(argv: list[str]) -> int:
    if not argv:
        print("Use: python3 scripts/stack_lock.py COMANDO...", file=sys.stderr)
        return 2
    try:
        with hold():
            return subprocess.run(argv, check=False).returncode
    except Busy as exc:
        print(f"ERRO: {exc}. Tente de novo daqui a pouco.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
