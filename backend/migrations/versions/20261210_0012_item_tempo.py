"""Plan item tempo note (TASK-019, rules 0.5.0)

- plan_items.tempo: the dosing's tempo note `{eccentric, pause}` (seconds; leg endurance, or
  strength work with light weights). Nullable: every existing plan item keeps null, so plans,
  blocks and logs made before 0.5.0 are unchanged.

The downgrade drops the column.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-10 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0012"
down_revision: str | Sequence[str] | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JsonType = sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    with op.batch_alter_table("plan_items") as batch:
        batch.add_column(sa.Column("tempo", JsonType, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("plan_items") as batch:
        batch.drop_column("tempo")
