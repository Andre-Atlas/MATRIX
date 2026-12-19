"""Ciclo 8 (J1): experimento rejulgado com o juiz atual

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-19 16:00:00

J1 (AND-101) owns 0016 (plan of the ciclo 8). It composes:
- j1c8_rejudge (J1): `experiments.rejudged_from_experiment_id`, the experiment whose stored outputs a rejudged
  experiment scores again with the current judge.

Other phases of the ciclo 8 that need schema ship a fragment in `migrations/fragments/` and take the next free
revision after rebasing on main. The fragments are independent of each other; `downgrade()` runs them in reverse
order. A fragment may define `discarded(conn) -> dict[str, int]`: what its downgrade drops, logged with the counts
before anything is dropped.

What `downgrade()` (0016 -> 0015) discards:
- j1c8_rejudge: the link from a rejudged experiment to the one it rejudged (both experiments and their results stay;
  the 0015 code shows the rejudged one as an ordinary finished experiment).
"""

from __future__ import annotations

import importlib.util
import logging
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from alembic import op

revision: str = "0016"
down_revision: str | Sequence[str] | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FRAGMENTS = ("j1c8_rejudge",)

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
                "downgrade 0016 -> 0015 discards: %s", ", ".join(f"{k}={v}" for k, v in discarded.items())
            )
    for fragment in reversed(fragments()):
        fragment.downgrade()
