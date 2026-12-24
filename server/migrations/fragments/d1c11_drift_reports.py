"""D1 migration fragment (ciclo 11, AND-133): tabular, text and data-quality drift reports.

Purely additive, one new table: `drift_reports`, one comparison with its pinned config, status, summary and result.
It has `project_id`, so `projects.delete_project` sweeps it, and the index the list uses (project, newest first).
`downgrade()` drops it with every report; `discarded()` counts them first.

Locks on PostgreSQL: `CREATE TABLE` of a new table takes no lock on existing ones.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

TABLE = "drift_reports"
INDEX = "ix_drift_reports_project_created"


def discarded(conn: sa.Connection) -> dict[str, int]:
    """What `downgrade()` drops: every report."""
    return {TABLE: int(conn.execute(sa.text(f"SELECT count(*) FROM {TABLE}")).scalar_one())}


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("summary", sa.JSON(), nullable=True),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("created_by", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(INDEX, TABLE, ["project_id", "created_at"])


def downgrade() -> None:
    op.drop_index(INDEX, table_name=TABLE)
    op.drop_table(TABLE)
