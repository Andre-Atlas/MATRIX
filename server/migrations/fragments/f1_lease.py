"""F1 migration fragment (ciclo 6, AND-84): job lease written by its holder, and the `scores` index of Z1-L1.

Assembled into revision 0015 (`versions/20261219_0015_ciclo6.py`). Requires revision 0014.

- `jobs.lease_expires_at` (nullable, timezone-aware): when the lease of a `running` job ends. The worker that holds
  the job writes it on the claim and on every heartbeat, from its own `MATRIX_WORKER_LEASE_SECONDS`; a claim takes a
  `running` job only once `lease_expires_at < now`. Before, each claimer compared `locked_at` with its own lease, so a
  worker with a short lease took healthy jobs from a worker with a long one and, on the last attempt, failed them
  while they still ran (Z1-M3 of the ciclo 4 audit). No backfill: a `running` job claimed before this revision keeps
  `NULL`, and the claim falls back to the old rule for it (`locked_at` against the claimer's lease) until its holder
  renews it or it ends. That also makes the offline SQL (`--sql`) complete. A lease not after `locked_at` (left by
  an earlier claim, then claimed or renewed by a worker still on the 0014 code) is treated the same way.
- `ix_scores_project_name_created (project_id, name, created_at)`: the `not_evaluated` alert counts one metric of one
  project over a time window, which scanned the project's scores (Z1-L1 of the ciclo 5 audit).

`downgrade()` drops the index and the column. The lease is only meaningful while a job runs, and the older code
reads `locked_at`, which the claim and the heartbeat still write, so `discarded()` reports nothing.

Locks on PostgreSQL, held until the revision commits: `CREATE INDEX` on `scores` takes a SHARE lock (writers wait) for
the build, and runs first; `ADD COLUMN` of a nullable column with no default only touches the catalog but takes
ACCESS EXCLUSIVE on `jobs` (claims, heartbeats and reads wait), so it runs last, right before the commit. The deploy
runs `alembic upgrade head` before the API and the workers start; on a live database the index would go
`CONCURRENTLY` in an `autocommit_block`.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

JOBS = "jobs"
LEASE_COLUMN = "lease_expires_at"
SCORES = "scores"
SCORES_INDEX = "ix_scores_project_name_created"
SCORES_INDEX_COLUMNS = ["project_id", "name", "created_at"]


def discarded(conn: sa.Connection) -> dict[str, int]:
    return {}


def upgrade() -> None:
    op.create_index(SCORES_INDEX, SCORES, SCORES_INDEX_COLUMNS, unique=False)
    op.add_column(JOBS, sa.Column(LEASE_COLUMN, sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_index(SCORES_INDEX, table_name=SCORES)
    with op.batch_alter_table(JOBS) as batch:  # SQLite needs batch mode to drop columns
        batch.drop_column(LEASE_COLUMN)
