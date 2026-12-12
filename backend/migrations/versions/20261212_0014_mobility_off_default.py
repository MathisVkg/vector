"""TASK-022: mobility off unless the user chose it.

Data only, no schema change. TASK-021's "Add mobility to this week" (Plan page) sent no
settings, so the API stored the default settings with `enabled: true` in the user's profile.
From then on the Plan sheet opened with mobility (and automatic rest days) already on, although
the user never turned it on there or in Profile.

A profile is reset to off when all of these hold:
- its mobility settings are exactly what that button stored (enabled, all four default areas,
  in sessions, automatic rest days, 15 min);
- no plan of the user (any status) was planned with mobility in its strategy, and no block was
  started with it: an explicit choice in the Plan sheet always leaves one of those.

Only `profiles.mobility` changes (`enabled` → false; the other settings are kept). Plans,
sessions, items and logs are not touched. The ids of the changed profiles are printed.

Downgrade: nothing (an "on" that was never chosen is not restored).

Revision ID: 0014
Revises: 0013
"""

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0014"
down_revision: str | Sequence[str] | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JsonType = sa.JSON().with_variant(JSONB(), "postgresql")

BUTTON_DEFAULT = {
    "enabled": True,
    "areas": ["hamstrings", "lower_back", "hips", "thoracic_shoulders"],
    "in_sessions": True,
    "rest_days": None,
    "rest_min": 15,
}


def _json(value):
    if value is None or isinstance(value, dict | list):
        return value
    return json.loads(value)


def _chose_mobility(conn, user_id) -> bool:
    """A plan or a block of the user planned with mobility on (an explicit choice)."""
    for (inputs,) in conn.execute(
        sa.text("SELECT inputs FROM plans WHERE user_id = :u"), {"u": user_id}
    ):
        strategy = (_json(inputs) or {}).get("strategy") or {}
        if (strategy.get("mobility") or {}).get("enabled"):
            return True
    for (options,) in conn.execute(
        sa.text("SELECT options FROM plan_blocks WHERE user_id = :u"), {"u": user_id}
    ):
        if ((_json(options) or {}).get("mobility") or {}).get("enabled"):
            return True
    return False


def upgrade() -> None:
    conn = op.get_bind()
    rows = conn.execute(
        sa.text("SELECT user_id, mobility FROM profiles WHERE mobility IS NOT NULL")
    ).all()
    changed = []
    for user_id, raw in rows:
        settings = _json(raw)
        if settings != BUTTON_DEFAULT or _chose_mobility(conn, user_id):
            continue
        off = {**settings, "enabled": False}
        update = sa.text("UPDATE profiles SET mobility = :m WHERE user_id = :u").bindparams(
            sa.bindparam("m", type_=JsonType)
        )
        conn.execute(update, {"m": off, "u": user_id})
        changed.append(str(user_id))
    print(f"0014: mobility set to off in {len(changed)} profile(s): {changed}")


def downgrade() -> None:
    pass
