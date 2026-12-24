"""Ciclo 10 (N2): conversas e chamadas de ferramenta nos itens de dataset e nos resultados de experimento

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-24 05:00:00

N2 (AND-119) takes 0021, the next free revision after the D1 of the ciclo 10 (0020). It composes:
- n2_agent_metrics (N2): `conversation` and `expected_tool_calls` on `dataset_items` and `dataset_commit_items`, and
  `experiment_results.tool_calls`.

Other phases of the ciclo 10 that need schema ship a fragment in `migrations/fragments/` and take the next free
revision after rebasing on main. The fragments are independent of each other; `downgrade()` runs them in reverse
order. A fragment may define `discarded(conn) -> dict[str, int]`: what its downgrade drops, logged with the counts
before anything is dropped.

What `downgrade()` (0021 -> 0020) discards:
- n2_agent_metrics: the recorded conversations, expected tool calls and tool calls made (the items and results stay).
  Commits keep their `content_hash`, so after a new upgrade the next commit shows those items as modified.
"""

from __future__ import annotations

import importlib.util
import logging
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from alembic import op

revision: str = "0021"
down_revision: str | Sequence[str] | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FRAGMENTS = ("n2_agent_metrics",)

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
                "downgrade 0021 -> 0020 discards: %s", ", ".join(f"{k}={v}" for k, v in discarded.items())
            )
    for fragment in reversed(fragments()):
        fragment.downgrade()
