"""D1 migration fragment (ciclo 10, AND-120): the synthetic golden dataset jobs (`synthetic_jobs`).

Assembled into revision 0020 (`versions/20261220_0020_ciclo10_d1.py`). Requires revision 0019.

Purely additive: one table and its index by project and creation time. The generated pairs themselves need no
schema: they are ordinary dataset items and one dataset commit, with `metadata.synthetic` on each item. Plain
references to the source, target and output datasets (no FK), so a job stays readable after they are deleted.

`downgrade()` drops the table and every job record in it (the datasets they wrote stay); `discarded()` counts them.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

TABLE = "synthetic_jobs"
INDEX = "ix_synthetic_jobs_project_created"


def discarded(conn: sa.Connection) -> dict[str, int]:
    """What `downgrade()` drops: every synthetic job record."""
    return {TABLE: int(conn.execute(sa.text(f"SELECT count(*) FROM {TABLE}")).scalar_one())}


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("source", sa.JSON(), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("generator", sa.JSON(), nullable=True),
        sa.Column("generator_kind", sa.String(length=16), nullable=True),
        sa.Column("generator_model", sa.String(length=200), nullable=True),
        sa.Column("embedder", sa.String(length=200), nullable=True),
        sa.Column("simulated", sa.Boolean(), nullable=True),
        sa.Column("target_dataset_id", sa.String(length=32), nullable=True),
        sa.Column("output_name", sa.String(length=200), nullable=True),
        sa.Column("output_dataset_id", sa.String(length=32), nullable=True),
        sa.Column("output_commit_id", sa.String(length=32), nullable=True),
        sa.Column("estimate", sa.JSON(), nullable=False),
        sa.Column("summary", sa.JSON(), nullable=True),
        sa.Column("discards", sa.JSON(), nullable=True),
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
