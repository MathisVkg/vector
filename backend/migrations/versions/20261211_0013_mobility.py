"""Mobility add-on (TASK-021, rules 0.6.0)

- plan_sessions.length_min: a rest-day mobility session's chosen length (10 / 15 min). Nullable:
  existing sessions keep null.
- session_logs.kind: `training` or `mobility` (a rest-day mobility session; it never counts for
  the break rule, deloads or "every planned session logged"). Existing logs get `training`.
- session_logs.feeling: the optional one-tap feeling after a mobility session (looser / same /
  tighter). Nullable.
- profiles.mobility: the user's mobility settings (JSON). Nullable: null = off.
- mobility_checks: the optional mobility checks (toe touch, deep squat hold, overhead reach),
  per user, deleted with the user.

Only new nullable columns, a column with a server default and a new table: existing plans, blocks
and logs are unchanged. The downgrade drops them.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-11 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from fastapi_users_db_sqlalchemy.generics import GUID, TIMESTAMPAware
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0013"
down_revision: str | Sequence[str] | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JsonType = sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    with op.batch_alter_table("plan_sessions") as batch:
        batch.add_column(sa.Column("length_min", sa.Integer(), nullable=True))
    with op.batch_alter_table("session_logs") as batch:
        batch.add_column(
            sa.Column("kind", sa.String(16), nullable=False, server_default="training")
        )
        batch.add_column(sa.Column("feeling", sa.String(8), nullable=True))
    with op.batch_alter_table("profiles") as batch:
        batch.add_column(sa.Column("mobility", JsonType, nullable=True))
    op.create_table(
        "mobility_checks",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", GUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("toe_touch_cm", sa.Float(), nullable=True),
        sa.Column("deep_squat_s", sa.Integer(), nullable=True),
        sa.Column("overhead_reach", sa.String(8), nullable=True),
        sa.Column("created_at", TIMESTAMPAware(timezone=True), nullable=False),
    )
    op.create_index("ix_mobility_checks_user_id", "mobility_checks", ["user_id"])
    op.create_index("ix_mobility_checks_date", "mobility_checks", ["date"])


def downgrade() -> None:
    op.drop_index("ix_mobility_checks_date", table_name="mobility_checks")
    op.drop_index("ix_mobility_checks_user_id", table_name="mobility_checks")
    op.drop_table("mobility_checks")
    with op.batch_alter_table("profiles") as batch:
        batch.drop_column("mobility")
    with op.batch_alter_table("session_logs") as batch:
        batch.drop_column("feeling")
        batch.drop_column("kind")
    with op.batch_alter_table("plan_sessions") as batch:
        batch.drop_column("length_min")
