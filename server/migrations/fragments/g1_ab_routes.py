"""G1 migration fragment (ciclo 11, AND-137): A/B routes of the gateway.

Assembled into revision 0022 (`versions/20261224_0022_ciclo11_g1.py`). Requires revision 0021.

- `gateway_routes`: the routes of a project (`route/<name>`), with their arms and weights in `arms` (JSON).
- `gateway_requests`: `ttft_ms` (streams), `route_name` and `route_arm` (which arm of which route took the call) and
  `trace_id` (where its scores are). All nullable with no default and no backfill: older rows were not in a route.
- `ix_gateway_requests_project_route_ts`: a partial index (`route_name IS NOT NULL`) for the results of a route, so a
  call without a route pays nothing for it.

`downgrade()` drops all of it; `discarded()` counts the routes and the log rows that lose their route (the rows stay).

Locks on PostgreSQL: `ADD COLUMN` of nullable columns only touches the catalog. `CREATE INDEX` blocks writes to
`gateway_requests` while it reads the table once (at most 30 days of log; no row enters the index). The deploy runs
`alembic upgrade head` before the API and the worker start.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

ROUTES = "gateway_routes"
REQUESTS = "gateway_requests"
INDEX = "ix_gateway_requests_project_route_ts"
COLUMNS: tuple[tuple[str, sa.types.TypeEngine], ...] = (
    ("ttft_ms", sa.Float()),
    ("route_name", sa.String(length=63)),
    ("route_arm", sa.String(length=63)),
    ("trace_id", sa.String(length=64)),
)


def discarded(conn: sa.Connection) -> dict[str, int]:
    def count(sql: str) -> int:
        return int(conn.execute(sa.text(sql)).scalar_one())

    return {
        ROUTES: count(f"SELECT count(*) FROM {ROUTES}"),
        f"{REQUESTS} (route_name)": count(f"SELECT count(*) FROM {REQUESTS} WHERE route_name IS NOT NULL"),
    }


def upgrade() -> None:
    op.create_table(
        ROUTES,
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=63), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("arms", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(length=32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "name", name="uq_gateway_routes_project_name"),
    )
    for name, type_ in COLUMNS:
        op.add_column(REQUESTS, sa.Column(name, type_, nullable=True))
    where = sa.text("route_name IS NOT NULL")
    op.create_index(
        INDEX, REQUESTS, ["project_id", "route_name", "ts"], postgresql_where=where, sqlite_where=where
    )


def downgrade() -> None:
    op.drop_index(INDEX, table_name=REQUESTS)
    with op.batch_alter_table(REQUESTS) as batch:  # SQLite needs batch mode to drop columns
        for name, _ in reversed(COLUMNS):
            batch.drop_column(name)
    op.drop_table(ROUTES)
