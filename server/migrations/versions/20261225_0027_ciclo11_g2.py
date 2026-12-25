"""Ciclo 11 (G2): modo de cache das chaves virtuais do gateway

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-24 12:00:00

G2 of the ciclo 11 (AND-138) takes 0027, the next free revision after 0026. It composes:
- g2c11_cache_mode (G2): `gateway_virtual_keys.cache_mode`.

What `downgrade()` (0027 -> 0026) discards:
- g2c11_cache_mode: the cache mode of every key that was not the default (the keys stay).
"""

from __future__ import annotations

import importlib.util
import logging
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from alembic import op

revision: str = "0027"
down_revision: str | Sequence[str] | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FRAGMENTS = ("g2c11_cache_mode",)

log = logging.getLogger("alembic.runtime.migration")


def _load_fragment(name: str) -> ModuleType:
    path = Path(__file__).resolve().parents[1] / "fragments" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"matrix_migration_fragment_{name}", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load migration fragment: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fragments() -> list[ModuleType]:
    return [_load_fragment(name) for name in _FRAGMENTS]


def discarded_by_downgrade(conn) -> dict[str, int]:
    """Rows (or non-empty values) the downgrade drops, by what they are. Read before dropping."""
    out: dict[str, int] = {}
    for fragment in fragments():
        counter = getattr(fragment, "discarded", None)
        if counter is not None:
            out.update(counter(conn))
    return out


def upgrade() -> None:
    for fragment in fragments():
        fragment.upgrade()


def downgrade() -> None:
    if not op.get_context().as_sql:
        discarded = {k: v for k, v in discarded_by_downgrade(op.get_bind()).items() if v}
        if discarded:
            log.warning(
                "downgrade 0027 -> 0026 discards: %s", ", ".join(f"{k}={v}" for k, v in discarded.items())
            )
    for fragment in reversed(fragments()):
        fragment.downgrade()
