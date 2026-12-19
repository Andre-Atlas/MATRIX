"""E2 migration fragment: judge provenance on scores and the record of online evals not evaluated.

Assembled into revision 0011 (`versions/20261217_0011_ciclo4.py`); the data backfill (`backfill()`) runs
in revision 0012, in its own transaction (`env.py` sets `transaction_per_migration`): it scans all of
`scores`, and inside 0011 it would hold the ACCESS EXCLUSIVE lock of the `ADD COLUMN`s on PostgreSQL for
the whole scan. Requires revision 0010.

- `scores.judge_kind` (String(16), nullable): `llm` or `heuristic`; NULL when no judge produced the score.
- `scores.judge_model` (String(200), nullable): the LLM judge's model.
- `scores.simulated` (Boolean, NOT NULL, default false): the value came from the offline heuristic.
- Data (revision 0012), idempotent: rows the online evals had marked with the `heuristic` label (source `llm`) become
  `judge_kind='heuristic'`, `simulated=true`. Older LLM-judged rows keep NULL `judge_kind`: who judged
  them was never stored.
- Table `online_eval_not_evaluated`: a sampled span the judge could not score (never a `scores` row).

`downgrade()` drops the table and the three columns; `discarded()` counts what that loses.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

TABLE = "online_eval_not_evaluated"
COLUMNS = ("judge_kind", "judge_model", "simulated")


def discarded(conn: sa.Connection) -> dict[str, int]:
    """What `downgrade()` drops: the judge provenance of scores and the not-evaluated record."""
    return {
        "scores (judge provenance)": int(conn.execute(sa.text(
            "SELECT count(*) FROM scores WHERE judge_kind IS NOT NULL OR judge_model IS NOT NULL")).scalar_one()),
        TABLE: int(conn.execute(sa.text(f"SELECT count(*) FROM {TABLE}")).scalar_one()),
    }


def backfill() -> None:
    """Revision 0012: label the heuristic online scores written before E2. Plain SQL (renders offline)."""
    scores = sa.table(
        "scores",
        sa.column("label", sa.String),
        sa.column("source", sa.String),
        sa.column("dedup_key", sa.String),
        sa.column("judge_kind", sa.String),
        sa.column("simulated", sa.Boolean),
    )
    op.execute(
        sa.update(scores)
        .where(
            scores.c.judge_kind.is_(None),
            scores.c.source == "llm",
            scores.c.label == "heuristic",
            scores.c.dedup_key.like("online:%"),
        )
        .values(judge_kind="heuristic", simulated=True)
    )


def upgrade() -> None:
    op.add_column("scores", sa.Column("judge_kind", sa.String(length=16), nullable=True))
    op.add_column("scores", sa.Column("judge_model", sa.String(length=200), nullable=True))
    op.add_column("scores", sa.Column("simulated", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        TABLE,
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("online_eval_id", sa.String(length=32), nullable=False),
        sa.Column("trace_id", sa.String(length=64), nullable=False),
        sa.Column("span_id", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("judge_kind", sa.String(length=16), nullable=True),
        sa.Column("judge_model", sa.String(length=200), nullable=True),
        sa.Column("simulated", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["online_eval_id"], ["online_evals.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "online_eval_id", "trace_id", "span_id",
                            name="uq_online_eval_not_evaluated_span"),
    )
    op.create_index("ix_online_eval_not_evaluated_eval", TABLE, ["online_eval_id"])


def downgrade() -> None:
    op.drop_table(TABLE)
    with op.batch_alter_table("scores") as batch:  # SQLite needs batch mode to drop columns
        for column in reversed(COLUMNS):
            batch.drop_column(column)
