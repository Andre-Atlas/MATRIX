"""L2 (gateway virtual keys `mxv_`) migration fragment.

Assembled into revision 0010 (`versions/20261217_0010_ciclo3_tudo_local.py`); kept here as its source,
like the 0009 fragments. Matches
`matrix_server.gateway.models.GatewayVirtualKey` (verified by `tests/test_l2_gateway_migration_fragment.py`).
Requires `projects` and `users` (present since 0001/0003). Adds one table and touches nothing else.
"""

import sqlalchemy as sa
from alembic import op

TABLES = ("gateway_virtual_keys",)


def upgrade() -> None:
    op.create_table(
        "gateway_virtual_keys",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("prefix", sa.String(length=16), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("created_by", sa.String(length=32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rpm_limit", sa.Integer(), nullable=True),
        sa.Column("tpm_limit", sa.Integer(), nullable=True),
        sa.Column("budget_usd", sa.Float(), nullable=True),
        sa.Column("budget_tokens", sa.BigInteger(), nullable=True),
        sa.Column("spent_usd", sa.Float(), nullable=False, server_default=sa.text("0")),
        sa.Column("spent_tokens", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("request_count", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("allowed_models", sa.JSON(), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("prefix"),
    )
    op.create_index(
        "ix_gateway_virtual_keys_project_created",
        "gateway_virtual_keys",
        ["project_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_gateway_virtual_keys_project_created", table_name="gateway_virtual_keys")
    op.drop_table("gateway_virtual_keys")
