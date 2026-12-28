"""TASK-026: a setup per plan and per block, and archived setups.

Schema:
- `equipment_setups.archived_at` (NULL on existing rows: nothing is archived).
- `plan_blocks.setup_id` (new): the setup the block is planned for; its next weeks keep it.
  `plans.setup_id` exists since 0004.

Data (references only; no item, session, log, input snapshot or block option changes):
- `plans.setup_id` where it is NULL: the setup of the plan's own input snapshot when that setup
  still exists and is the same user's, otherwise the user's current default setup.
- `plan_blocks.setup_id`: the setup of the block's first week that has one, otherwise the
  user's current default. A user without a setup keeps NULL.

Prints the number of rows filled. The downgrade drops the two columns; the filled
`plans.setup_id` values stay (they are valid there too).

Revision ID: 0016
Revises: 0015
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from fastapi_users_db_sqlalchemy.generics import GUID, TIMESTAMPAware
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0016"
down_revision: str | Sequence[str] | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(JSONB(), "postgresql")

setups = sa.table(
    "equipment_setups",
    sa.column("id", sa.Integer), sa.column("user_id", GUID()), sa.column("is_active", sa.Boolean),
)  # fmt: skip
plans = sa.table(
    "plans",
    sa.column("id", sa.Integer), sa.column("user_id", GUID()), sa.column("setup_id", sa.Integer),
    sa.column("inputs", JSON), sa.column("block_id", sa.Integer),
    sa.column("week_index", sa.Integer), sa.column("week_start", sa.Date),
)  # fmt: skip
blocks = sa.table(
    "plan_blocks",
    sa.column("id", sa.Integer), sa.column("user_id", GUID()), sa.column("setup_id", sa.Integer),
)  # fmt: skip


def upgrade() -> None:
    conn = op.get_bind()
    with op.batch_alter_table("equipment_setups") as batch:
        batch.add_column(sa.Column("archived_at", TIMESTAMPAware(timezone=True), nullable=True))
    with op.batch_alter_table("plan_blocks") as batch:
        batch.add_column(sa.Column("setup_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_plan_blocks_setup_id", "equipment_setups", ["setup_id"], ["id"], ondelete="SET NULL"
        )

    owner: dict[int, object] = {}  # setup id -> user
    default: dict[object, int] = {}  # user -> the default setup
    for s in conn.execute(sa.select(setups)):
        owner[s.id] = s.user_id
        if s.is_active:
            default[s.user_id] = s.id

    total = conn.execute(sa.select(sa.func.count()).select_from(plans)).scalar() or 0
    known = by_default = 0
    empty = conn.execute(
        sa.select(plans.c.id, plans.c.user_id, plans.c.inputs).where(plans.c.setup_id.is_(None))
    ).all()
    for p in empty:
        snapshot = (p.inputs or {}).get("setup_id")
        if snapshot is not None and owner.get(snapshot) == p.user_id:
            setup_id = snapshot
            known += 1
        elif p.user_id in default:
            setup_id = default[p.user_id]
            by_default += 1
        else:
            continue
        conn.execute(sa.update(plans).where(plans.c.id == p.id).values(setup_id=setup_id))

    first: dict[int, int] = {}  # block -> the setup of its first week that has one
    for w in conn.execute(
        sa.select(plans.c.block_id, plans.c.setup_id)
        .where(plans.c.block_id.is_not(None), plans.c.setup_id.is_not(None))
        .order_by(plans.c.block_id, plans.c.week_index, plans.c.week_start, plans.c.id)
    ):
        first.setdefault(w.block_id, w.setup_id)
    all_blocks = conn.execute(sa.select(blocks.c.id, blocks.c.user_id)).all()
    from_week = from_default = 0
    for b in all_blocks:
        setup_id = first.get(b.id)
        if setup_id is not None:
            from_week += 1
        elif b.user_id in default:
            setup_id = default[b.user_id]
            from_default += 1
        else:
            continue
        conn.execute(sa.update(blocks).where(blocks.c.id == b.id).values(setup_id=setup_id))

    print(
        f"0016: {total} plan(s): {total - len(empty)} already had their setup, {known} filled "
        f"from the plan's snapshot, {by_default} with the default setup, "
        f"{len(empty) - known - by_default} left empty (no setup); {len(all_blocks)} block(s): "
        f"{from_week} filled from their weeks, {from_default} with the default setup, "
        f"{len(all_blocks) - from_week - from_default} left empty"
    )


def downgrade() -> None:
    with op.batch_alter_table("plan_blocks") as batch:
        batch.drop_constraint("fk_plan_blocks_setup_id", type_="foreignkey")
        batch.drop_column("setup_id")
    with op.batch_alter_table("equipment_setups") as batch:
        batch.drop_column("archived_at")
