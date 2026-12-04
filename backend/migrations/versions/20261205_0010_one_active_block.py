"""One active block per user (TASK-015)

Starting a block did not archive the earlier one, so a user could have several "active" blocks:
deleting the newest showed the next one ("the block is still there"). This keeps each user's
newest active block and archives the others. Data only: no column changes; archived blocks and
their weeks and logs stay readable. The downgrade changes nothing (the earlier statuses are not
needed by any code).

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-05 09:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | Sequence[str] | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    archive_extra_active_blocks(op.get_bind())


def archive_extra_active_blocks(conn) -> None:
    """Archive every active block that has a newer active block of the same user."""
    blocks = sa.table(
        "plan_blocks", sa.column("id", sa.Integer), sa.column("user_id"),
        sa.column("status", sa.String),
    )  # fmt: skip
    newer = blocks.alias("newer")
    has_newer = (
        sa.select(newer.c.id)
        .where(
            newer.c.user_id == blocks.c.user_id,
            newer.c.status == "active",
            newer.c.id > blocks.c.id,
        )
        .exists()
    )
    conn.execute(
        blocks.update().where(blocks.c.status == "active", has_newer).values(status="archived")
    )


def downgrade() -> None:
    pass
