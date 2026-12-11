"""Plan statuses as the user sees them (TASK-017).

Stored: draft | active | done | ended | archived (see `tables.PLAN_STATUSES`). Shown: a stored
`active` plan of a later week is "planned", of a past week "done" or "ended" (until `settle`
writes that down). Only one plan per user and week is active (a unique index).
"""

import uuid
from datetime import date, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.plans.tables import Plan, PlanSessionRow
from app.tracking.tables import SessionLog

STATES = ("draft", "planned", "active", "done", "ended", "archived")


def monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def past_status(sessions: int, completed: int) -> str:
    """A finished week: done when every planned session was logged, else ended."""
    return "done" if sessions and completed >= sessions else "ended"


def state(status: str, week_start: date, today: date, sessions: int, completed: int) -> str:
    """What the app shows for a plan on `today` (the user's today)."""
    if status != "active":
        return status
    if week_start > monday(today):
        return "planned"
    if week_start < monday(today):
        return past_status(sessions, completed)
    return "active"


async def settle(session: AsyncSession, user_id: uuid.UUID, today: date) -> int:
    """Write down the past weeks: active plans of weeks before this one → done / ended.
    Returns how many changed (the caller commits)."""
    past = (
        await session.scalars(
            select(Plan.id).where(
                Plan.user_id == user_id, Plan.status == "active", Plan.week_start < monday(today)
            )
        )
    ).all()
    if not past:
        return 0
    planned = dict(
        (
            await session.execute(
                select(PlanSessionRow.plan_id, func.count())
                .where(PlanSessionRow.plan_id.in_(past), PlanSessionRow.length_min.is_(None))
                .group_by(PlanSessionRow.plan_id)
            )
        ).all()
    )
    done = dict(
        (
            await session.execute(
                select(SessionLog.plan_id, func.count(func.distinct(SessionLog.plan_session_id)))
                .where(
                    SessionLog.plan_id.in_(past),
                    SessionLog.status == "completed",
                    SessionLog.kind == "training",  # TASK-021: rest-day mobility doesn't count
                )
                .group_by(SessionLog.plan_id)
            )
        ).all()
    )
    for pid in past:
        await session.execute(
            update(Plan)
            .where(Plan.id == pid)
            .values(status=past_status(planned.get(pid, 0), done.get(pid, 0)))
        )
    return len(past)
