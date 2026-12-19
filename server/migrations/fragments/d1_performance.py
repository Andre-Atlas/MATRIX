"""D1 migration fragment (ciclo 5, AND-78): online-eval counters, job indexes and the P-11 fix.

Assembled into revision 0014 (`versions/20261219_0014_ciclo5_d1.py`). Requires revision 0013.

- Table `online_eval_stats` (one row per online eval, FK to `online_evals` with ON DELETE CASCADE):
  `scored`, `scored_simulated`, `not_evaluated` and `updated_at`. `GET /online-evals` reads it instead of
  grouping every online score of the project (493 ms with 500 thousand scores on PostgreSQL 16). Backfilled here
  from `scores` and `online_eval_not_evaluated`, the same computation as `storage.online_eval_stats.recount()`.
- `jobs`: `ix_jobs_project_locked_at (project_id, locked_at)`, which replaces `ix_jobs_project_id`
  (same leading column); `ix_jobs_queued_project_created (project_id, created_at) WHERE status = 'queued'`
  for the claim (R-9); `ix_jobs_finished_purge (status, finished_at, created_at) WHERE status IN ('done',
  'cancelled', 'failed')` and `ix_jobs_unfinished_purge (status, created_at) WHERE finished_at IS NULL AND status
  IN (...)` (cancelled jobs have no `finished_at`) for the retention purge.
- P-11 (data, idempotent): an old scan (no `config`, so written before L6) left `not_evaluated` with no
  `message` and no counted probe gets one. Fixed here rather than by reordering the `UPDATE`s of `l6_safety`
  (revision 0010), so a database migrated before this revision and a new one end with the same rows.

`downgrade()` drops the four indexes, recreates `ix_jobs_project_id` and drops `online_eval_stats` (the counts
are derived: an upgrade rebuilds them). The P-11 messages stay. A row of `online_eval_stats` is never the only
copy of anything, so `discarded()` reports nothing.

Locks on PostgreSQL, held until the revision commits: `CREATE TABLE` with its FK takes SHARE ROW EXCLUSIVE on
`online_evals` during the backfill; `DROP INDEX` takes ACCESS EXCLUSIVE on `jobs` (readers wait too) and each
`CREATE INDEX` a SHARE lock (writers wait), both after the backfill, so only for the index builds. That is fine
because the deploy migrates before the API and the workers start; on a live database the index changes would go
`CONCURRENTLY` in an `autocommit_block`. The backfill reads `scores` without locking it against writers. The deploy runs `alembic upgrade
head` before the API and the workers start; a score written meanwhile by a worker still on older code is not
counted, and `matrix-admin recount-online-eval-stats` rebuilds the counts.
"""

from __future__ import annotations

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

STATS = "online_eval_stats"
JOBS = "jobs"
ONLINE_PREFIX = "online:"
OLD_PROJECT_INDEX = "ix_jobs_project_id"
INDEXES = (
    ("ix_jobs_project_locked_at", ["project_id", "locked_at"], None),
    ("ix_jobs_queued_project_created", ["project_id", "created_at"], "status = 'queued'"),
    ("ix_jobs_finished_purge", ["status", "finished_at", "created_at"], "status IN ('done', 'cancelled', 'failed')"),
    (
        "ix_jobs_unfinished_purge",
        ["status", "created_at"],
        "finished_at IS NULL AND status IN ('done', 'cancelled', 'failed')",
    ),
)
P11_MESSAGE = "Recorded before real-target scans existed; no probe was counted and no model was called."

_evals = sa.table("online_evals", sa.column("id", sa.String), sa.column("project_id", sa.String))
_scores = sa.table(
    "scores",
    sa.column("id", sa.String),
    sa.column("project_id", sa.String),
    sa.column("dedup_key", sa.String),
    sa.column("simulated", sa.Boolean),
)
_missed = sa.table(
    "online_eval_not_evaluated",
    sa.column("id", sa.String),
    sa.column("project_id", sa.String),
    sa.column("online_eval_id", sa.String),
)
_scans = sa.table(
    "safety_scans",
    sa.column("status", sa.String),
    sa.column("total_probes", sa.Integer),
    sa.column("global_score", sa.Float),
    sa.column("message", sa.Text),
    sa.column("config", sa.JSON),
)


