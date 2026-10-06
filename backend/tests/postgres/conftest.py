"""Fixtures for real-PostgreSQL behavior tests (A26).

These tests verify what SQLite cannot: compare-and-set updates, atomic batch
transitions, and migration behavior under two truly independent connections.

They run ONLY against an explicitly provided throwaway test database via
``RDTOOLS_TEST_POSTGRES_URL``. Without it the whole package skips, so the
default SQLite test runs are unaffected. As a second guard the URL must
look like a test database (name containing "test"); anything else is
refused instead of being trusted.

Under pytest-xdist each worker provisions its own throwaway database
(``<base>_gwN``, dropped afterwards) from the shared "postgres"
maintenance database, so workers never fight over one schema.
"""

import asyncio
import os
import re
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.models  # noqa: F401  # register all models on Base
from app.core.database import Base

ENV_VAR = "RDTOOLS_TEST_POSTGRES_URL"


def pytest_collection_modifyitems(config, items):
    """Skip the whole package fast when no explicit test database is set."""
    import os

    if os.environ.get(ENV_VAR):
        return
    skip_marker = pytest.mark.skip(
        reason=f"{ENV_VAR} is not set; PostgreSQL behavior tests need an "
        "explicit throwaway test database"
    )
    for item in items:
        if "tests/postgres/" in str(item.fspath):
            item.add_marker(skip_marker)


def _guarded_test_url() -> str:
    import os

    url = os.environ.get(ENV_VAR, "").strip()
    if not url:
        pytest.skip(f"{ENV_VAR} is not set")
    if not url.startswith("postgresql"):
        raise RuntimeError(
            f"{ENV_VAR} must be a postgresql URL; got a different scheme"
        )
    if not re.search(r"[tT][eE][sS][tT]", url.rsplit("/", 1)[-1]):
        raise RuntimeError(
            f"refusing {ENV_VAR}: the database name must contain 'test' "
            "so a business database can never be targeted by accident"
        )
    return url


@pytest.fixture(scope="session", autouse=True)
def _per_worker_database():
    """One throwaway database per xdist worker (serial runs unaffected).

    All tests in this package rebuild the schema on a shared database, so
    parallel workers need physical isolation, not just transactions. The
    worker database keeps the base name (and with it the "test" guard), is
    created before the worker's first test and dropped (WITH (FORCE),
    PostgreSQL >= 13) afterwards so a crashed run leaves at most an empty
    database behind.
    """
    worker = os.environ.get("PYTEST_XDIST_WORKER")
    if not worker or not os.environ.get(ENV_VAR):
        return
    url = make_url(_guarded_test_url())
    worker_db = f"{url.database}_{worker}".lower()
    admin_url = url.set(database="postgres").render_as_string(hide_password=False)
    worker_url = url.set(database=worker_db).render_as_string(hide_password=False)

    async def _execute(*statements: str) -> None:
        engine = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")
        try:
            async with engine.begin() as conn:
                for statement in statements:
                    await conn.execute(text(statement))
        finally:
            await engine.dispose()

    asyncio.run(
        _execute(
            f'DROP DATABASE IF EXISTS "{worker_db}" WITH (FORCE)',
            f'CREATE DATABASE "{worker_db}"',
        )
    )
    previous = os.environ[ENV_VAR]
    os.environ[ENV_VAR] = worker_url
    yield
    os.environ[ENV_VAR] = previous
    try:
        asyncio.run(_execute(f'DROP DATABASE IF EXISTS "{worker_db}" WITH (FORCE)'))
    except Exception:  # noqa: BLE001 - cleanup is best-effort
        pass


@pytest_asyncio.fixture
async def pg_engine():
    """One engine over the explicit test database with a fresh schema."""
    url = _guarded_test_url()
    engine = create_async_engine(url, pool_pre_ping=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def pg_engine_empty():
    """Engine over an EMPTY database — for migration-chain tests only."""
    url = _guarded_test_url()
    engine = create_async_engine(url, pool_pre_ping=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        # Alembic's own table is not part of application metadata. Keeping it
        # would label a table-less database as already migrated.
        await conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def pg_session(pg_engine) -> AsyncIterator[AsyncSession]:
    """A first independent session/connection."""
    factory = async_sessionmaker(pg_engine, expire_on_commit=False)
    async with factory() as session:
        yield session


@pytest_asyncio.fixture
async def pg_session_factory(pg_engine):
    """Factory for additional INDEPENDENT connections inside one test."""
    factory = async_sessionmaker(pg_engine, expire_on_commit=False)

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def make() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session

    return make
