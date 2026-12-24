"""Ciclo 11 (G1): rotas A/B do gateway

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-24 09:00:00

G1 (AND-137) takes 0022, the next free revision after the 0021 of the ciclo 10. It composes:
- g1_ab_routes (G1): `gateway_routes`, and the route, arm, trace and TTFT of each row of `gateway_requests`.

Other phases that need schema ship a fragment in `migrations/fragments/` and take the next free revision after
rebasing on main. A fragment may define `discarded(conn) -> dict[str, int]`: what its downgrade drops, logged with the
counts before anything is dropped.

What `downgrade()` (0022 -> 0021) discards:
- g1_ab_routes: every A/B route, and which arm took each logged call (the rows of the request log stay).
"""

from __future__ import annotations

import importlib.util
import logging
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from alembic import op

revision: str = "0022"
down_revision: str | Sequence[str] | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FRAGMENTS = ("g1_ab_routes",)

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
                "downgrade 0022 -> 0021 discards: %s", ", ".join(f"{k}={v}" for k, v in discarded.items())
            )
    for fragment in reversed(fragments()):
        fragment.downgrade()
