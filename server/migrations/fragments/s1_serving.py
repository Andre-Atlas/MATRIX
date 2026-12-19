"""S1 migration fragment (ciclo 9, AND-108): which local model serves a registry version.

Assembled into revision 0017 (`versions/20261219_0017_ciclo9.py`). Requires revision 0016.

Five nullable columns on `mlops_model_versions`, all NULL for a version that is not served, so no backfill:
- `serving_provider` (String(16)): `ollama`.
- `serving_model` (String(200)): the local model name (tag) the operator created with `ollama create`.
- `serving_digest` (String(100)): the digest the local Ollama reported for that tag when it was bound.
- `serving_bound_at` (timestamptz), `serving_bound_by` (String(200)): when and by whom.

`downgrade()` drops the five columns; `discarded()` counts the served versions that lose their binding (the versions
themselves stay). SQLite rebuilds the table to drop columns; batch mode keeps its partial unique index on production.

Locks on PostgreSQL: `ADD COLUMN` of nullable columns with no default only touches the catalog (ACCESS EXCLUSIVE for
an instant). The deploy runs `alembic upgrade head` before the API and the worker start.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

TABLE = "mlops_model_versions"
COLUMNS: tuple[tuple[str, sa.types.TypeEngine], ...] = (
    ("serving_provider", sa.String(length=16)),
    ("serving_model", sa.String(length=200)),
    ("serving_digest", sa.String(length=100)),
    ("serving_bound_at", sa.DateTime(timezone=True)),
    ("serving_bound_by", sa.String(length=200)),
)


def discarded(conn: sa.Connection) -> dict[str, int]:
    return {
        "mlops_model_versions (serving binding)": int(
            conn.execute(sa.text(f"SELECT count(*) FROM {TABLE} WHERE serving_model IS NOT NULL")).scalar_one()
        )
    }


def upgrade() -> None:
    for name, type_ in COLUMNS:
        op.add_column(TABLE, sa.Column(name, type_, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:  # SQLite needs batch mode to drop columns
        for name, _ in reversed(COLUMNS):
            batch.drop_column(name)
