"""U1 migration fragment (ciclo 10, AND-124): the signed `webhook` action of the rules.

Assembled into revision 0023 (`versions/20261224_0023_ciclo10_u1.py`). Requires revision 0022.

- `rules.webhook` (JSON, NULL): `{url, secret_ref, template, routing_key_ref?}` of a rule with the `webhook` action.
  The refs are names of environment variables; no secret is stored. Existing rules get NULL (no webhook).
- `rule_webhook_deliveries`: one row per (rule, trace) the action fired on, with the log of its attempts. Deleted with
  its rule (`ON DELETE CASCADE`).

`downgrade()` drops both. The 0022 code ignores an action it does not know, so a rule keeps its other actions and one
whose only action was `webhook` does nothing. `discarded()` counts the rules and the deliveries. Jobs
`webhooks.rule_deliver` still queued are deleted: the 0022 worker has no handler for them.

Locks on PostgreSQL: `ADD COLUMN` of a nullable column without a default only touches the catalog; the table and its
indexes are created empty.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

TABLE = "rule_webhook_deliveries"
JOB_KIND = "webhooks.rule_deliver"


def discarded(conn: sa.Connection) -> dict[str, int]:
    return {
        "rules (webhook)": int(
            conn.execute(sa.text("SELECT count(*) FROM rules WHERE webhook IS NOT NULL")).scalar_one()
        ),
        TABLE: int(conn.execute(sa.text(f"SELECT count(*) FROM {TABLE}")).scalar_one()),
    }


def upgrade() -> None:
    op.add_column("rules", sa.Column("webhook", sa.JSON(none_as_null=True), nullable=True))
    op.create_table(
        TABLE,
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("rule_id", sa.String(length=32), nullable=False),
        sa.Column("trace_id", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("attempt_log", sa.JSON(), nullable=False),
        sa.Column("last_status_code", sa.Integer(), nullable=True),
        sa.Column("last_error", sa.String(length=200), nullable=True),
        sa.Column("job_id", sa.String(length=32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["rule_id"], ["rules.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("rule_id", "trace_id", name="uq_rule_webhook_deliveries_rule_trace"),
    )
    op.create_index(op.f("ix_rule_webhook_deliveries_project_id"), TABLE, ["project_id"])
    op.create_index("ix_rule_webhook_deliveries_rule_created", TABLE, ["rule_id", "created_at", "id"])


def downgrade() -> None:
    op.execute(sa.text(f"DELETE FROM jobs WHERE kind = '{JOB_KIND}' AND status = 'queued'"))
    op.drop_index("ix_rule_webhook_deliveries_rule_created", table_name=TABLE)
    op.drop_index(op.f("ix_rule_webhook_deliveries_project_id"), table_name=TABLE)
    op.drop_table(TABLE)
    with op.batch_alter_table("rules") as batch:  # SQLite needs batch mode to drop columns
        batch.drop_column("webhook")
