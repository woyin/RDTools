"""R02: run lineage fields, FK/index integrity, and history-preserving deletes."""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.agent_run import AgentRun, AgentRunStatus
from app.models.coding_agent_run import CodingAgentRun, CodingAgentRunStatus
from app.models.project import Project
from app.models.user import User
from app.models.work_item import WorkItem


def _user(db: AsyncSession) -> User:
    user = User(username=f"lin-{uuid.uuid4().hex[:8]}", email=f"{uuid.uuid4().hex[:8]}@example.test")
    db.add(user)
    return user


@pytest.mark.asyncio
async def test_agent_run_lineage_fields_default_empty(db_session):
    """旧语义直接创建：新字段留空仍可查询。"""
    user = _user(db_session)
    db_session.add(user)
    await db_session.flush()
    run = AgentRun(user_id=user.id, goal="empty lineage", status=AgentRunStatus.completed.value)
    db_session.add(run)
    await db_session.flush()

    loaded = (
        await db_session.execute(select(AgentRun).where(AgentRun.id == run.id))
    ).scalar_one()
    assert loaded.work_item_id is None
    assert loaded.repository_id is None
    assert loaded.executor_user_id is None
    assert loaded.input_version is None
    assert loaded.attempt == 1
    assert loaded.retry_of is None


@pytest.mark.asyncio
async def test_lineage_fields_persist_and_link(db_session):
    user = _user(db_session)
    db_session.add(user)
    await db_session.flush()
    project = Project(name=f"L-{uuid.uuid4().hex[:6]}", key=f"LX{uuid.uuid4().hex[:5].upper()}", owner_id=user.id)
    db_session.add(project)
    await db_session.flush()
    item = WorkItem(title="lineage item", project_id=project.id, reporter_id=user.id)
    db_session.add(item)
    await db_session.flush()

    parent = AgentRun(user_id=user.id, goal="parent", status=AgentRunStatus.completed.value)
    db_session.add(parent)
    await db_session.flush()
    retry = AgentRun(
        user_id=user.id, goal="retry", status=AgentRunStatus.running.value,
        work_item_id=item.id, attempt=2, retry_of=parent.id, input_version="a" * 64,
    )
    db_session.add(retry)
    await db_session.flush()

    loaded = await db_session.get(AgentRun, retry.id)
    assert loaded.retry_of == parent.id
    assert loaded.attempt == 2
    assert loaded.work_item_id == item.id
    assert len(loaded.input_version) == 64


@pytest.mark.asyncio
async def test_coding_run_parent_lineage(db_session, seed_project):
    from app.models.coding_agent_run import CodingAgentRun as CAR

    user = _user(db_session)
    db_session.add(user)
    await db_session.flush()
    parent = AgentRun(user_id=user.id, goal="delegate", status=AgentRunStatus.running.value)
    db_session.add(parent)
    await db_session.flush()
    car = CodingAgentRun(
        project_id=seed_project.id,
        user_id=user.id,
        agent_name="claude-code",
        prompt="do it",
        workspace_path="/tmp/ws",
        status=CodingAgentRunStatus.running.value,
        parent_run_id=parent.id,
    )
    db_session.add(car)
    await db_session.flush()

    loaded = (
        await db_session.execute(select(CAR).where(CAR.id == car.id))
    ).scalar_one()
    assert loaded.parent_run_id == parent.id
    assert loaded.work_item_id is None
