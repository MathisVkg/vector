"""LLMPlanner blocks, planner jobs, compare ratings; plan links and meta (TASK-011)

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-03 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from fastapi_users_db_sqlalchemy.generics import GUID, TIMESTAMPAware
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | Sequence[str] | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.create_table(
        "plan_blocks",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", GUID(), nullable=False),
        sa.Column("goal", sa.String(length=1000), nullable=False),
        sa.Column("start_week", sa.Date(), nullable=False),
        sa.Column("weeks", sa.Integer(), nullable=False),
        sa.Column("outline", JSON, nullable=False),
        sa.Column("options", JSON, nullable=False),
        sa.Column("planner", sa.String(length=16), nullable=False),
        sa.Column("model", sa.String(length=200), nullable=False),
        sa.Column("prompt_versions", JSON, nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_at", TIMESTAMPAware(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_plan_blocks_user_id"), "plan_blocks", ["user_id"])

    op.create_table(
        "planner_jobs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", GUID(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("request", JSON, nullable=False),
        sa.Column("steps", JSON, nullable=False),
        sa.Column("result", JSON, nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", TIMESTAMPAware(timezone=True), nullable=False),
        sa.Column("started_at", TIMESTAMPAware(timezone=True), nullable=True),
        sa.Column("finished_at", TIMESTAMPAware(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_planner_jobs_user_id"), "planner_jobs", ["user_id"])
    op.create_index(
        "ix_planner_jobs_one_running",
        "planner_jobs",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running')"),
        sqlite_where=sa.text("status IN ('queued', 'running')"),
    )

    op.create_table(
        "planner_ratings",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", GUID(), nullable=False),
        sa.Column("job_id", sa.Integer(), nullable=True),
        sa.Column("rule_plan_id", sa.Integer(), nullable=True),
        sa.Column("llm_plan_id", sa.Integer(), nullable=True),
        sa.Column("preferred", sa.String(length=8), nullable=False),
        sa.Column("rule_rating", sa.Integer(), nullable=True),
        sa.Column("llm_rating", sa.Integer(), nullable=True),
        sa.Column("note", sa.String(length=1000), nullable=True),
        sa.Column("created_at", TIMESTAMPAware(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["job_id"], ["planner_jobs.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_planner_ratings_user_id"), "planner_ratings", ["user_id"])
    op.create_index(op.f("ix_planner_ratings_job_id"), "planner_ratings", ["job_id"])

    with op.batch_alter_table("plans") as batch:
        batch.add_column(sa.Column("block_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("week_index", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("planner_meta", JSON, nullable=True))
        batch.create_index(batch.f("ix_plans_block_id"), ["block_id"])
        batch.create_foreign_key(
            "fk_plans_block_id", "plan_blocks", ["block_id"], ["id"], ondelete="CASCADE"
        )
    with op.batch_alter_table("plan_sessions") as batch:
        batch.add_column(sa.Column("title", sa.String(length=40), nullable=True))
        batch.add_column(sa.Column("focus", sa.String(length=80), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("plan_sessions") as batch:
        batch.drop_column("focus")
        batch.drop_column("title")
    with op.batch_alter_table("plans") as batch:
        batch.drop_constraint("fk_plans_block_id", type_="foreignkey")
        batch.drop_index(batch.f("ix_plans_block_id"))
        batch.drop_column("planner_meta")
        batch.drop_column("week_index")
        batch.drop_column("block_id")
    op.drop_table("planner_ratings")
    op.drop_index("ix_planner_jobs_one_running", table_name="planner_jobs")
    op.drop_table("planner_jobs")
    op.drop_table("plan_blocks")
