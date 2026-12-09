"""Today's date for planning, started weeks, plan statuses and the break rule.

TASK-016: one function, so tests can pin the day; the planner never reads the system clock
itself. TASK-017: "today" is the user's day, in their time zone (profile `timezone`, default
Europe/Brussels), not the server's: a server in UTC is a day behind for an hour or two around
midnight.
"""

import uuid
from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

DEFAULT_TIMEZONE = "Europe/Brussels"


def zone(tz: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(tz or DEFAULT_TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(DEFAULT_TIMEZONE)


def valid_timezone(tz: str) -> bool:
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    return True


def today(tz: str | None = None) -> date:
    """Today in the time zone `tz` (None: the default one)."""
    return datetime.now(zone(tz)).date()


async def user_timezone(session: AsyncSession, user_id: uuid.UUID) -> str | None:
    from app.profiles.tables import Profile  # no import cycle at module load

    return await session.scalar(select(Profile.timezone).where(Profile.user_id == user_id))


async def today_for(session: AsyncSession, user_id: uuid.UUID) -> date:
    """`clock.today(user)`: today in the user's time zone."""
    return today(await user_timezone(session, user_id))
