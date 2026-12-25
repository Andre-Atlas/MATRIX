"""W2 migration fragment (ciclo 11): semantic cache hits told apart from exact ones.

Assembled into revision 0028 (`versions/20261225_0028_ciclo11_w2.py`). Requires revision 0027.

One column on `gateway_requests`:
- `cache_similarity` (Float, NULL): how close the prompt was to the one whose answer it got. Only a semantic cache hit
  has it. No default and no backfill: before 0027 every hit was exact.

`downgrade()` drops the column; `discarded()` counts the semantic hits (the rows stay, as plain cache hits).

Locks on PostgreSQL: `ADD COLUMN` of a nullable column only touches the catalog.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

TABLE = "gateway_requests"
COLUMN = "cache_similarity"


def discarded(conn: sa.Connection) -> dict[str, int]:
    return {
        f"{TABLE} ({COLUMN})": int(
            conn.execute(sa.text(f"SELECT count(*) FROM {TABLE} WHERE {COLUMN} IS NOT NULL")).scalar_one()
        )
    }


def upgrade() -> None:
    op.add_column(TABLE, sa.Column(COLUMN, sa.Float(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:  # SQLite needs batch mode to drop columns
        batch.drop_column(COLUMN)
