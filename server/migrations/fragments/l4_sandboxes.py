"""L4 migration fragment: Inspect AI sandbox engine (`sandbox_runs.engine_info`) and the clean-up of
explicit `null` limits in stored `sandbox_policy` values.

Assembled into revision 0010 (`versions/20261217_0010_ciclo3_tudo_local.py`); kept here as its source,
like the 0009 fragments. Requires revision 0009.

- `sandbox_runs.engine_info` (JSON, nullable): what the real engine did (Inspect version, image id,
  model, exit code, caps hit). NULL for runs of the `docker`/`fake` backends and older rows.
- Data: `sandbox_policy` rows written before L4 may hold explicit nulls for limit keys
  (`task_timeout_seconds: null`, `max_steps: null`...), which crashed the worker with a `TypeError`.
  The API now refuses them (422) and the worker treats them as the server default; this removes the
  null-valued keys so the stored policy shows what actually applies. Idempotent.

`downgrade()` drops `engine_info`. Runs of the `inspect` backend stay as they are (0009 code
cannot execute them: a queued one fails with "Unsupported sandbox runner_backend"); the removed
null keys are not restored (they meant "server default", which is what their absence means).
"""

from __future__ import annotations

import json

import sqlalchemy as sa
from alembic import op

TABLE = "sandbox_runs"
COLUMN = "engine_info"
LIMIT_KEYS = (
    "image",
    "pids_limit",
    "memory",
    "memory_mb",
    "cpus",
    "timeout_seconds",
    "task_timeout_seconds",
    "max_steps",
)


def _drop_null_limits(conn: sa.Connection) -> int:
    runs = sa.table(TABLE, sa.column("id", sa.String), sa.column("sandbox_policy", sa.JSON))
    changed = 0
    for row_id, policy in conn.execute(sa.select(runs.c.id, runs.c.sandbox_policy)).all():
        if isinstance(policy, str):  # drivers without JSON decoding
            try:
                policy = json.loads(policy)
            except ValueError:
                continue
        if not isinstance(policy, dict):
            continue
        cleaned = {k: v for k, v in policy.items() if not (k in LIMIT_KEYS and v is None)}
        if cleaned != policy:
            conn.execute(sa.update(runs).where(runs.c.id == row_id).values(sandbox_policy=cleaned))
            changed += 1
    return changed


def upgrade() -> None:
    op.add_column(TABLE, sa.Column(COLUMN, sa.JSON(), nullable=True))
    _drop_null_limits(op.get_bind())


def downgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:  # SQLite needs batch mode to drop a column
        batch.drop_column(COLUMN)
