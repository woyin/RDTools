"""Bounded retry policy tests (R17)."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.execution.retry import (
    MAX_AUTO_ATTEMPTS,
    classify_failure,
    retry_failed_job,
)
from app.execution.input_identity import agent_input_hash
from app.models.execution_job import (
    ExecutionAttempt,
    ExecutionJob,
    ExecutionJobAction,
    ExecutionJobStatus,
)
from app.models.project import Project
from app.models.agent_run import AgentRun, AgentRunStep
from app.models.user import User
from app.work_items.access import WorkItemPrincipal


async def _failed_job(
    db: AsyncSession,
    *,
    error_code: str | None = "tool_timeout",
    attempt_count: int = 1,
    cancelled: bool = False,
) -> tuple[User, ExecutionJob]:
    owner = User(
        username=f"rt-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db.add(owner)
    await db.flush()
    project = Project(
        name=f"RT-{uuid.uuid4().hex[:6]}",
        key=f"RT{uuid.uuid4().hex[:5].upper()}",
        owner_id=owner.id,
    )
    db.add(project)
    await db.flush()
    job = ExecutionJob(
        project_id=project.id,
        action=ExecutionJobAction.agent_run.value,
        payload={},
        status=ExecutionJobStatus.cancelled.value if cancelled else ExecutionJobStatus.failed.value,
        error_code=error_code,
        error_detail="detail",
        attempt_count=attempt_count,
        cancel_requested=cancelled,
    )
    db.add(job)
    await db.flush()
    return owner, job


def test_classify_failure_buckets():
    assert classify_failure("tool_timeout") == "transient"
    assert classify_failure("provider_auth") == "permanent"
    assert classify_failure("permission_denied") == "permanent"
    assert classify_failure("weird_unknown") == "unknown"
    assert classify_failure(None) == "unknown"


@pytest.mark.asyncio
async def test_transient_failure_can_auto_retry(db_session):
    owner, job = await _failed_job(db_session, error_code="tool_timeout")
    outcome = await retry_failed_job(
        db_session, WorkItemPrincipal(owner), job.id, auto=True
    )
    await db_session.commit()
    assert outcome["requeued"] is True
    assert outcome["failure_class"] == "transient"

    row = await db_session.get(ExecutionJob, job.id)
    assert row.status == ExecutionJobStatus.pending.value
    assert row.available_at is not None  # backoff applied


@pytest.mark.asyncio
async def test_requeued_agent_run_returns_to_pending_until_worker_starts(db_session):
    owner, job = await _failed_job(db_session, error_code="tool_timeout")
    run = AgentRun(
        project_id=job.project_id, user_id=owner.id, goal="retry me",
        execution_mode="durable", status="failed",
    )
    db_session.add(run)
    await db_session.flush()
    run.input_version = agent_input_hash(
        goal=run.goal, context=None, max_steps=8, project_id=job.project_id,
        work_item_id=None, repository_id=None, user_id=owner.id,
    )
    job.agent_run_id = run.id
    job.lineage_status = "bound"
    job.payload = {
        "kind": "agent_run", "run_id": str(run.id),
        "project_id": str(job.project_id), "user_id": str(owner.id),
        "goal": run.goal, "context": None, "max_steps": 8,
        "input_hash": run.input_version,
    }
    await db_session.flush()

    await retry_failed_job(
        db_session, WorkItemPrincipal(owner), job.id, auto=False, backoff_seconds=0,
    )
    await db_session.commit()

    assert job.status == ExecutionJobStatus.pending.value
    assert run.status == "pending"
    assert run.finished_at is None


@pytest.mark.asyncio
@pytest.mark.parametrize("auto", [True, False])
async def test_unreconciled_external_effect_cannot_be_retried(db_session, auto):
    owner, job = await _failed_job(db_session, error_code="reconciliation_required")
    with pytest.raises(HTTPException) as rejected:
        await retry_failed_job(db_session, WorkItemPrincipal(owner), job.id, auto=auto)
    assert rejected.value.status_code == 409
    assert "对账" in rejected.value.detail
    assert job.status == "failed"


@pytest.mark.asyncio
@pytest.mark.parametrize("auto", [True, False])
async def test_retry_refuses_unresolved_step_even_if_job_error_looks_transient(db_session, auto):
    owner, job = await _failed_job(db_session, error_code="tool_timeout")
    run = AgentRun(project_id=job.project_id, user_id=owner.id, goal="open a PR",
                   execution_mode="durable")
    db_session.add(run)
    await db_session.flush()
    job.agent_run_id = run.id
    job.lineage_status = "bound"
    run.input_version = agent_input_hash(
        goal=run.goal, context=None, max_steps=4, project_id=job.project_id,
        work_item_id=None, repository_id=None, user_id=owner.id,
    )
    job.payload = {
        "kind": "agent_run", "run_id": str(run.id), "project_id": str(job.project_id),
        "user_id": str(owner.id), "goal": run.goal, "context": None,
        "max_steps": 4, "input_hash": run.input_version,
    }
    db_session.add(AgentRunStep(
        run_id=run.id, index=0, tool="open_pr", classification="external_unsafe",
        step_status="effect_started", operation_id=uuid.uuid4(), input_hash="a" * 64,
    ))
    await db_session.flush()
    with pytest.raises(HTTPException) as rejected:
        await retry_failed_job(db_session, WorkItemPrincipal(owner), job.id, auto=auto)
    assert rejected.value.status_code == 409
    assert "未对账" in rejected.value.detail
    assert job.status == "failed"


@pytest.mark.asyncio
async def test_auth_failure_never_auto_retries(db_session):
    owner, job = await _failed_job(db_session, error_code="provider_auth")
    with pytest.raises(HTTPException) as exc:
        await retry_failed_job(db_session, WorkItemPrincipal(owner), job.id, auto=True)
    assert exc.value.status_code == 409
    # Manual retry is still possible.
    outcome = await retry_failed_job(
        db_session, WorkItemPrincipal(owner), job.id, auto=False
    )
    assert outcome["requeued"] is True


@pytest.mark.asyncio
async def test_auto_retry_bounded_by_max_attempts(db_session):
    owner, job = await _failed_job(db_session, error_code="tool_timeout",
                                   attempt_count=MAX_AUTO_ATTEMPTS)
    with pytest.raises(HTTPException) as exc:
        await retry_failed_job(db_session, WorkItemPrincipal(owner), job.id, auto=True)
    assert "最大自动重试" in exc.value.detail


@pytest.mark.asyncio
async def test_cancelled_job_never_auto_retries(db_session):
    owner, job = await _failed_job(db_session, error_code="tool_timeout",
                                   cancelled=True)
    with pytest.raises(HTTPException) as exc:
        await retry_failed_job(db_session, WorkItemPrincipal(owner), job.id, auto=True)
    assert "不会自动重试" in exc.value.detail or "仅失败任务可重试" in exc.value.detail


@pytest.mark.asyncio
async def test_cumulative_time_budget_blocks_auto_retry(db_session):
    owner, job = await _failed_job(db_session, error_code="tool_timeout")
    long_ago = datetime.now(timezone.utc) - timedelta(minutes=60)
    db_session.add(ExecutionAttempt(
        job_id=job.id, attempt=1, lease_token=uuid.uuid4(),
        lease_owner="w", status="failed",
        started_at=long_ago, finished_at=long_ago + timedelta(minutes=40),
    ))
    await db_session.flush()

    with pytest.raises(HTTPException) as exc:
        await retry_failed_job(db_session, WorkItemPrincipal(owner), job.id, auto=True)
    assert "累计执行时间" in exc.value.detail


@pytest.mark.asyncio
async def test_retry_does_not_cover_previous_error(db_session):
    """重试不覆盖前次错误：failed 前提保证仅 pending 转换后错误被清空到
    pending；attempt 历史行保留原错误。"""
    owner, job = await _failed_job(db_session, error_code="tool_timeout")
    db_session.add(ExecutionAttempt(
        job_id=job.id, attempt=1, lease_token=uuid.uuid4(),
        lease_owner="w", status="failed",
        error_code="tool_timeout", error_detail="original failure",
    ))
    await db_session.flush()

    await retry_failed_job(db_session, WorkItemPrincipal(owner), job.id, auto=True)
    await db_session.commit()

    attempt = (
        await db_session.execute(
            select(ExecutionAttempt).where(ExecutionAttempt.job_id == job.id)
        )
    ).scalars().one()
    assert attempt.error_code == "tool_timeout"  # history preserved
    row = await db_session.get(ExecutionJob, job.id)
    assert row.status == ExecutionJobStatus.pending.value
