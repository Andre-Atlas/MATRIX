"""C1 migration fragment (ciclo 10, AND-121): blind pairwise comparison of two experiment variants.

Assembled into revision 0018 (`versions/20261219_0018_ciclo10.py`). Requires revision 0017.

Purely additive, three new tables:
- `blind_comparisons`: one comparison (two experiment variants on the same dataset), its status and counts.
  Plain references to the experiments and the dataset (no FK): the pairs keep their own copy of the outputs.
- `blind_comparison_pairs`: one row per item, with the voting order (`position`), the side shown as X
  (`x_side`, server-only until the comparison is done) and copies of the two outputs and of the item.
- `blind_comparison_votes`: one vote per (comparison, item, evaluator).

Pairs and votes cascade from their comparison. Every table has `project_id`, so `projects.delete_project`
sweeps them. `downgrade()` drops the three tables and everything in them; `discarded()` counts them first.

Locks on PostgreSQL: `CREATE TABLE` of new tables takes no lock on existing ones.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

COMPARISONS = "blind_comparisons"
PAIRS = "blind_comparison_pairs"
VOTES = "blind_comparison_votes"
TABLES = (COMPARISONS, PAIRS, VOTES)
INDEX = "ix_blind_comparisons_project_created"
VOTES_INDEX = "ix_blind_comparison_votes_comparison_evaluator"  # "my votes" in `next` and the progress


def discarded(conn: sa.Connection) -> dict[str, int]:
    """What `downgrade()` drops: every comparison, pair and vote."""
    return {t: int(conn.execute(sa.text(f"SELECT count(*) FROM {t}")).scalar_one()) for t in TABLES}


def upgrade() -> None:
    op.create_table(
        COMPARISONS,
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("dataset_id", sa.String(length=32), nullable=False),
        sa.Column("experiment_a_id", sa.String(length=32), nullable=False),
        sa.Column("variant_a", sa.String(length=100), nullable=False),
        sa.Column("experiment_b_id", sa.String(length=32), nullable=False),
        sa.Column("variant_b", sa.String(length=100), nullable=False),
        sa.Column("votes_per_item", sa.Integer(), nullable=False),
        sa.Column("pair_count", sa.Integer(), nullable=False),
        sa.Column("skipped_count", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_by", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(INDEX, COMPARISONS, ["project_id", "created_at"])
    op.create_table(
        PAIRS,
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("comparison_id", sa.String(length=32), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("item_id", sa.String(length=32), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("x_side", sa.String(length=1), nullable=False),
        sa.Column("output_a", sa.Text(), nullable=False),
        sa.Column("output_b", sa.Text(), nullable=False),
        sa.Column("input", sa.JSON(), nullable=False),
        sa.Column("context", sa.JSON(), nullable=False),
        sa.Column("expected_output", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["comparison_id"], [f"{COMPARISONS}.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("comparison_id", "item_id", name="uq_blind_comparison_pairs_item"),
        sa.UniqueConstraint("comparison_id", "position", name="uq_blind_comparison_pairs_position"),
    )
    op.create_table(
        VOTES,
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("comparison_id", sa.String(length=32), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("item_id", sa.String(length=32), nullable=False),
        sa.Column("evaluator", sa.String(length=200), nullable=False),
        sa.Column("choice", sa.String(length=8), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["comparison_id"], [f"{COMPARISONS}.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("comparison_id", "item_id", "evaluator", name="uq_blind_comparison_votes_evaluator"),
    )
    op.create_index(VOTES_INDEX, VOTES, ["comparison_id", "evaluator"])


def downgrade() -> None:
    op.drop_index(VOTES_INDEX, table_name=VOTES)
    op.drop_table(VOTES)
    op.drop_table(PAIRS)
    op.drop_index(INDEX, table_name=COMPARISONS)
    op.drop_table(COMPARISONS)
