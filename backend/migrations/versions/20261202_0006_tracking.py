"""Training logs: session_logs, set_logs, pain_flags, activity_logs; plan_items.progression
(TASK-010)

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-02 14:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from fastapi_users_db_sqlalchemy.generics import GUID, TIMESTAMPAware
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | Sequence[str] | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.create_table(
        "session_logs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", GUID(), nullable=False),
        sa.Column("plan_id", sa.Integer(), nullable=True),
        sa.Column("plan_session_id", sa.Integer(), nullable=True),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("started_at", TIMESTAMPAware(timezone=True), nullable=False),
        sa.Column("finished_at", TIMESTAMPAware(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("effort", sa.Integer(), nullable=True),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.CheckConstraint("effort IS NULL OR (effort >= 1 AND effort <= 10)", name="effort_1_10"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["plan_id"], ["plans.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["plan_session_id"], ["plan_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_session_logs_user_id"), "session_logs", ["user_id"])
    op.create_index(op.f("ix_session_logs_plan_id"), "session_logs", ["plan_id"])
    op.create_index(op.f("ix_session_logs_plan_session_id"), "session_logs", ["plan_session_id"])
    op.create_index(op.f("ix_session_logs_date"), "session_logs", ["date"])
    op.create_index(
        "ix_session_logs_one_in_progress",
        "session_logs",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'in_progress'"),
        sqlite_where=sa.text("status = 'in_progress'"),
    )

    op.create_table(
        "set_logs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("session_log_id", sa.Integer(), nullable=False),
        sa.Column("plan_item_id", sa.Integer(), nullable=True),
        sa.Column("exercise_id", sa.String(length=64), nullable=False),
        sa.Column("set_index", sa.Integer(), nullable=False),
        sa.Column("reps", sa.Integer(), nullable=True),
        sa.Column("seconds", sa.Integer(), nullable=True),
        sa.Column("load_kg", sa.Float(), nullable=True),
        sa.Column("rir", sa.Integer(), nullable=True),
        sa.Column("client_id", sa.String(length=64), nullable=False),
        sa.Column("logged_at", TIMESTAMPAware(timezone=True), nullable=False),
        sa.CheckConstraint("rir IS NULL OR (rir >= 0 AND rir <= 3)", name="rir_0_3"),
        sa.ForeignKeyConstraint(["session_log_id"], ["session_logs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["plan_item_id"], ["plan_items.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["exercise_id"], ["exercises.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "session_log_id", "plan_item_id", "set_index", name="uq_set_logs_index"
        ),
        sa.UniqueConstraint("session_log_id", "client_id", name="uq_set_logs_client_id"),
    )
    op.create_index(op.f("ix_set_logs_session_log_id"), "set_logs", ["session_log_id"])
    op.create_index(op.f("ix_set_logs_plan_item_id"), "set_logs", ["plan_item_id"])
    op.create_index(op.f("ix_set_logs_exercise_id"), "set_logs", ["exercise_id"])

    op.create_table(
        "pain_flags",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", GUID(), nullable=False),
        sa.Column("exercise_id", sa.String(length=64), nullable=False),
        sa.Column("session_log_id", sa.Integer(), nullable=True),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["exercise_id"], ["exercises.id"]),
        sa.ForeignKeyConstraint(["session_log_id"], ["session_logs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_pain_flags_user_id"), "pain_flags", ["user_id"])
    op.create_index(op.f("ix_pain_flags_session_log_id"), "pain_flags", ["session_log_id"])
    op.create_index(op.f("ix_pain_flags_date"), "pain_flags", ["date"])

    op.create_table(
        "activity_logs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", GUID(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("sport", sa.String(length=16), nullable=False),
        sa.Column("intensity", sa.Integer(), nullable=False),
        sa.Column("minutes", sa.Integer(), nullable=True),
        sa.Column("created_at", TIMESTAMPAware(timezone=True), nullable=False),
        sa.CheckConstraint("intensity >= 1 AND intensity <= 3", name="intensity_1_3"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_activity_logs_user_id"), "activity_logs", ["user_id"])
    op.create_index(op.f("ix_activity_logs_date"), "activity_logs", ["date"])

    with op.batch_alter_table("plan_items") as batch:
        batch.add_column(sa.Column("progression", JSON, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("plan_items") as batch:
        batch.drop_column("progression")
    op.drop_table("activity_logs")
    op.drop_table("pain_flags")
    op.drop_table("set_logs")
    op.drop_index("ix_session_logs_one_in_progress", table_name="session_logs")
    op.drop_table("session_logs")
