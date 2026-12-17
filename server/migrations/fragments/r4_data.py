"""R4 migration fragment (cycle 4): old `http`/`vllm` benchmark rows and the prefix index of data-set files.

Assembled into revision 0011 (`versions/20261217_0011_ciclo4.py`). Requires revision 0010.

- Data (audit F-11), idempotent: the `http`/`vllm` benchmark engine has no data-set scorer and derives its
  scores from a hash of the response, so its numbers are simulated. Rows written before T7 (and by the
  0009 backfill, which only covered `local_sim`) still say `simulated = false`; they become `true`, the
  run and its task results. Real engines (`lm_eval`, `vlmeval`) are untouched.
- `ix_data_set_files_version_path_pattern` on `data_set_files (version_id, path varchar_pattern_ops)`
  (audit R-6): the `prefix` filter of a version's file listing is a `LIKE 'p%'`, which the primary key
  cannot range-scan under a non-C collation. On SQLite the operator class does not exist and the index
  has the primary key's columns. Built with a plain `CREATE INDEX` (inside the migration transaction):
  writes to `data_set_files` wait while it builds.

Every statement is plain SQL, so `alembic upgrade --sql` renders this fragment.

`downgrade()` drops the index. The F-11 fix is not undone: it removed a claim of real measurement that
no model evaluation backed.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

HASH_SCORED_BACKENDS = ("http", "vllm")
INDEX = "ix_data_set_files_version_path_pattern"

_runs = sa.table("benchmark_runs", sa.column("id", sa.String), sa.column("runner_backend", sa.String),
                 sa.column("simulated", sa.Boolean))
_results = sa.table("benchmark_task_results", sa.column("benchmark_run_id", sa.String),
                    sa.column("simulated", sa.Boolean))


def discarded(conn: sa.Connection) -> dict[str, int]:
    """What `downgrade()` drops besides the index: nothing."""
    del conn
    return {}


def upgrade() -> None:
    hash_scored = sa.select(_runs.c.id).where(_runs.c.runner_backend.in_(HASH_SCORED_BACKENDS))
    op.execute(
        sa.update(_results)
        .where(_results.c.simulated == sa.false(), _results.c.benchmark_run_id.in_(hash_scored))
        .values(simulated=sa.true())
    )
    op.execute(
        sa.update(_runs)
        .where(_runs.c.simulated == sa.false(), _runs.c.runner_backend.in_(HASH_SCORED_BACKENDS))
        .values(simulated=sa.true())
    )
    op.create_index(INDEX, "data_set_files", ["version_id", "path"], postgresql_ops={"path": "varchar_pattern_ops"})


def downgrade() -> None:
    op.drop_index(INDEX, table_name="data_set_files")
