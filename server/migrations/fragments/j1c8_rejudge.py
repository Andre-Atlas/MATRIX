"""J1 migration fragment (ciclo 8, AND-101): which experiment a rejudged experiment scores again.

Assembled into revision 0016 (`versions/20261219_0016_ciclo8.py`). Requires revision 0015.

- `experiments.rejudged_from_experiment_id` (String(32), nullable, FK `experiments.id` ON DELETE SET NULL): set on
  an experiment created by `POST /api/v1/experiments/{id}/rejudge`. Its run calls no variant: it scores the stored
  outputs of that experiment again with the current judge, so its provenance names the current judge, and the
  experiment it rejudges is left as it was. NULL for every other experiment, so no backfill.

`downgrade()` drops the column (and its foreign key). `discarded()` counts the rejudged experiments that lose the
link; they stay, with their results, as ordinary experiments.

Locks on PostgreSQL: `ADD COLUMN` of a nullable column with no default only touches the catalog; with the foreign key
it takes SHARE ROW EXCLUSIVE on `experiments` to validate it (the table references itself, all NULL), held until the
revision commits. Experiments are written by the API and the worker; the deploy runs `alembic upgrade head` before
they start.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

TABLE = "experiments"
COLUMN = "rejudged_from_experiment_id"
FK_NAME = "experiments_rejudged_from_experiment_id_fkey"


def discarded(conn: sa.Connection) -> dict[str, int]:
    return {
        "experiments (rejudged_from link)": int(
            conn.execute(sa.text(f"SELECT count(*) FROM {TABLE} WHERE {COLUMN} IS NOT NULL")).scalar_one()
        )
    }


def upgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:  # SQLite needs batch mode to add a foreign key
        batch.add_column(sa.Column(COLUMN, sa.String(length=32), nullable=True))
        batch.create_foreign_key(FK_NAME, TABLE, [COLUMN], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:  # SQLite needs batch mode to drop columns
        batch.drop_constraint(FK_NAME, type_="foreignkey")
        batch.drop_column(COLUMN)
