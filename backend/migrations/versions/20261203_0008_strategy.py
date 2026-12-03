"""Strategist mode: the plan strategy on blocks, three-column compare ratings (TASK-012)

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-03 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: str | Sequence[str] | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    with op.batch_alter_table("plan_blocks") as batch:
        batch.add_column(sa.Column("strategy", JSON, nullable=True))
    with op.batch_alter_table("planner_ratings") as batch:
        batch.add_column(sa.Column("strategist_plan_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("strategist_rating", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("strategy", JSON, nullable=True))
        batch.alter_column(
            "preferred", existing_type=sa.String(length=8), type_=sa.String(length=16)
        )


def downgrade() -> None:
    with op.batch_alter_table("planner_ratings") as batch:
        batch.alter_column(
            "preferred", existing_type=sa.String(length=16), type_=sa.String(length=8)
        )
        batch.drop_column("strategy")
        batch.drop_column("strategist_rating")
        batch.drop_column("strategist_plan_id")
    with op.batch_alter_table("plan_blocks") as batch:
        batch.drop_column("strategy")