def counts(conn: sa.Connection) -> dict[str, dict]:
    """`{eval_id: {project_id, scored, scored_simulated, not_evaluated}}` for every existing eval, from the rows.
    One grouped pass over the online scores per distinct eval id length; the key must have ':' right after the
    id, so a shorter id never matches a longer one's prefix."""
    out = {
        eval_id: {"project_id": pid, "scored": 0, "scored_simulated": 0, "not_evaluated": 0}
        for eval_id, pid in conn.execute(sa.select(_evals.c.id, _evals.c.project_id)).all()
    }
    if not out:
        return out
    start = len(ONLINE_PREFIX) + 1
    for length in sorted({len(eval_id) for eval_id in out}):
        # Literal positions: PostgreSQL would see bound `substr` arguments in SELECT and GROUP BY as different.
        key = sa.func.substr(_scores.c.dedup_key, sa.literal_column(str(start)), sa.literal_column(str(length)))
        rows = conn.execute(
            sa.select(
                _scores.c.project_id,
                key,
                sa.func.count(_scores.c.id),
                sa.func.sum(sa.case((_scores.c.simulated.is_(True), 1), else_=0)),
            )
            .where(
                _scores.c.dedup_key.like(f"{ONLINE_PREFIX}%"),
                sa.func.substr(_scores.c.dedup_key, sa.literal_column(str(start + length)), 1) == ":",
            )
            .group_by(_scores.c.project_id, key)
        ).all()
        for pid, eval_id, n, n_simulated in rows:
            entry = out.get(eval_id)
            if entry is not None and entry["project_id"] == pid:
                entry["scored"] += int(n)
                entry["scored_simulated"] += int(n_simulated or 0)
    for pid, eval_id, n in conn.execute(
        sa.select(_missed.c.project_id, _missed.c.online_eval_id, sa.func.count(_missed.c.id)).group_by(
            _missed.c.project_id, _missed.c.online_eval_id
        )
    ).all():
        entry = out.get(eval_id)
        if entry is not None and entry["project_id"] == pid:
            entry["not_evaluated"] += int(n)
    return out


def backfill(conn: sa.Connection) -> int:
    """Rebuild every counter row from the rows it counts (idempotent); returns how many rows."""
    stats = sa.table(
        STATS,
        sa.column("online_eval_id", sa.String),
        sa.column("project_id", sa.String),
        sa.column("scored", sa.Integer),
        sa.column("scored_simulated", sa.Integer),
        sa.column("not_evaluated", sa.Integer),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    now = datetime.now(UTC)
    rows = [
        {"online_eval_id": eval_id, "updated_at": now, **entry}
        for eval_id, entry in counts(conn).items()
        if entry["scored"] or entry["scored_simulated"] or entry["not_evaluated"]
    ]
    conn.execute(sa.delete(stats))
    if rows:
        conn.execute(stats.insert(), rows)
    return len(rows)


def fix_p11() -> None:
    op.execute(  # through `op`, so `alembic upgrade --sql` prints it too
        sa.update(_scans)
        .where(
            _scans.c.config.is_(None),
            _scans.c.status == "not_evaluated",
            _scans.c.message.is_(None),
            _scans.c.total_probes == 0,
            _scans.c.global_score.is_(None),
        )
        .values(message=P11_MESSAGE)
    )


def _create_indexes() -> None:
    for name, columns, where in INDEXES:
        if where is None:
            op.create_index(name, JOBS, columns, unique=False)
        else:
            op.create_index(
                name, JOBS, columns, unique=False, postgresql_where=sa.text(where), sqlite_where=sa.text(where)
            )


def upgrade() -> None:
    op.create_table(
        STATS,
        sa.Column(
            "online_eval_id",
            sa.String(length=32),
            sa.ForeignKey("online_evals.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("scored", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("scored_simulated", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("not_evaluated", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    if not op.get_context().as_sql:  # offline SQL has no rows to count; run `recount-online-eval-stats` after it
        backfill(op.get_bind())
    fix_p11()
    # Last: on PostgreSQL the DROP INDEX (ACCESS EXCLUSIVE) and each CREATE INDEX (SHARE) lock `jobs` until the
    # commit, so the scan of `scores` above does not run under them.
    op.drop_index(OLD_PROJECT_INDEX, table_name=JOBS)
    _create_indexes()


def downgrade() -> None:
    for name, _columns, _where in reversed(INDEXES):
        op.drop_index(name, table_name=JOBS, if_exists=True)  # tolerant of a dev database that predates one
    op.create_index(OLD_PROJECT_INDEX, JOBS, ["project_id"], unique=False)
    op.drop_table(STATS)
