"""Keep `llm_calls` small: the last 30 days and at most 2,000 rows.

Runs at startup and then once a day (`run_daily`, started by the app lifespan).
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_async_sessionmaker
from app.llm_gateway.tables import LlmCall

logger = logging.getLogger(__name__)

MAX_AGE = timedelta(days=30)
MAX_ROWS = 2000
INTERVAL_S = 24 * 3600


async def prune_calls(session: AsyncSession, now: datetime | None = None) -> int:
    """Delete calls older than 30 days, then the oldest beyond 2,000. Returns rows deleted."""
    now = now or datetime.now(UTC)
    deleted = await session.execute(delete(LlmCall).where(LlmCall.created_at < now - MAX_AGE))
    total = deleted.rowcount or 0
    count = await session.scalar(select(func.count()).select_from(LlmCall)) or 0
    if count > MAX_ROWS:
        # id of the newest row that has to go: everything up to it is deleted.
        cutoff = await session.scalar(
            select(LlmCall.id).order_by(LlmCall.id.desc()).offset(MAX_ROWS).limit(1)
        )
        if cutoff is not None:
            extra = await session.execute(delete(LlmCall).where(LlmCall.id <= cutoff))
            total += extra.rowcount or 0
    await session.commit()
    return total


async def prune_once() -> None:
    try:
        async with get_async_sessionmaker()() as session:
            n = await prune_calls(session)
        if n:
            logger.info("Pruned %d old LLM call log rows", n)
    except Exception:  # e.g. migrations not applied yet: the app keeps running
        logger.exception("Pruning the LLM call log failed")


async def run_daily() -> None:
    """Prune every 24 h, until cancelled (the startup prune is awaited by the lifespan, so no
    database work is in flight when a short-lived app shuts down)."""
    while True:
        await asyncio.sleep(INTERVAL_S)
        await prune_once()
