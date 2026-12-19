"""Ciclo 4: backfill da proveniência do juiz em `scores`, numa transação própria

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-17 19:00:00

Runs `e2_judge_provenance.backfill()`: the heuristic online scores written before E2 get
`judge_kind='heuristic'`, `simulated=true`. Idempotent. It scans all of `scores`, so it is a revision of its
own: `env.py` sets `transaction_per_migration=True`, and on PostgreSQL 0011 has committed (releasing the
ACCESS EXCLUSIVE lock its `ADD COLUMN`s took) before this scan starts; here only the updated rows are
locked.

`downgrade()` does nothing: the columns it filled are dropped by 0011's downgrade.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Sequence
from pathlib import Path

revision: str = "0012"
down_revision: str | Sequence[str] | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _fragment():
    path = Path(__file__).resolve().parents[1] / "fragments" / "e2_judge_provenance.py"
    spec = importlib.util.spec_from_file_location("matrix_migration_fragment_e2_judge_provenance", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load migration fragment: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def upgrade() -> None:
    _fragment().backfill()


def downgrade() -> None:
    pass
