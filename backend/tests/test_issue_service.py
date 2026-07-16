"""Tests for IssueService."""
from __future__ import annotations

import uuid

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.core.database import Base
from app.issues.schemas import IssueCreate
from app.issues.service import IssueService
from app.models.issue import Issue, IssuePriority, IssueStatus, IssueType
from app.models.project import Project
from app.models.user import User
from tests.fixtures.models import create_test_issue, create_test_project, create_test_user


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
async def test_create_issue(db_session, seed_project, seed_user):
    service = IssueService(db_session)
    data = IssueCreate(
        project_id=seed_project.id,
        summary="Test issue summary",
        issue_type=IssueType.bug,
        priority=IssuePriority.high,
    )
    issue = await service.create_issue(data, reporter_id=seed_user.id)
    assert issue.id is not None
    assert issue.issue_key.startswith(seed_project.key)
    assert issue.summary == "Test issue summary"
    assert issue.reporter_id == seed_user.id
    assert issue.priority == "high"


@pytest.mark.asyncio
async def test_get_issue(db_session, seed_project, seed_user):
    service = IssueService(db_session)
    data = IssueCreate(project_id=seed_project.id, summary="Find me")
    created = await service.create_issue(data, reporter_id=seed_user.id)
    fetched = await service.get_issue(created.id)
    assert fetched.id == created.id
    assert fetched.summary == "Find me"


@pytest.mark.asyncio
async def test_get_issue_not_found(db_session):
    service = IssueService(db_session)
    with pytest.raises(HTTPException) as exc:
        await service.get_issue(uuid.uuid4())
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_list_issues(db_session, seed_project, seed_user):
    service = IssueService(db_session)
    for i in range(3):
        data = IssueCreate(project_id=seed_project.id, summary=f"Issue {i}")
        await service.create_issue(data, reporter_id=seed_user.id)
    issues = await service.list_issues(project_id=seed_project.id)
    assert len(issues) == 3


@pytest.mark.asyncio
async def test_list_issues_empty(db_session, seed_project):
    service = IssueService(db_session)
    issues = await service.list_issues(project_id=seed_project.id)
    assert issues == []


@pytest.mark.asyncio
async def test_list_issues_pagination(db_session, seed_project, seed_user):
    service = IssueService(db_session)
    for i in range(5):
        data = IssueCreate(project_id=seed_project.id, summary=f"Issue {i}")
        await service.create_issue(data, reporter_id=seed_user.id)
    issues = await service.list_issues(project_id=seed_project.id, skip=2, limit=2)
    assert len(issues) == 2


@pytest.mark.asyncio
async def test_delete_issue(db_session, seed_project, seed_user):
    service = IssueService(db_session)
    data = IssueCreate(project_id=seed_project.id, summary="Delete me")
    created = await service.create_issue(data, reporter_id=seed_user.id)
    await service.delete_issue(created.id)
    with pytest.raises(HTTPException):
        await service.get_issue(created.id)
