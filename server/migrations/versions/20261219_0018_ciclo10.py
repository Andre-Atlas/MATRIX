"""Ciclo 10 (C1): comparação cega par a par

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-19 21:00:00

C1 (AND-121) owns 0018 (plan of the ciclo 10). It composes:
- c1_blind_comparisons (C1): `blind_comparisons`, `blind_comparison_pairs`, `blind_comparison_votes`.

Other phases of the ciclo 10 that need schema ship a fragment in `migrations/fragments/` and take the next free
revision after rebasing on main. The fragments are independent of each other; `downgrade()` runs them in reverse
order. A fragment may define `discarded(conn) -> dict[str, int]`: what its downgrade drops, logged with the counts
before anything is dropped.

What `downgrade()` (0018 -> 0017) discards:
- c1_blind_comparisons: every blind comparison with its pairs and votes (the experiments they compared stay; the
  0017 code has no notion of a blind comparison).
"""

from __future__ import annotations

import importlib.util
import logging
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from alembic import op

revision: str = "0018"
down_revision: str | Sequence[str] | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FRAGMENTS = ("c1_blind_comparisons",)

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
                "downgrade 0018 -> 0017 discards: %s", ", ".join(f"{k}={v}" for k, v in discarded.items())
            )
    for fragment in reversed(fragments()):
        fragment.downgrade()
