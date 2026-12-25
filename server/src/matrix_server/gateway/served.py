"""Registry references in the gateway: `matrix/<model>@<alias>` (G1, ciclo 9, AND-114).

A personal app calls the gateway with `model: "matrix/<registered model>@<alias>"` (or `@<version>`).
The gateway resolves it with S1 (`mlops.serving.resolve_served`) to the tag the version is served under
on the local Ollama and calls that tag. Promoting another version to `@champion` changes what the app
calls on the next request, with no code change.

- Only the local provider: a reference never goes to a paid API, and an explicit `provider` other than
  `ollama` is refused.
- No fallback: a missing model, alias or version is 404, a version that is not served is 409.
- The binding is the authorization: the served tag does not need to be in `MATRIX_GATEWAY_LOCAL_MODELS`
  (a project member bound it after the server checked it exists on the local Ollama), but it is checked
  again here (name shape, never an Ollama `*-cloud` model).
- The tag must still hold the weights the version was bound to: its digest on the local Ollama is compared
  on every resolution that is not cached, and a tag recreated since (or gone) is 409, never answered as the
  old version (Z1, ciclo 9).
- Resolutions are cached for a short time per project (`MATRIX_GATEWAY_SERVED_REF_CACHE_SECONDS`,
  default 2 s, 0 turns the cache off). Any change to an alias, a serving binding or a model of the
  project empties that project's entries, right away and again when the change commits; a resolution
  read before the change is never stored after it (generation check). The API runs one process, so the
  next request sees the change; with several processes the TTL bounds how long another one may lag.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable

from sqlalchemy import event
from sqlalchemy.orm import Session

from matrix_server.mlops.serving import (
    ServedTarget,
    ServingError,
    check_served_weights,
    parse_ref,
    resolve_served,
    validate_serving_model,
)

SERVED_REF_PREFIX = "matrix/"
DEFAULT_CACHE_SECONDS = 2.0
_MAX_ENTRIES = 1024
_PENDING_KEY = "matrix_served_ref_invalidations"


def is_served_ref(model: str | None) -> bool:
    """Any name under `matrix/`, in any case, is a registry reference (a malformed one is refused, never sent
    elsewhere: `Matrix/x@champion` must not reach a paid provider as an unknown model name)."""
    return bool(model) and model[: len(SERVED_REF_PREFIX)].lower() == SERVED_REF_PREFIX  # type: ignore[index]


def _cache_seconds() -> float:
    from matrix_server.gateway.local_catalog import GatewayLocalSettings

    try:
        value = float(GatewayLocalSettings().served_ref_cache_seconds)
    except (TypeError, ValueError):
        return DEFAULT_CACHE_SECONDS
    return max(0.0, min(value, 60.0))


class ServedRefCache:
    """Short in-process cache of `(project, ref) -> ServedTarget`, emptied per project on change."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: OrderedDict[tuple[str, str], tuple[float, ServedTarget]] = OrderedDict()
        self._generations: dict[str, int] = {}

    def generation(self, project_id: str) -> int:
        with self._lock:
            return self._generations.get(project_id, 0)

    def get(self, project_id: str, key: str) -> ServedTarget | None:
        with self._lock:
            hit = self._entries.get((project_id, key))
            if hit is None:
                return None
            expires_at, target = hit
            if self._clock() >= expires_at:
                self._entries.pop((project_id, key), None)
                return None
            self._entries.move_to_end((project_id, key))
            return target

    def put(self, project_id: str, key: str, target: ServedTarget, generation: int, ttl: float) -> None:
        """Store unless the project changed since `generation` was read (the value may be stale)."""
        if ttl <= 0:
            return
        with self._lock:
            if self._generations.get(project_id, 0) != generation:
                return
            self._entries[(project_id, key)] = (self._clock() + ttl, target)
            self._entries.move_to_end((project_id, key))
            while len(self._entries) > _MAX_ENTRIES:
                self._entries.popitem(last=False)

    def invalidate(self, project_id: str) -> None:
        with self._lock:
            self._generations[project_id] = self._generations.get(project_id, 0) + 1
            for k in [k for k in self._entries if k[0] == project_id]:
                del self._entries[k]

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._generations.clear()


served_ref_cache = ServedRefCache()


def invalidate_served_refs(db: Session, project_id: str) -> None:
    """Call where an alias, a serving binding or a model of `project_id` changes: empties the project's
    cached resolutions now and again once `db` commits (or rolls back)."""
    served_ref_cache.invalidate(project_id)
    db.info.setdefault(_PENDING_KEY, set()).add(project_id)


@event.listens_for(Session, "after_commit")
def _invalidate_after_commit(session: Session) -> None:
    for project_id in session.info.pop(_PENDING_KEY, ()):
        served_ref_cache.invalidate(project_id)


@event.listens_for(Session, "after_rollback")
def _invalidate_after_rollback(session: Session) -> None:
    for project_id in session.info.pop(_PENDING_KEY, ()):
        served_ref_cache.invalidate(project_id)


def resolve_served_ref(session_factory: Callable[[], Session], project_id: str, model: str) -> ServedTarget:
    """`matrix/<name>@<alias>` -> the served target in `project_id`, or `ServingError`.

    Codes: `invalid` (malformed reference), `not_found` (model, alias or version missing in this project),
    `not_served` (the version has no binding, or its binding is not a local model this gateway may call),
    `changed` (the tag does not hold the weights the version was bound to any more).
    """
    name, target = parse_ref(model[len(SERVED_REF_PREFIX) :])
    key = f"{name}@{target.lower()}"
    cached = served_ref_cache.get(project_id, key)
    if cached is not None:
        return cached
    generation = served_ref_cache.generation(project_id)
    with session_factory() as db:
        resolved = resolve_served(db, project_id, f"{name}@{target}")
    try:
        validate_serving_model(resolved.provider, resolved.model)
    except ServingError as exc:
        raise ServingError(
            "not_served", f"version {resolved.version} of '{resolved.model_name}' is not bound to a local model"
        ) from exc
    check_served_weights(resolved.model, resolved.digest, project_id=project_id)
    served_ref_cache.put(project_id, key, resolved, generation, _cache_seconds())
    return resolved


def served_info(model: str, target: ServedTarget) -> dict[str, object]:
    """What the gateway reports about the version it called (`x_matrix.served`)."""
    return {"ref": model, **target.as_dict()}


__all__ = [
    "SERVED_REF_PREFIX",
    "ServedRefCache",
    "invalidate_served_refs",
    "is_served_ref",
    "resolve_served_ref",
    "served_info",
    "served_ref_cache",
]
