"""Async SQLAlchemy database setup."""

from collections.abc import AsyncGenerator

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.core.config import get_settings

settings = get_settings()

_is_sqlite = settings.database.url.startswith("sqlite")

_engine_kwargs: dict = {
    "echo": settings.database.echo,
}
if _is_sqlite:
    _engine_kwargs["connect_args"] = {"check_same_thread": False}
else:
    _engine_kwargs["pool_size"] = settings.database.pool_size
    _engine_kwargs["max_overflow"] = settings.database.max_overflow
    _engine_kwargs["pool_pre_ping"] = settings.database.pool_pre_ping
    _engine_kwargs["pool_recycle"] = settings.database.pool_recycle

engine = create_async_engine(settings.database.url, **_engine_kwargs)


if _is_sqlite:
    @event.listens_for(engine.sync_engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        # WAL + 64 MB page cache trades durability latency for the concurrent
        # read/write throughput the dev/test SQLite setup needs. The second
        # argument is required by SQLAlchemy's connect event signature.
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA cache_size=-64000")
        cursor.close()

async_session = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    pass


async def init_db() -> None:
    """Create tables only for SQLite development; production uses Alembic."""
    if not _is_sqlite:
        return
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with async_session() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
