"""Short-lived, per-project cache of the vector routes' results (audit S-4).

`/vectors/projection` and `/vectors/drift` embed texts and cluster them: seconds of CPU and a busy model
server for what a read-only role may call in a loop. A computed result is reused for `ttl` seconds.

Tenancy: the project id is the first element of every key and `get` re-checks it, so one project never
reads another's entry. In-process (one per API process, hung on `app.state`, so apps and tests do not
share it); entries are bounded globally and per project.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from typing import Any

MAX_ENTRIES = 256
MAX_ENTRIES_PER_PROJECT = 16


class VectorResponseCache:
    def __init__(self, max_entries: int = MAX_ENTRIES, per_project: int = MAX_ENTRIES_PER_PROJECT) -> None:
        self._entries: OrderedDict[tuple, tuple[float, Any]] = OrderedDict()
        self._lock = threading.Lock()
        self._max = max_entries
        self._per_project = per_project

    @staticmethod
    def key(project_id: str, route: str, *params: Any) -> tuple:
        return (project_id, route, *params)

    def get(self, key: tuple, ttl: float) -> Any | None:
        if ttl <= 0:
            return None
        now = time.monotonic()
        with self._lock:
            hit = self._entries.get(key)
            if hit is None:
                return None
            expires, value = hit
            if expires <= now:
                del self._entries[key]
                return None
            return value

    def set(self, key: tuple, value: Any, ttl: float) -> None:
        if ttl <= 0:
            return
        now = time.monotonic()
        project_id = key[0]
        with self._lock:
            self._entries.pop(key, None)
            self._entries[key] = (now + ttl, value)
            mine = [k for k in self._entries if k[0] == project_id]
            for old in mine[: max(0, len(mine) - self._per_project)]:
                del self._entries[old]
            while len(self._entries) > self._max:
                self._entries.popitem(last=False)

    def clear(self, project_id: str | None = None) -> None:
        with self._lock:
            if project_id is None:
                self._entries.clear()
            else:
                for k in [k for k in self._entries if k[0] == project_id]:
                    del self._entries[k]
