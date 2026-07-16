"""Tests for ApprovalService."""
from __future__ import annotations

import uuid

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.approvals.schemas import ApprovalCreate, ApprovalDecision
from app.approvals.service import ApprovalService
from app.core.database import Base
from app.models.approval import ApprovalRequest, ApprovalStatus
from app.models.project import Project
from app.models.user import User
from tests.fixtures.models import create_test_approval, create_test_project, create_test_user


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
async def test_create_approval(db_session, seed_project, seed_user):
    service = ApprovalService(db_session)
    data = ApprovalCreate(
        project_id=seed_project.id,
        title="Test approval request",
    )
    approval = await service.create_approval(data, requester_id=seed_user.id)
    assert approval.id is not None
    assert approval.title == "Test approval request"
    assert approval.requester_id == seed_user.id
    assert approval.status == ApprovalStatus.pending.value


@pytest.mark.asyncio
async def test_get_approval(db_session, seed_project, seed_user):
    service = ApprovalService(db_session)
    data = ApprovalCreate(project_id=seed_project.id, title="Find me")
    created = await service.create_approval(data, requester_id=seed_user.id)
    fetched = await service.get_approval(created.id)
    assert fetched.id == created.id
    assert fetched.title == "Find me"


@pytest.mark.asyncio
async def test_get_approval_not_found(db_session):
    service = ApprovalService(db_session)
    with pytest.raises(HTTPException) as exc:
        await service.get_approval(uuid.uuid4())
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_list_approvals(db_session, seed_project, seed_user):
    service = ApprovalService(db_session)
    for i in range(3):
        data = ApprovalCreate(project_id=seed_project.id, title=f"Approval {i}")
        await service.create_approval(data, requester_id=seed_user.id)
    approvals = await service.list_approvals(project_id=seed_project.id)
    assert len(approvals) == 3


@pytest.mark.asyncio
async def test_list_approvals_empty(db_session, seed_project):
    service = ApprovalService(db_session)
    approvals = await service.list_approvals(project_id=seed_project.id)
    assert approvals == []


@pytest.mark.asyncio
async def test_list_approvals_filter_by_status(db_session, seed_project, seed_user):
    service = ApprovalService(db_session)
    data1 = ApprovalCreate(project_id=seed_project.id, title="Pending")
    await service.create_approval(data1, requester_id=seed_user.id)
    data2 = ApprovalCreate(project_id=seed_project.id, title="Approved")
    created2 = await service.create_approval(data2, requester_id=seed_user.id)
    decision = ApprovalDecision(
        status=ApprovalStatus.approved,
        decision_notes="Approved via test",
    )
    await service.decide_approval(created2.id, decision, current_user=seed_user)
    pending = await service.list_approvals(
        project_id=seed_project.id, status_filter=ApprovalStatus.pending.value,
    )
    assert len(pending) == 1
    assert pending[0].title == "Pending"


@pytest.mark.asyncio
async def test_delete_approval(db_session, seed_project, seed_user):
    service = ApprovalService(db_session)
    data = ApprovalCreate(project_id=seed_project.id, title="Delete me")
    created = await service.create_approval(data, requester_id=seed_user.id)
    await service.delete_approval(created.id)
    with pytest.raises(HTTPException):
        await service.get_approval(created.id)
