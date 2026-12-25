"""D2 migration fragment (ciclo 11, AND-140): scheduled drift monitors that alert through the rules.

Assembled into revision 0026 (`versions/20261225_0026_ciclo11_d2.py`). Requires revision 0025.

- `drift_monitors`: a report config with its interval, whether it is on, and its current state.
- `drift_monitor_events`: every change of state, of the monitor or of one rule on it (ON DELETE CASCADE from both).
- `drift_reports.monitor_id`: the monitor a report is a run of (NULL for the ones a person asked for). CASCADE.
- `alerts.drift_monitor_id`, `alerts.drift_report_id` (SET NULL) and `alerts.resolved_at`.
- `rule_webhook_deliveries.trace_id` becomes nullable and `drift_report_id` (one delivery per rule and report) is new.

`downgrade()` drops the tables and columns, so the monitors and their history are lost and their alerts lose the link.
It deletes what 0025 cannot hold or would never run: the deliveries without a trace and the queued `drift.tick` jobs.
The reports of the monitors stay as ordinary ones (an unfinished one becomes `failed`), and a rule with a `drift` condition stays but never fires.
`discarded()` counts the monitors, the events and those deliveries.

Locks on PostgreSQL, held until the revision commits: ACCESS EXCLUSIVE on `drift_reports`, `alerts` and
`rule_webhook_deliveries` (readers wait too) while each new foreign key is checked and the indexes and the unique
constraint are built, and SHARE ROW EXCLUSIVE on `rules` for the foreign key of the events. No table is rewritten. The
deploy migrates before the API and the worker start.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

MONITORS = "drift_monitors"
EVENTS = "drift_monitor_events"
REPORTS = "drift_reports"
ALERTS = "alerts"
DELIVERIES = "rule_webhook_deliveries"
JOB_KIND = "drift.tick"

FK_REPORT_MONITOR = "fk_drift_reports_monitor_id"
FK_ALERT_MONITOR = "fk_alerts_drift_monitor_id"
FK_ALERT_REPORT = "fk_alerts_drift_report_id"
UQ_DELIVERY = "uq_rule_webhook_deliveries_rule_drift_report"


def discarded(conn: sa.Connection) -> dict[str, int]:
    def count(what: str) -> int:
        return int(conn.execute(sa.text(f"SELECT count(*) FROM {what}")).scalar_one())

    return {
        MONITORS: count(MONITORS),
        EVENTS: count(EVENTS),
        f"{DELIVERIES} (drift)": count(f"{DELIVERIES} WHERE trace_id IS NULL"),
    }


def upgrade() -> None:
    op.create_table(
        MONITORS,
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("every_minutes", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=True),
        sa.Column("state_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("state_report_id", sa.String(length=32), nullable=True),
        sa.Column("last_report_id", sa.String(length=32), nullable=True),
        sa.Column("job_id", sa.String(length=32), nullable=True),
        sa.Column("created_by", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_drift_monitors_project_created", MONITORS, ["project_id", "created_at"])
    op.create_table(
        EVENTS,
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("monitor_id", sa.String(length=32), nullable=False),
        sa.Column("rule_id", sa.String(length=32), nullable=True),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("share", sa.Float(), nullable=True),
        sa.Column("report_id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["monitor_id"], [f"{MONITORS}.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["rule_id"], ["rules.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_drift_monitor_events_monitor_created", EVENTS, ["monitor_id", "created_at"])
    op.create_index("ix_drift_monitor_events_rule_monitor_created", EVENTS, ["rule_id", "monitor_id", "created_at"])

    with op.batch_alter_table(REPORTS) as batch:  # SQLite adds a foreign key only by copying the table
        batch.add_column(sa.Column("monitor_id", sa.String(length=32), nullable=True))
        batch.create_foreign_key(FK_REPORT_MONITOR, MONITORS, ["monitor_id"], ["id"], ondelete="CASCADE")
    op.create_index("ix_drift_reports_monitor_created", REPORTS, ["monitor_id", "created_at"])

    with op.batch_alter_table(ALERTS) as batch:
        batch.add_column(sa.Column("drift_monitor_id", sa.String(length=32), nullable=True))
        batch.add_column(sa.Column("drift_report_id", sa.String(length=32), nullable=True))
        batch.add_column(sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True))
        batch.create_foreign_key(FK_ALERT_MONITOR, MONITORS, ["drift_monitor_id"], ["id"], ondelete="SET NULL")
        batch.create_foreign_key(FK_ALERT_REPORT, REPORTS, ["drift_report_id"], ["id"], ondelete="SET NULL")
    op.create_index("ix_alerts_drift_monitor_id", ALERTS, ["drift_monitor_id"])
    op.create_index("ix_alerts_drift_report_id", ALERTS, ["drift_report_id"])

    with op.batch_alter_table(DELIVERIES) as batch:
        batch.alter_column("trace_id", existing_type=sa.String(length=64), nullable=True)
        batch.add_column(sa.Column("drift_report_id", sa.String(length=32), nullable=True))
        batch.create_unique_constraint(UQ_DELIVERY, ["rule_id", "drift_report_id"])


def downgrade() -> None:
    op.execute(sa.text(f"DELETE FROM jobs WHERE kind = '{JOB_KIND}' AND status = 'queued'"))
    op.execute(sa.text(f"DELETE FROM {DELIVERIES} WHERE trace_id IS NULL"))
    with op.batch_alter_table(DELIVERIES) as batch:
        batch.drop_constraint(UQ_DELIVERY, type_="unique")
        batch.drop_column("drift_report_id")
        batch.alter_column("trace_id", existing_type=sa.String(length=64), nullable=False)

    op.drop_index("ix_alerts_drift_report_id", table_name=ALERTS)
    op.drop_index("ix_alerts_drift_monitor_id", table_name=ALERTS)
    with op.batch_alter_table(ALERTS) as batch:
        batch.drop_constraint(FK_ALERT_REPORT, type_="foreignkey")
        batch.drop_constraint(FK_ALERT_MONITOR, type_="foreignkey")
        batch.drop_column("resolved_at")
        batch.drop_column("drift_report_id")
        batch.drop_column("drift_monitor_id")

    op.execute(sa.text(
        f"UPDATE {REPORTS} SET status = 'failed', error = 'the drift monitors were removed', "
        "finished_at = CURRENT_TIMESTAMP WHERE monitor_id IS NOT NULL AND status IN ('queued', 'running')"
    ))
    op.drop_index("ix_drift_reports_monitor_created", table_name=REPORTS)
    with op.batch_alter_table(REPORTS) as batch:
        batch.drop_constraint(FK_REPORT_MONITOR, type_="foreignkey")
        batch.drop_column("monitor_id")

    op.drop_index("ix_drift_monitor_events_rule_monitor_created", table_name=EVENTS)
    op.drop_index("ix_drift_monitor_events_monitor_created", table_name=EVENTS)
    op.drop_table(EVENTS)
    op.drop_index("ix_drift_monitors_project_created", table_name=MONITORS)
    op.drop_table(MONITORS)
