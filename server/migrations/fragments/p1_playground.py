"""P1 migration fragment (ciclo 10, AND-122): side-by-side playground runs.

Assembled into revision 0022 (`versions/20261224_0022_ciclo10_p1.py`). Requires revision 0021.

Purely additive, one new table:
- `playground_runs`: one run of the same request on up to four local models (the messages sent, the variables,
  the parameters and one result per model). The source span is a plain reference (`source_trace_id`,
  `source_span_id`; spans live in the span store), and so is the prompt (`prompt_name`, `prompt_version`).

The table has `project_id`, so `projects.delete_project` sweeps it. `downgrade()` drops it and every run in it;
`discarded()` counts them first. Dataset items saved from a run stay (they keep their span reference and a
`playground_run_id` in their metadata).

Locks on PostgreSQL: `CREATE TABLE` of a new table takes no lock on existing ones.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

RUNS = "playground_runs"
CREATED_INDEX = "ix_playground_runs_project_created"
SPAN_INDEX = "ix_playground_runs_project_span"  # "runs of this span" in the inspector (W1)


def discarded(conn: sa.Connection) -> dict[str, int]:
    """What `downgrade()` drops: every playground run."""
    return {RUNS: int(conn.execute(sa.text(f"SELECT count(*) FROM {RUNS}")).scalar_one())}


def upgrade() -> None:
    op.create_table(
        RUNS,
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("source_kind", sa.String(length=16), nullable=False),
        sa.Column("source_trace_id", sa.String(length=64), nullable=True),
        sa.Column("source_span_id", sa.String(length=32), nullable=True),
        sa.Column("prompt_name", sa.String(length=200), nullable=True),
        sa.Column("prompt_version", sa.Integer(), nullable=True),
        sa.Column("messages", sa.JSON(), nullable=False),
        sa.Column("variables", sa.JSON(), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("results", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(CREATED_INDEX, RUNS, ["project_id", "created_at"])
    op.create_index(SPAN_INDEX, RUNS, ["project_id", "source_trace_id", "source_span_id"])


def downgrade() -> None:
    op.drop_index(SPAN_INDEX, table_name=RUNS)
    op.drop_index(CREATED_INDEX, table_name=RUNS)
    op.drop_table(RUNS)
