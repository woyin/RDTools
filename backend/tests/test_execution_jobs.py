"""Persistent execution job model tests (R08)."""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.execution_job import (
    ExecutionAttempt,
    ExecutionJob,
    ExecutionJobAction,
    ExecutionJobStatus,
)


async def _project(db: AsyncSession) -> uuid.UUID:
    from app.models.project import Project
    from app.models.user import User

    owner = User(
        username=f"job-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db.add(owner)
    await db.flush()
    project = Project(
        name=f"JOB-{uuid.uuid4().hex[:6]}",
        key=f"J{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
    )
    db.add(project)
    await db.flush()
    return project.id


@pytest.mark.asyncio
async def test_job_intent_defaults_and_roundtrip(db_session):
    project_id = await _project(db_session)
    job = ExecutionJob(
        project_id=project_id,
        action=ExecutionJobAction.agent_run.value,
        idempotency_key="op-1",
        payload={"goal": "do the thing"},
    )
    db_session.add(job)
    await db_session.flush()

    loaded = (
        await db_session.execute(select(ExecutionJob).where(ExecutionJob.id == job.id))
    ).scalar_one()
    assert loaded.status == ExecutionJobStatus.pending.value
    assert loaded.available_at is not None  # claimable immediately
    assert loaded.lease_token is None
    assert loaded.cancel_requested is False
    assert loaded.attempt_count == 0


@pytest.mark.asyncio
async def test_same_intent_unique_enforced(db_session):
    """相同操作意图唯一约束：同 action+idempotency_key 不能重复入队。"""
    project_id = await _project(db_session)
    db_session.add(ExecutionJob(
        project_id=project_id,
        action=ExecutionJobAction.coding_run.value,
        idempotency_key="intent-1",
        payload={"prompt": "first"},
    ))
    db_session.add(ExecutionJob(
        project_id=project_id,
        action=ExecutionJobAction.coding_run.value,
        idempotency_key="intent-1",  # same intent
        payload={"prompt": "duplicate"},
    ))
    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()

    # Different action with the same key is a different intent.
    db_session.add(ExecutionJob(
        project_id=project_id,
        action=ExecutionJobAction.agent_run.value,
        idempotency_key="intent-1",
        payload={"goal": "different action"},
    ))
    await db_session.flush()


@pytest.mark.asyncio
async def test_null_idempotency_keys_never_collide(db_session):
    project_id = await _project(db_session)
    for _ in range(2):
        db_session.add(ExecutionJob(
            project_id=project_id,
            action=ExecutionJobAction.draft_summarize.value,
            idempotency_key=None,
            payload={},
        ))
    await db_session.flush()  # no IntegrityError


@pytest.mark.asyncio
async def test_attempt_history_is_append_only(db_session):
    """尝试记录逐次追加：lease token 与结构化错误随尝试保留。"""
    project_id = await _project(db_session)
    job = ExecutionJob(
        project_id=project_id,
        action=ExecutionJobAction.agent_run.value,
        payload={},
    )
    db_session.add(job)
    await db_session.flush()

    token1, token2 = uuid.uuid4(), uuid.uuid4()
    db_session.add(ExecutionAttempt(
        job_id=job.id, attempt=1, lease_token=token1,
        lease_owner="worker-a", status="failed",
        error_code="tool_timeout", error_detail="agent did not answer in 60s",
    ))
    db_session.add(ExecutionAttempt(
        job_id=job.id, attempt=2, lease_token=token2,
        lease_owner="worker-b", status="succeeded",
    ))
    await db_session.flush()
    await db_session.commit()

    loaded = await db_session.get(ExecutionJob, job.id)
    await db_session.refresh(loaded)  # rollback earlier expired attributes
    attempts = (
        await db_session.execute(
            select(ExecutionAttempt).where(ExecutionAttempt.job_id == job.id)
        )
    ).scalars().all()
    assert sorted(a.attempt for a in attempts) == [1, 2]
    by_attempt = {a.attempt: a for a in attempts}
    assert by_attempt[1].lease_token == token1
    assert by_attempt[1].error_code == "tool_timeout"
    assert by_attempt[2].status == "succeeded"


@pytest.mark.asyncio
async def test_valid_status_values_cover_lifecycle(db_session):
    """状态枚举覆盖生命周期：pending→leased→running→succeeded/failed/cancelled。"""
    values = {s.value for s in ExecutionJobStatus}
    assert {"pending", "leased", "running", "succeeded", "failed", "cancelled"} <= values
    project_id = await _project(db_session)
    job = ExecutionJob(
        project_id=project_id,
        action=ExecutionJobAction.agent_run.value,
        payload={},
        status=ExecutionJobStatus.leased.value,
    )
    db_session.add(job)
    await db_session.flush()
    job.status = ExecutionJobStatus.running.value
    await db_session.flush()
    job.status = ExecutionJobStatus.succeeded.value
    await db_session.flush()
    await db_session.refresh(job)
    assert job.status == "succeeded"
