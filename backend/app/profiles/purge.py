"""TASK-023: delete closed accounts for good once their 7 days have passed.

A closed account (`users.deleted_at`) is disabled at once and kept until `purge_after`, so the
admin can restore it. After that this job deletes the user; every row that belongs to them goes
with it (`ON DELETE CASCADE` on every user-owned table, and on to their children: plan
sessions, items, set logs …). Invites the user created or used keep their history (SET NULL).

Runs at startup and then every hour (`run_hourly`, started by the app lifespan): one process
(one uvicorn worker), so no two runs overlap. The log line has the user id and row counts only,
no personal data.
"""

import asyncio
import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import Table, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import Base, get_async_sessionmaker
from app.profiles.tables import User

logger = logging.getLogger(__name__)

INTERVAL_S = 3600


def _owned_tables() -> list[Table]:
    """Tables with a `user_id` column that points at users and goes with the user."""
    out = []
    for table in Base.metadata.sorted_tables:
        col = table.columns.get("user_id")
        if col is None:
            continue
        for fk in col.foreign_keys:
            if fk.column.table.name == "users" and fk.ondelete == "CASCADE":
                out.append(table)
    return out


async def _counts(session: AsyncSession, user_id: uuid.UUID) -> dict[str, int]:
    counts = {}
    for table in _owned_tables():
        n = await session.scalar(
            select(func.count()).select_from(table).where(table.c.user_id == user_id)
        )
        if n:
            counts[table.name] = n
    return counts


async def purge_due(session: AsyncSession, now: datetime | None = None) -> list[uuid.UUID]:
    """Delete every account whose `purge_after` has passed. Returns their ids."""
    now = now or datetime.now(UTC)
    due = (
        await session.scalars(
            select(User.id).where(User.deleted_at.is_not(None), User.purge_after <= now)
        )
    ).all()
    for user_id in due:
        counts = await _counts(session, user_id)
        await session.execute(delete(User).where(User.id == user_id))
        await session.commit()
        logger.info("Purged closed account %s: %s", user_id, counts or "no rows")
    return list(due)


async def purge_once() -> None:
    try:
        async with get_async_sessionmaker()() as session:
            await purge_due(session)
    except Exception:  # e.g. migrations not applied yet: the app keeps running
        logger.exception("Purging closed accounts failed")


async def run_hourly() -> None:
    while True:
        await asyncio.sleep(INTERVAL_S)
        await purge_once()
