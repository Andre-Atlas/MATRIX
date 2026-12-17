"""L6 migration fragment: safety scans against a real target (`safety_scans` gets the columns a worker job needs).

Assembled into revision 0010 (`versions/20261217_0010_ciclo3_tudo_local.py`); kept here as its source,
like the 0009 fragments. Requires revision 0009.

- `message` (Text, nullable): why a scan is simulated, not evaluated, partial or failed.
- `error_count`, `not_tested_count` (Integer, NOT NULL, default 0): probes the target did not answer and
  probes never sent. Neither is part of `total_probes`, `passed_count` or `failed_count`.
- `config` (JSON, nullable): display name, limits (probe count, per-call timeout, time budget, answer size)
  and the ids of the probes the scan plans to send.
- `job_id` (String(32), nullable): the `safety.scan` job that runs the scan.
- `finished_at` (DateTime with time zone, nullable).
- Data, idempotent (only rows with `config IS NULL`, i.e. written before L6; every L6 scan has a `config`):
  before L6 no scan could reach a model, so every old row is `simulated = true` (it was judged on text the
  caller supplied, or not judged at all), and a row that claims `passed` or `warning` with no counted probe
  becomes `not_evaluated` with no score. Old verdict rows get a `message` that says where the answer came from.

`downgrade()` drops the six columns. Scans started by L6 code (status `queued`, `running`, `error`,
`cancelled`) stay as they are, and the data fixes are not undone. Without `config`, a later `upgrade()`
cannot tell an L6 scan from an old one and labels it like one (`simulated`, legacy message on a verdict).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

TABLE = "safety_scans"
COLUMNS = ("message", "error_count", "not_tested_count", "config", "job_id", "finished_at")
LEGACY_MESSAGE = "Judged before real-target scans existed, on outputs supplied by the caller; no model was called."


def _fix_rows(conn: sa.Connection) -> None:
    scans = sa.table(
        TABLE,
        sa.column("status", sa.String),
        sa.column("simulated", sa.Boolean),
        sa.column("global_score", sa.Float),
        sa.column("total_probes", sa.Integer),
        sa.column("message", sa.Text),
        sa.column("config", sa.JSON),
    )
    legacy = scans.c.config.is_(None)
    conn.execute(
        sa.update(scans)
        .where(legacy, scans.c.status.in_(("passed", "warning")), scans.c.total_probes == 0)
        .values(status="not_evaluated", global_score=None)
    )
    conn.execute(
        sa.update(scans)
        .where(legacy, scans.c.message.is_(None), scans.c.status.in_(("passed", "warning", "failed")))
        .values(message=LEGACY_MESSAGE)
    )
    conn.execute(sa.update(scans).where(legacy, scans.c.simulated.is_(False)).values(simulated=True))


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("message", sa.Text(), nullable=True))
    op.add_column(TABLE, sa.Column("error_count", sa.Integer(), nullable=False, server_default=sa.text("0")))
    op.add_column(TABLE, sa.Column("not_tested_count", sa.Integer(), nullable=False, server_default=sa.text("0")))
    op.add_column(TABLE, sa.Column("config", sa.JSON(), nullable=True))
    op.add_column(TABLE, sa.Column("job_id", sa.String(length=32), nullable=True))
    op.add_column(TABLE, sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True))
    _fix_rows(op.get_bind())


def downgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:  # SQLite needs batch mode to drop columns
        for column in reversed(COLUMNS):
            batch.drop_column(column)
