"""Tests for mcp_server.session module."""

import pytest

from mcp_server.session import get_current_user, set_current_user, get_db_session


def test_current_user_default_is_none():
    assert get_current_user() is None


def test_set_and_get_current_user():
    class FakeUser:
        id = "test-id"
        username = "tester"

    set_current_user(FakeUser())
    assert get_current_user() is not None
    assert get_current_user().username == "tester"


def test_clear_current_user():
    class FakeUser:
        id = "test-id"
        username = "tester"

    set_current_user(FakeUser())
    set_current_user(None)
    assert get_current_user() is None


@pytest.mark.asyncio
async def test_get_db_session():
    async with get_db_session() as db:
        assert db is not None


@pytest.mark.asyncio
async def test_get_db_session_rollback_on_exception():
    """get_db_session 在异常时应执行 rollback 并重新抛出。"""
    with pytest.raises(ValueError, match="test error"):
        async with get_db_session() as db:
            raise ValueError("test error")


# --- get_db_session commit semantics ---------------------------------------
#
# The acceptance for MCP transaction handling requires two INDEPENDENT
# sessions over a shared database: a write flushed inside get_db_session must
# be visible to a fresh session after the request ends, and an exception must
# leave nothing behind. A file-backed SQLite database gives each session its
# own connection, so uncommitted data stays invisible to the second session.

import uuid

import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
import mcp_server.session as session_module
from app.core.database import Base
from app.models.project import Project


@pytest_asyncio.fixture
async def shared_db(tmp_path, monkeypatch):
    """Bind mcp_server.session to a file-backed SQLite DB; yield a factory."""
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/mcp-session.db")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(session_module, "async_session", factory)
    yield factory
    await engine.dispose()


def _project(owner_id) -> Project:
    return Project(
        name=f"P-{uuid.uuid4().hex[:8]}",
        key=f"P{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner_id,
    )


@pytest.mark.asyncio
async def test_flushed_create_persists_after_request(shared_db, seed_user):
    async with get_db_session() as db:
        db.add(_project(seed_user.id))
        await db.flush()

    async with shared_db() as verifier:
        count = len((await verifier.execute(select(Project))).scalars().all())
        assert count == 1


@pytest.mark.asyncio
async def test_flushed_update_persists_after_request(shared_db, seed_user):
    async with shared_db() as setup:
        project = _project(seed_user.id)
        setup.add(project)
        await setup.commit()
        project_id = project.id

    async with get_db_session() as db:
        project = await db.get(Project, project_id)
        project.name = "Renamed"
        await db.flush()

    async with shared_db() as verifier:
        assert (await verifier.get(Project, project_id)).name == "Renamed"


@pytest.mark.asyncio
async def test_flushed_delete_persists_after_request(shared_db, seed_user):
    async with shared_db() as setup:
        project = _project(seed_user.id)
        setup.add(project)
        await setup.commit()
        project_id = project.id

    async with get_db_session() as db:
        project = await db.get(Project, project_id)
        await db.delete(project)
        await db.flush()

    async with shared_db() as verifier:
        assert await verifier.get(Project, project_id) is None


@pytest.mark.asyncio
async def test_exception_after_flush_leaves_no_changes(shared_db, seed_user):
    async with shared_db() as setup:
        project = _project(seed_user.id)
        setup.add(project)
        await setup.commit()
        original_name = project.name
        project_id = project.id

    with pytest.raises(RuntimeError, match="boom"):
        async with get_db_session() as db:
            loaded = await db.get(Project, project_id)
            loaded.name = "Must Not Persist"
            await db.flush()
            raise RuntimeError("boom")

    async with shared_db() as verifier:
        assert (await verifier.get(Project, project_id)).name == original_name
        count = len((await verifier.execute(select(Project))).scalars().all())
        assert count == 1


@pytest.mark.asyncio
async def test_pure_read_produces_no_business_write(shared_db, seed_user):
    async with shared_db() as setup:
        project = _project(seed_user.id)
        setup.add(project)
        await setup.commit()
        project_id = project.id

    async with get_db_session() as db:
        await db.execute(select(Project).where(Project.id == project_id))

    async with shared_db() as verifier:
        row = await verifier.get(Project, project_id)
        assert row is not None
        # The read-only request must not have created, moved, or duplicated data.
        count = len((await verifier.execute(select(Project))).scalars().all())
        assert count == 1
