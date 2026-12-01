"""SQLAlchemy 2 engines, session factories and the declarative base.

The catalogue sync and the read-only catalogue API use the sync engine. Auth (FastAPI-Users),
profiles and setups use the async engine, because the FastAPI-Users database adapters are async.
Both point at the same database (`DATABASE_URL`).
"""

from collections.abc import AsyncIterator, Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.config import get_settings


class Base(DeclarativeBase):
    """Base class for all ORM models."""


@lru_cache
def get_engine() -> Engine:
    return create_engine(get_settings().DATABASE_URL, pool_pre_ping=True)


@lru_cache
def get_sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)


def get_session() -> Iterator[Session]:
    """FastAPI dependency yielding a database session."""
    session = get_sessionmaker()()
    try:
        yield session
    finally:
        session.close()


def async_url(url: str) -> str:
    """The async driver for the same database: psycopg 3 is async-capable; SQLite uses aiosqlite."""
    if url.startswith("sqlite:"):
        return "sqlite+aiosqlite:" + url.removeprefix("sqlite:")
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url.removeprefix("postgresql://")
    return url


@lru_cache
def get_async_engine() -> AsyncEngine:
    url = async_url(get_settings().DATABASE_URL)
    if url.startswith("sqlite"):
        # Tests: no pooled connections shared between event loops; foreign keys on, like PostgreSQL.
        engine = create_async_engine(url, poolclass=NullPool)
        event.listen(
            engine.sync_engine, "connect", lambda conn, _: conn.execute("PRAGMA foreign_keys=ON")
        )
        return engine
    return create_async_engine(url, pool_pre_ping=True)


@lru_cache
def get_async_sessionmaker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_async_engine(), expire_on_commit=False)


async def get_async_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency yielding an async session (one per request)."""
    async with get_async_sessionmaker()() as session:
        yield session
