"""Session and context management for MCP server.

Provides ContextVar-based current user tracking and an async DB session
helper with automatic commit/rollback.
"""

from contextvars import ContextVar
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session
from app.models.user import User

_current_user: ContextVar[User | None] = ContextVar("current_user", default=None)


def get_current_user() -> User | None:
    return _current_user.get()


def set_current_user(user: User | None) -> None:
    _current_user.set(user)


@asynccontextmanager
async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    async with async_session() as session:
        try:
            yield session
            # Commit unconditionally at normal request end. After a flush the
            # pending-change collections (new/dirty/deleted) are empty even
            # though flushed writes are not yet persistent, so gating the
            # commit on them silently discards flushed work. A commit with no
            # pending writes only ends the transaction.
            await session.commit()
        except Exception:
            await session.rollback()
            raise
