"""Rest choices, time zone, plan statuses Done / Ended (TASK-017)

- profiles: `rest_mode` ("Rest times": planned | shorter | longer, default planned) and
  `timezone` (null: not set yet, Europe/Brussels applies);
- user_exercise_rest: the rest a user chose for an exercise (display and timer only);
- session_logs.changed_at: a set of a finished session was edited or deleted afterwards;
- plan statuses: an active plan of a past week becomes `done` (every planned session logged) or
  `ended`. Data only; no plan, session or set log is deleted or changed otherwise. "Past" uses
  today in Europe/Brussels (no user has a time zone yet). Plans of this week and later weeks are
  left as they are (a later week still "active" shows as Planned in the app).

The downgrade drops the new columns and table and turns `done` / `ended` back into `active`
(`archived` when the week already has an active plan).

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-10 09:00:00
"""

from collections.abc import Sequence
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from alembic import op
from fastapi_users_db_sqlalchemy.generics import GUID, TIMESTAMPAware

revision: str = "0011"
down_revision: str | Sequence[str] | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("profiles") as batch:
        batch.add_column(
            sa.Column("rest_mode", sa.String(8), nullable=False, server_default="planned")
        )
        batch.add_column(sa.Column("timezone", sa.String(64), nullable=True))
    op.create_table(
        "user_exercise_rest",
        sa.Column(
            "user_id", GUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
        ),  # fmt: skip
        sa.Column(
            "exercise_id",
            sa.String(64),
            sa.ForeignKey("exercises.id", ondelete="CASCADE"),
            primary_key=True,
        ),  # fmt: skip
        sa.Column("rest_sec", sa.Integer(), nullable=False),
    )
    with op.batch_alter_table("session_logs") as batch:
        batch.add_column(sa.Column("changed_at", TIMESTAMPAware(timezone=True), nullable=True))
    settle_past_plans(op.get_bind(), datetime.now(ZoneInfo("Europe/Brussels")).date())


def settle_past_plans(conn, today: date) -> dict[int, str]:
    """Active plans of weeks that ended before `today` → done / ended. Returns {plan id: status}."""
    plans = sa.table(
        "plans", sa.column("id", sa.Integer), sa.column("status", sa.String),
        sa.column("week_start", sa.Date),
    )  # fmt: skip
    sessions = sa.table("plan_sessions", sa.column("id", sa.Integer), sa.column("plan_id"))
    logs = sa.table(
        "session_logs", sa.column("plan_id"), sa.column("plan_session_id"),
        sa.column("status", sa.String),
    )  # fmt: skip
    this_monday = today - timedelta(days=today.weekday())
    past = (
        conn.execute(
            sa.select(plans.c.id).where(
                plans.c.status == "active", plans.c.week_start < this_monday
            )
        )
        .scalars()
        .all()
    )
    out: dict[int, str] = {}
    for pid in past:
        planned = conn.execute(
            sa.select(sa.func.count()).select_from(sessions).where(sessions.c.plan_id == pid)
        ).scalar_one()
        done = conn.execute(
            sa.select(sa.func.count(sa.distinct(logs.c.plan_session_id))).where(
                logs.c.plan_id == pid, logs.c.status == "completed"
            )
        ).scalar_one()
        out[pid] = "done" if planned and done >= planned else "ended"
        conn.execute(plans.update().where(plans.c.id == pid).values(status=out[pid]))
    return out


def downgrade() -> None:
    # done / ended → active again, except where the week has an active plan already (a plan
    # replaced with logs): that one becomes archived, as before 0011 (one active plan per week)
    conn = op.get_bind()
    plans = sa.table(
        "plans", sa.column("id", sa.Integer), sa.column("user_id"), sa.column("status", sa.String),
        sa.column("week_start", sa.Date),
    )  # fmt: skip
    rows = conn.execute(
        sa.select(plans.c.id, plans.c.user_id, plans.c.week_start)
        .where(plans.c.status.in_(["done", "ended"]))
        .order_by(plans.c.id.desc())
    ).all()
    taken = {
        (u, w)
        for u, w in conn.execute(
            sa.select(plans.c.user_id, plans.c.week_start).where(plans.c.status == "active")
        ).all()
    }
    for pid, user_id, week in rows:
        status = "archived" if (user_id, week) in taken else "active"
        taken.add((user_id, week))
        conn.execute(plans.update().where(plans.c.id == pid).values(status=status))
    with op.batch_alter_table("session_logs") as batch:
        batch.drop_column("changed_at")
    op.drop_table("user_exercise_rest")
    with op.batch_alter_table("profiles") as batch:
        batch.drop_column("timezone")
        batch.drop_column("rest_mode")
