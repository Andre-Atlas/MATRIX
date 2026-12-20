"""X1 migration fragment (ciclo 10, AND-125): what the automatic trace keeps of a virtual key's calls.

Assembled into revision 0019 (`versions/20261220_0019_ciclo10_x1.py`). Requires revision 0018.

One column on `gateway_virtual_keys`:
- `trace_mode` (String(16), NOT NULL, server default `'full'`): `full` (span with redacted content), `metadata` (span
  without content) or `off` (no span). Existing keys get `full`, the default of a new key.

`downgrade()` drops the column; `discarded()` counts the keys whose mode was not the default (their choice is lost and
the 0018 code does not trace at all).

Locks on PostgreSQL: since PostgreSQL 11, `ADD COLUMN ... NOT NULL DEFAULT <constant>` only touches the catalog (no
table rewrite). The deploy runs `alembic upgrade head` before the API and the worker start.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

TABLE = "gateway_virtual_keys"
COLUMN = "trace_mode"


def discarded(conn: sa.Connection) -> dict[str, int]:
    return {
        "gateway_virtual_keys (trace_mode not full)": int(
            conn.execute(sa.text(f"SELECT count(*) FROM {TABLE} WHERE {COLUMN} <> 'full'")).scalar_one()
        )
    }


def upgrade() -> None:
    op.add_column(
        TABLE,
        sa.Column(COLUMN, sa.String(length=16), nullable=False, server_default=sa.text("'full'")),
    )


def downgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:  # SQLite needs batch mode to drop columns
        batch.drop_column(COLUMN)
