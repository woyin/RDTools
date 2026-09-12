"""Tests for the governed work item creation use case (A06)."""

import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog
from app.models.project import Project
from app.models.team import ProjectMember
from app.models.user import User, UserKind
from app.models.work_item import WorkItem
from app.work_items.access import WorkItemPrincipal
from app.work_items.commands import create_work_item
from app.work_items.schemas import WorkItemCreate


async def _project_with_owner(db: AsyncSession) -> tuple[Project, User]:
    owner = User(
        username=f"u-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db.add(owner)
    await db.flush()
    project = Project(
        name=f"Proj-{uuid.uuid4().hex[:6]}",
        key=f"P{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
    )
    db.add(project)
    await db.flush()
    return project, owner


def _principal(user: User) -> WorkItemPrincipal:
    return WorkItemPrincipal(user)


async def _count(db: AsyncSession, title_prefix: str) -> int:
    rows = (
        await db.execute(select(WorkItem).where(WorkItem.title.like(f"{title_prefix}%")))
    ).scalars().all()
    return len(rows)


@pytest.mark.asyncio
async def test_create_sets_reporter_and_audits_in_same_transaction(db_session, seed_user):
    project, _ = await _project_with_owner(db_session)
    db_session.add(ProjectMember(project_id=project.id, user_id=seed_user.id))
    await db_session.flush()

    data = WorkItemCreate(title="Governed creation", project_id=project.id)
    item = await create_work_item(db_session, _principal(seed_user), data)
    await db_session.commit()

    assert item.reporter_id == seed_user.id
    assert item.revision == 1
    audits = (
        await db_session.execute(
            select(AuditLog).where(
                AuditLog.action == "work_item.create",
                AuditLog.entity_id == str(item.id),
            )
        )
    ).scalars().all()
    assert len(audits) == 1
    assert audits[0].actor_type == seed_user.actor_type


@pytest.mark.asyncio
async def test_create_rejects_agent_owner(db_session, seed_user):
    agent = User(
        username=f"agent-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
        user_kind=UserKind.agent.value,
    )
    db_session.add(agent)
    await db_session.flush()

    data = WorkItemCreate(title="Agent owner", owner_id=agent.id)
    with pytest.raises(HTTPException) as exc:
        await create_work_item(db_session, _principal(seed_user), data)
    assert exc.value.status_code == 400
    assert await _count(db_session, "Agent owner") == 0


@pytest.mark.asyncio
async def test_create_rejects_project_without_permission(db_session, seed_user):
    project, _ = await _project_with_owner(db_session)

    data = WorkItemCreate(title="Forbidden project", project_id=project.id)
    with pytest.raises(HTTPException) as exc:
        await create_work_item(db_session, _principal(seed_user), data)
    assert exc.value.status_code == 403
    assert await _count(db_session, "Forbidden project") == 0


@pytest.mark.asyncio
async def test_create_rejects_cross_project_parent(db_session, seed_user):
    project, _ = await _project_with_owner(db_session)
    db_session.add(ProjectMember(project_id=project.id, user_id=seed_user.id))
    await db_session.flush()

    other_project, _ = await _project_with_owner(db_session)
    parent = WorkItem(title="Other parent", project_id=other_project.id)
    db_session.add(parent)
    await db_session.flush()

    data = WorkItemCreate(title="Bad parent", project_id=project.id, parent_id=parent.id)
    with pytest.raises(HTTPException) as exc:
        await create_work_item(db_session, _principal(seed_user), data)
    assert exc.value.status_code == 422
    assert await _count(db_session, "Bad parent") == 0


@pytest.mark.asyncio
async def test_audit_failure_leaves_no_work_item(db_session, seed_user, monkeypatch):
    from app.audit_logs.service import AuditService

    project, _ = await _project_with_owner(db_session)
    db_session.add(ProjectMember(project_id=project.id, user_id=seed_user.id))
    await db_session.flush()

    async def boom(*args, **kwargs):
        raise RuntimeError("audit storage failure")

    monkeypatch.setattr(AuditService, "log_action", boom)

    data = WorkItemCreate(title="Doomed creation", project_id=project.id)
    with pytest.raises(RuntimeError, match="audit storage failure"):
        await create_work_item(db_session, _principal(seed_user), data)
    await db_session.rollback()

    assert await _count(db_session, "Doomed creation") == 0
    audits = (
        await db_session.execute(
            select(AuditLog).where(AuditLog.action == "work_item.create")
        )
    ).scalars().all()
    assert audits == []
