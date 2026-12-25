"""G2 migration fragment (ciclo 11, AND-138): the cache mode of a virtual key.

Assembled into revision 0027 (`versions/20261225_0027_ciclo11_g2.py`). Requires revision 0026.

One column on `gateway_virtual_keys`:
- `cache_mode` (String(16), NOT NULL, server default `'exact'`): `off` (no cache), `exact` (exact and normalized
  prompt cache, what every key did before) or `semantic` (those plus the embedding match). Existing keys get
  `exact`, so nothing changes for them; the semantic cache is opt-in per key.

`downgrade()` drops the column; `discarded()` counts the keys that were not on the default.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

TABLE = "gateway_virtual_keys"
COLUMN = "cache_mode"


def discarded(conn: sa.Connection) -> dict[str, int]:
    return {
        "gateway_virtual_keys (cache_mode not exact)": int(
            conn.execute(sa.text(f"SELECT count(*) FROM {TABLE} WHERE {COLUMN} <> 'exact'")).scalar_one()
        )
    }


def upgrade() -> None:
    op.add_column(
        TABLE,
        sa.Column(COLUMN, sa.String(length=16), nullable=False, server_default=sa.text("'exact'")),
    )


def downgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:  # SQLite needs batch mode to drop columns
        batch.drop_column(COLUMN)
