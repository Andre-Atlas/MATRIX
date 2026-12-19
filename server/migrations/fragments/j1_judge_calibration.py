"""J1 migration fragment: the judge calibration runs (`judge_calibrations`, ADR-019).

Assembled into revision 0013 (`versions/20261219_0013_ciclo5.py`), the cycle 5 composer; kept here as its
source, like the cycle 4 fragments. Requires revision 0012.

Purely additive: one table and its index by project and creation time. The calibration set itself needs no
schema: it is an ordinary dataset whose commit items carry `metadata.calibration` (ADR-019 §1). Plain
references to the dataset and commit (no FK), so a calibration stays readable after its set is deleted.

`downgrade()` drops the table and every calibration in it; `discarded()` counts them first.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

TABLE = "judge_calibrations"
INDEX = "ix_judge_calibrations_project_created"


def discarded(conn: sa.Connection) -> dict[str, int]:
    """What `downgrade()` drops: every judge calibration run."""
    return {TABLE: int(conn.execute(sa.text(f"SELECT count(*) FROM {TABLE}")).scalar_one())}


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("dataset_id", sa.String(length=32), nullable=False),
        sa.Column("commit_id", sa.String(length=32), nullable=False),
        sa.Column("set_tree_hash", sa.String(length=64), nullable=False),
        sa.Column("set_draft", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("case_count", sa.Integer(), nullable=False),
        sa.Column("metric_types", sa.JSON(), nullable=False),
        sa.Column("judge", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("judge_kind", sa.String(length=16), nullable=True),
        sa.Column("judge_model", sa.String(length=200), nullable=True),
        sa.Column("prompt_hash", sa.String(length=64), nullable=True),
        sa.Column("simulated", sa.Boolean(), nullable=True),
        sa.Column("summary", sa.JSON(), nullable=True),
        sa.Column("cases", sa.JSON(), nullable=True),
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
