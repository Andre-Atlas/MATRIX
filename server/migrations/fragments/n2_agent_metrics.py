"""N2 migration fragment (ciclo 10, AND-119): conversations and tool calls for the agent metrics.

Assembled into revision 0021 (`versions/20261224_0021_ciclo10_n2.py`). Independent of the other fragments.

Five nullable JSON columns, no default and no backfill (NULL is "not given", as before):
- `dataset_items` and `dataset_commit_items`: `conversation` (what was said before the answer) and
  `expected_tool_calls` (the calls the answer should make; `[]` states that no tool should be called).
- `experiment_results.tool_calls`: the tools the variant asked to call, so a rejudge scores the same answer.

`downgrade()` drops the columns; `discarded()` counts the rows that had a value. A dataset commit keeps its
`content_hash`, which was computed with the dropped fields.

Locks on PostgreSQL: `ADD COLUMN` of a nullable column without default only touches the catalog (no rewrite).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

COLUMNS = {
    "dataset_items": ("conversation", "expected_tool_calls"),
    "dataset_commit_items": ("conversation", "expected_tool_calls"),
    "experiment_results": ("tool_calls",),
}


def discarded(conn: sa.Connection) -> dict[str, int]:
    out: dict[str, int] = {}
    for table, columns in COLUMNS.items():
        where = " OR ".join(f"{c} IS NOT NULL" for c in columns)
        count = conn.execute(sa.text(f"SELECT count(*) FROM {table} WHERE {where}")).scalar_one()
        out[f"{table} ({', '.join(columns)})"] = int(count)
    return out


def upgrade() -> None:
    for table, columns in COLUMNS.items():
        for column in columns:
            op.add_column(table, sa.Column(column, sa.JSON(), nullable=True))


def downgrade() -> None:
    for table, columns in COLUMNS.items():
        with op.batch_alter_table(table) as batch:  # SQLite needs batch mode to drop columns
            for column in reversed(columns):
                batch.drop_column(column)
