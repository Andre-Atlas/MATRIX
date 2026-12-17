"""L4 migration fragment: Inspect AI sandbox engine (`sandbox_runs.engine_info`) and the clean-up of
explicit `null` limits in stored `sandbox_policy` values.

Assembled into revision 0010 (`versions/20261217_0010_ciclo3_tudo_local.py`); kept here as its source,
like the 0009 fragments. Requires revision 0009.

- `sandbox_runs.engine_info` (JSON, nullable): what the real engine did (Inspect version, image id,
  model, exit code, caps hit). NULL for runs of the `docker`/`fake` backends and older rows.
- Data: `sandbox_policy` rows written before L4 may hold explicit nulls for limit keys
  (`task_timeout_seconds: null`, `max_steps: null`...), which crashed the worker with a `TypeError`.
  The API now refuses them (422) and the worker treats them as the server default; this removes the
  null-valued keys so the stored policy shows what actually applies. Idempotent. On PostgreSQL it is one
  set-based `UPDATE` (audit P-10: the row-by-row loop took 20 s per 100k rows under the exclusive lock
  of `ADD COLUMN`); SQLite keeps the Python loop.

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


def _drop_null_limits_rows(conn: sa.Connection, *, only_text: bool = False) -> int:
    """Row by row in Python (SQLite; on PostgreSQL only the few rows whose JSON value is a string that
    holds the JSON text of the policy, which SQL cannot clean the same way)."""
    runs = sa.table(TABLE, sa.column("id", sa.String), sa.column("sandbox_policy", sa.JSON))
    stmt = sa.select(runs.c.id, runs.c.sandbox_policy)
    if only_text:
        stmt = stmt.where(sa.text(f"json_typeof(sandbox_policy) = 'string' OR {_HAS_NUL_ESCAPE}"))
    changed = 0
    for row_id, policy in conn.execute(stmt).all():
        if isinstance(policy, str):  # drivers without JSON decoding, or JSON text stored as a string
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


# A `json` value holding the escape `\u0000` cannot be cast to `jsonb` ("unsupported Unicode escape
# sequence"): such rows skip the set-based UPDATE and go through the Python fallback.
_HAS_NUL_ESCAPE = "strpos(sandbox_policy::text, '\\u0000') > 0"

# PostgreSQL (audit P-10): one set-based UPDATE instead of a Python round trip per row while `ADD COLUMN`
# holds the table's ACCESS EXCLUSIVE lock. `sandbox_policy` is `json` (not `jsonb`): the keys to drop are
# read with `json_each`, removed with the `jsonb - text[]` operator and the result cast back to `json`.
_NULL_LIMITS = (
    "SELECT e.key FROM json_each(r.sandbox_policy) AS e "
    "WHERE e.key IN ({keys}) AND json_typeof(e.value) = 'null'"
)
PG_DROP_NULL_LIMITS = (
    "UPDATE sandbox_runs AS r "
    "SET sandbox_policy = (r.sandbox_policy::jsonb - ARRAY(" + _NULL_LIMITS + "))::json "
    # CASE, not AND: PostgreSQL does not promise to test `json_typeof` before `json_each`, which raises
    # on a scalar.
    "WHERE CASE WHEN json_typeof(r.sandbox_policy) = 'object' AND strpos(r.sandbox_policy::text, '\\u0000') = 0 "
    "THEN EXISTS (" + _NULL_LIMITS + ") ELSE false END"
).format(keys=", ".join(f"'{k}'" for k in LIMIT_KEYS))


def _drop_null_limits(conn: sa.Connection) -> int:
    """Remove the null-valued limit keys from every stored policy; returns the rows changed. Idempotent."""
    if conn.dialect.name != "postgresql":
        return _drop_null_limits_rows(conn)
    changed = conn.execute(sa.text(PG_DROP_NULL_LIMITS)).rowcount or 0
    return changed + _drop_null_limits_rows(conn, only_text=True)


def upgrade() -> None:
    op.add_column(TABLE, sa.Column(COLUMN, sa.JSON(), nullable=True))
    migration = op.get_context()
    if migration.as_sql:  # `alembic upgrade --sql`: only the set-based statement can be emitted
        if migration.dialect.name == "postgresql":
            op.execute(PG_DROP_NULL_LIMITS)
        return
    _drop_null_limits(op.get_bind())


def downgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:  # SQLite needs batch mode to drop a column
        batch.drop_column(COLUMN)
