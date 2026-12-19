"""Worker liveness (audit P-5): the worker touches a file while every slot is alive and the database
answers; the compose healthcheck runs `python -m matrix_server.workers.health` and fails when the file
is missing or stale. A slot or the database gone silent stops the touching, so the container turns
unhealthy instead of staying green while it does nothing."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

DEFAULT_HEALTH_FILE = "/tmp/matrix-worker.alive"  # per-container file, not shared
DEFAULT_MAX_AGE_SECONDS = 60.0


def touch(path: Path | str) -> None:
    Path(path).touch()


def is_alive(path: Path | str, max_age: float = DEFAULT_MAX_AGE_SECONDS) -> bool:
    try:
        return time.time() - Path(path).stat().st_mtime <= max_age
    except OSError:
        return False


def main() -> None:
    path = os.environ.get("MATRIX_WORKER_HEALTH_FILE", DEFAULT_HEALTH_FILE)
    try:
        max_age = float(os.environ.get("MATRIX_WORKER_HEALTH_MAX_AGE", DEFAULT_MAX_AGE_SECONDS))
    except ValueError:
        max_age = DEFAULT_MAX_AGE_SECONDS
    sys.exit(0 if is_alive(path, max_age) else 1)


if __name__ == "__main__":
    main()
