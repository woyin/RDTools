"""R02: run lineage fields, FK/index integrity, and history-preserving deletes."""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.agent_run import AgentRun, AgentRunStatus
from app.models.coding_agent_run import CodingAgentRun, CodingAgentRunStatus
from app.models.project import Project
from app.models.user import User
from app.models.work_item import WorkItem
from app.models.execution_job import ExecutionAttempt, ExecutionJob
from app.models.ai_usage import AIUsageRecord


@pytest.mark.asyncio
async def test_distinct_run_job_and_attempt_ids_are_explicitly_linked(db_session, seed_project, seed_user):
    item = WorkItem(project_id=seed_project.id, reporter_id=seed_user.id, title="Attributable work")
    db_session.add(item)
    await db_session.flush()
    run = AgentRun(project_id=seed_project.id, user_id=seed_user.id, goal="deliver", work_item_id=item.id)
    db_session.add(run)
    await db_session.flush()
    job = ExecutionJob(project_id=seed_project.id, action="agent_run", payload={},
                       agent_run_id=run.id, lineage_status="bound")
    db_session.add(job)
    await db_session.flush()
    attempt = ExecutionAttempt(job_id=job.id, attempt=1, lease_token=uuid.uuid4(), status="running")
    db_session.add(attempt)
    await db_session.flush()
    usage = AIUsageRecord(project_id=seed_project.id, call_id="lineage-call", task_type="agent",
                          provider="test", model="test", job_id=job.id,
                          attempt_id=attempt.id, work_item_id=item.id, run_id=run.id)
    db_session.add(usage)
    await db_session.commit()
    loaded = (await db_session.execute(select(AgentRun).where(AgentRun.id == run.id)
        .options(selectinload(AgentRun.execution_jobs)))).scalar_one()
    assert loaded.execution_jobs[0].id == job.id
    assert job.agent_run_id == run.id
    assert job.id != run.id
    assert usage.job_id == attempt.job_id == job.id
    assert usage.attempt_id == attempt.id
    assert usage.work_item_id == item.id


@pytest.mark.asyncio
async def test_unresolved_legacy_job_is_readable_but_not_claimable(db_session, seed_project):
    from app.execution.jobs import claim_due_job

    legacy = ExecutionJob(project_id=seed_project.id, action="agent_run", payload={"run_id": "unknown"})
    db_session.add(legacy)
    await db_session.commit()
    assert await db_session.get(ExecutionJob, legacy.id) is not None
    assert await claim_due_job(db_session, worker_id="worker") is None
    assert legacy.lineage_status == "legacy_unresolved"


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
