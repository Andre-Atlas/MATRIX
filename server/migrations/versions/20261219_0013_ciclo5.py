"""Ciclo 5: contadores das avaliações online, índices de jobs e o P-11

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-19 05:00:00

D1 (AND-78) owns this revision. It composes the cycle 5 fragments (`migrations/fragments/`, kept as the source,
like 0009's to 0011's):
- d1_performance (D1): table `online_eval_stats` with its backfill (`GET /online-evals` reads it instead of
  grouping every online score), `jobs` indexes for the claim (R-9), the per-project "least recently served"
  lookup and the retention purge (`ix_jobs_project_id` is replaced by `ix_jobs_project_locked_at`), and the P-11
  data fix on old safety scans.

Cycle 5 keeps one revision, this one (the ruling J1 records in ADR-019): another cycle 5 task that changes the
schema adds its fragment to `_FRAGMENTS` instead of opening a revision. A database that already applied this
revision with fewer fragments goes `alembic downgrade 0012 && alembic upgrade head` (dev and test databases
only; nothing of cycle 5 is in production). The fragments are independent of each other; `downgrade()` runs
them in reverse order. A fragment may define `discarded(conn) -> dict[str,
int]`: what its downgrade drops, logged with the counts before anything is dropped.

What `downgrade()` (0013 -> 0012) discards:
- d1_performance: the counts (derived from `scores` and `online_eval_not_evaluated`; an upgrade rebuilds them)
  and the four new indexes (`ix_jobs_project_id` comes back). The P-11 messages stay.
"""

from __future__ import annotations

import importlib.util
import logging
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from alembic import op

revision: str = "0013"
down_revision: str | Sequence[str] | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FRAGMENTS = ("d1_performance",)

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
                "downgrade 0013 -> 0012 discards: %s", ", ".join(f"{k}={v}" for k, v in discarded.items())
            )
    for fragment in reversed(fragments()):
        fragment.downgrade()
