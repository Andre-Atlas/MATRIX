"""Ciclo 6 (F1): lease gravado por quem segura o job e o índice de `scores`

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-19 11:30:00

F1 (AND-84) owns 0015 (plan of the ciclo 6). It composes:
- f1_lease (F1): `jobs.lease_expires_at`, written by the worker that holds the job on the claim and on every
  heartbeat (Z1-M3 of the ciclo 4 audit), and `ix_scores_project_name_created` for the `not_evaluated` alert
  (Z1-L1 of the ciclo 5 audit).

Other phases of the ciclo 6 that need schema ship a fragment in `migrations/fragments/` and take the next free
revision after rebasing on main. The fragments are independent of each other; `downgrade()` runs them in reverse
order. A fragment may define `discarded(conn) -> dict[str, int]`: what its downgrade drops, logged with the counts
before anything is dropped.

What `downgrade()` (0015 -> 0014) discards:
- f1_lease: the lease end of running jobs (the 0014 code reads `locked_at`, still written) and the `scores` index.
"""

from __future__ import annotations

import importlib.util
import logging
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from alembic import op

revision: str = "0015"
down_revision: str | Sequence[str] | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FRAGMENTS = ("f1_lease",)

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
                "downgrade 0015 -> 0014 discards: %s", ", ".join(f"{k}={v}" for k, v in discarded.items())
            )
    for fragment in reversed(fragments()):
        fragment.downgrade()
