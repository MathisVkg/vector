"""Goal profiles (TASK-014): the profile's default goal, the block's goal, goal tester ratings

The profile's default goal is filled from its goal mode (rules 0.4.0 `goals.from_goal_mode`):
general_fitness → general_fitness, climbing_complement → alongside_climbing. Old blocks keep
`goal_id` empty: they continue as General fitness with their stored presets.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-04 09:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | Sequence[str] | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FROM_GOAL_MODE = {
    "general_fitness": "general_fitness",
    "climbing_complement": "alongside_climbing",
}


def upgrade() -> None:
    with op.batch_alter_table("profiles") as batch:
        batch.add_column(sa.Column("goal_id", sa.String(length=40), nullable=True))
    profiles = sa.table(
        "profiles", sa.column("goal_mode", sa.String), sa.column("goal_id", sa.String)
    )
    for mode, goal in FROM_GOAL_MODE.items():
        op.execute(profiles.update().where(profiles.c.goal_mode == mode).values(goal_id=goal))
    with op.batch_alter_table("plan_blocks") as batch:
        batch.add_column(sa.Column("goal_id", sa.String(length=40), nullable=True))
    with op.batch_alter_table("planner_ratings") as batch:
        batch.add_column(sa.Column("goal_id", sa.String(length=40), nullable=True))
        batch.add_column(sa.Column("plan_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("rating", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("planner_ratings") as batch:
        batch.drop_column("rating")
        batch.drop_column("plan_id")
        batch.drop_column("goal_id")
    with op.batch_alter_table("plan_blocks") as batch:
        batch.drop_column("goal_id")
    with op.batch_alter_table("profiles") as batch:
        batch.drop_column("goal_id")
