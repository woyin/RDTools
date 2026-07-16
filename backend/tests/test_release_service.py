"""Tests for ReleaseService."""
from __future__ import annotations

import uuid

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.core.database import Base
from app.models.project import Project
from app.models.release import Release
from app.models.user import User
from app.releases.schemas import ReleaseCreate, ReleaseItemCreate
from app.releases.service import ReleaseService
from tests.fixtures.models import create_test_project, create_test_user


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite://", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        await session.close()
        await engine.dispose()


@pytest_asyncio.fixture
async def seed_user(db_session: AsyncSession) -> User:
    user = create_test_user()
    db_session.add(user)
    await db_session.flush()
    return user


@pytest_asyncio.fixture
async def seed_project(db_session: AsyncSession, seed_user: User) -> Project:
    project = create_test_project(owner_id=seed_user.id)
    db_session.add(project)
    await db_session.flush()
    return project


@pytest.mark.asyncio
async def test_create_release(db_session, seed_project):
    service = ReleaseService(db_session)
    data = ReleaseCreate(
        project_id=seed_project.id,
        name="Sprint 1",
        version="1.0.0",
    )
    release = await service.create_release(data)
    assert release.id is not None
    assert release.name == "Sprint 1"
    assert release.version == "1.0.0"
    assert release.project_id == seed_project.id


@pytest.mark.asyncio
async def test_get_release(db_session, seed_project):
    service = ReleaseService(db_session)
    data = ReleaseCreate(project_id=seed_project.id, name="Test", version="1.0")
    created = await service.create_release(data)
    fetched = await service.get_release(created.id)
    assert fetched.id == created.id
    assert fetched.name == "Test"


@pytest.mark.asyncio
async def test_get_release_not_found(db_session):
    service = ReleaseService(db_session)
    with pytest.raises(HTTPException) as exc:
        await service.get_release(uuid.uuid4())
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_list_releases(db_session, seed_project):
    service = ReleaseService(db_session)
    for i in range(3):
        data = ReleaseCreate(project_id=seed_project.id, name=f"Release {i}", version="1.0")
        await service.create_release(data)
    releases = await service.list_releases(project_id=seed_project.id)
    assert len(releases) == 3


@pytest.mark.asyncio
async def test_list_releases_empty(db_session, seed_project):
    service = ReleaseService(db_session)
    releases = await service.list_releases(project_id=seed_project.id)
    assert releases == []


@pytest.mark.asyncio
async def test_delete_release(db_session, seed_project):
    service = ReleaseService(db_session)
    data = ReleaseCreate(project_id=seed_project.id, name="Delete", version="1.0")
    created = await service.create_release(data)
    await service.delete_release(created.id)
    with pytest.raises(HTTPException):
        await service.get_release(created.id)


@pytest.mark.asyncio
async def test_list_release_items_empty(db_session, seed_project):
    service = ReleaseService(db_session)
    data = ReleaseCreate(project_id=seed_project.id, name="Test", version="1.0")
    release = await service.create_release(data)
    items = await service.list_release_items(release.id)
    assert items == []
