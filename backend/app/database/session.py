"""Async engine and session factory for PersonalOS AI.

The application uses ``sqlite+aiosqlite``. On every new connection we set:

- ``foreign_keys=ON``           — SQLite disables FK enforcement by default.
- ``journal_mode=WAL``          — better concurrency for a local app.
- ``synchronous=NORMAL``        — balance durability and speed.
- ``busy_timeout=10000``         — wait up to 5s for write locks.
- ``temp_store=MEMORY``         — keep temporary tables in memory.

The engine and session factory are owned by the FastAPI application state
and disposed in the lifespan shutdown handler.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from sqlalchemy import event
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from ..config import Settings


def _attach_sqlite_pragmas(engine: AsyncEngine) -> None:
    """Install PRAGMA settings on every new SQLite connection."""

    @event.listens_for(engine.sync_engine, "connect")
    def _on_connect(dbapi_connection, _connection_record) -> None:  # noqa: ANN001
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=10000")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA temp_store=MEMORY")
        finally:
            cursor.close()


def create_engine(settings: Settings) -> AsyncEngine:
    """Create an :class:`AsyncEngine` bound to the configured SQLite file."""
    url = f"sqlite+aiosqlite:///{settings.database_path}"
    engine = create_async_engine(
        url,
        echo=False,
        future=True,
        pool_pre_ping=True,
        connect_args={"timeout": 10},
    )
    _attach_sqlite_pragmas(engine)
    return engine


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Return an :class:`async_sessionmaker` bound to the given engine."""
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


@asynccontextmanager
async def session_scope(
    factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    """Transactional scope used by background workers and services.

    Commits on success, rolls back on failure, always closes the session.
    """
    session = factory()
    try:
        yield session
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    finally:
        await session.close()