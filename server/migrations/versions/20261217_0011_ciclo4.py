"""Ciclo 4: dados antigos de benchmark, índice de prefixo dos data-sets e os fragmentos das outras tarefas

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-17 18:00:00

Composes the cycle 4 fragments (`migrations/fragments/`, kept as the source, like 0009's and 0010's):
- r4_data (R4, AND-62): old `http`/`vllm` benchmark rows marked `simulated` (F-11) and
  `ix_data_set_files_version_path_pattern` for the file listing's prefix filter (R-6)
- e2_judge_provenance (E2, AND-57): `scores.judge_kind`, `judge_model`, `simulated` and the table
  `online_eval_not_evaluated` (with its index on `online_eval_id`). Its data backfill is revision 0012,
  in its own transaction.

The fragments are independent of each other; `downgrade()` runs them in reverse order. A fragment may
define `discarded(conn) -> dict[str, int]`: the rows (or non-empty values) its downgrade drops, logged
with their counts before anything is dropped.

What `downgrade()` (0011 -> 0010) discards:
- r4_data: only the index. The F-11 fix is not undone (it removed a claim no model evaluation backed).
- e2_judge_provenance: the judge provenance of every score and the record of the online-eval spans the
  judge could not score (counted by its `discarded()`).
"""

from __future__ import annotations

import importlib.util
import logging
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from alembic import op

revision: str = "0011"
down_revision: str | Sequence[str] | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FRAGMENTS = (
    "r4_data",
    "e2_judge_provenance",
)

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
                "downgrade 0011 -> 0010 discards: %s", ", ".join(f"{k}={v}" for k, v in discarded.items())
            )
    for fragment in reversed(fragments()):
        fragment.downgrade()
