"""Sign-in without typing the password every time (ADR-025): sessions kept for longer and Touch ID keys.

Assembled into revision 0029 (`versions/20261227_0029_login_mac.py`). Requires revision 0028.

- `device_keys`: the public half of each key, with at most one open challenge (only its hash).
- `web_sessions.idle_ttl_seconds` (Integer, NULL): the idle limit of a session the user asked to keep. NULL, as in every
  session of before, is the server's default.
- `web_sessions.device_key_id` (NULL): the key the session belongs to.

`downgrade()` drops both. The sessions stay: a kept one goes back to the default idle limit and still ends on its own
`expires_at`. `discarded()` counts the keys and the kept sessions.

Locks on PostgreSQL: the nullable columns only touch the catalog; the foreign key and the index read `web_sessions`, a
table with a few rows per user.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

KEYS = "device_keys"
SESSIONS = "web_sessions"
FK = "fk_web_sessions_device_key_id"
INDEX = "ix_web_sessions_device_key_id"


def discarded(conn: sa.Connection) -> dict[str, int]:
    return {
        KEYS: int(conn.execute(sa.text(f"SELECT count(*) FROM {KEYS}")).scalar_one()),
        f"{SESSIONS} (idle_ttl_seconds)": int(
            conn.execute(sa.text(f"SELECT count(*) FROM {SESSIONS} WHERE idle_ttl_seconds IS NOT NULL")).scalar_one()
        ),
    }


def upgrade() -> None:
    op.create_table(
        KEYS,
        sa.Column("id", sa.String(length=32), primary_key=True, nullable=False),
        sa.Column("user_id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("public_key", sa.String(length=100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("challenge_hash", sa.String(length=64), nullable=True),
        sa.Column("challenge_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("public_key"),
    )
    op.create_index("ix_device_keys_user_id", KEYS, ["user_id"])
    with op.batch_alter_table(SESSIONS) as batch:  # SQLite needs batch mode to add a foreign key
        batch.add_column(sa.Column("idle_ttl_seconds", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("device_key_id", sa.String(length=32), nullable=True))
        batch.create_foreign_key(FK, KEYS, ["device_key_id"], ["id"], ondelete="SET NULL")
        batch.create_index(INDEX, ["device_key_id"])


def downgrade() -> None:
    with op.batch_alter_table(SESSIONS) as batch:
        batch.drop_index(INDEX)
        batch.drop_constraint(FK, type_="foreignkey")
        batch.drop_column("device_key_id")
        batch.drop_column("idle_ttl_seconds")
    op.drop_index("ix_device_keys_user_id", table_name=KEYS)
    op.drop_table(KEYS)
