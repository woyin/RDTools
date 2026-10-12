"""Task-level cost and attempt circuit breaker tests (E10, R30)."""

import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.execution.circuit_breaker import (
    CIRCUIT_BREAKER_ERROR_CODE,
    TASK_ATTEMPT_HARD_LIMIT,
    TASK_COST_HARD_LIMIT_USD,
    CircuitBreakerTriggered,
    check_task_circuit_breaker,
    get_task_spend,
)
from app.execution.retry import retry_failed_job
from app.models.ai_usage import AIUsageRecord
from app.models.execution_job import ExecutionJobStatus
from app.models.project import Project
from app.models.user import User
from app.models.execution_job import ExecutionJob, ExecutionJobAction
from app.work_items.access import WorkItemPrincipal


async def _failed_job(
    db: AsyncSession,
    *,
    attempt_count: int = 1,
    project_id: uuid.UUID | None = None,
) -> tuple[User, ExecutionJob]:
    owner = User(
        username=f"cb-{uuid.uuid4().hex[:8]}",
        email=f"cb-{uuid.uuid4().hex[:8]}@example.test",
    )
    db.add(owner)
    await db.flush()
    if project_id is None:
        project = Project(
            name=f"CB-{uuid.uuid4().hex[:6]}",
            key=f"CB{uuid.uuid4().hex[:5].upper()}",
            owner_id=owner.id,
        )
        db.add(project)
        await db.flush()
        project_id = project.id
    job = ExecutionJob(
        project_id=project_id,
        action=ExecutionJobAction.agent_run.value,
        payload={},
        status=ExecutionJobStatus.failed.value,
        error_code="tool_timeout",
        error_detail="detail",
        attempt_count=attempt_count,
    )
    db.add(job)
    await db.flush()
    return owner, job


def _usage(db: AsyncSession, job: ExecutionJob, cost: float, tokens: int) -> None:
    from datetime import datetime, timezone

    db.add(
        AIUsageRecord(
            call_id=f"cb-{uuid.uuid4().hex}",
            project_id=job.project_id,
            task_type="agent",
            provider="test",
            model="test-model",
            run_id=job.id,
            job_id=job.id,
            prompt_tokens=tokens,
            completion_tokens=0,
            cached_tokens=0,
            total_tokens=tokens,
            cost_usd=cost,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
    )


@pytest.mark.asyncio
async def test_retry_blocked_when_cumulative_cost_hits_hard_limit(db_session):
    owner, job = await _failed_job(db_session)
    _usage(db_session, job, cost=TASK_COST_HARD_LIMIT_USD, tokens=10_000)
    await db_session.commit()

    with pytest.raises(CircuitBreakerTriggered) as exc:
        await retry_failed_job(db_session, WorkItemPrincipal(owner), job.id, auto=True)
    assert "熔断" in str(exc.value.detail)
    assert "$" in str(exc.value.detail)

    await db_session.refresh(job)
    assert job.status == ExecutionJobStatus.cancelled.value
    assert job.error_code == CIRCUIT_BREAKER_ERROR_CODE
    assert job.cancel_requested is True


@pytest.mark.asyncio
async def test_retry_blocked_when_attempt_limit_exceeded(db_session):
    owner, job = await _failed_job(db_session, attempt_count=TASK_ATTEMPT_HARD_LIMIT)
    await db_session.commit()

    with pytest.raises(CircuitBreakerTriggered) as exc:
        await retry_failed_job(db_session, WorkItemPrincipal(owner), job.id, auto=True)
    assert "尝试次数" in str(exc.value.detail)

    await db_session.refresh(job)
    assert job.error_code == CIRCUIT_BREAKER_ERROR_CODE


@pytest.mark.asyncio
async def test_check_breaker_passes_under_limits_and_reports_usage(db_session):
    owner, job = await _failed_job(db_session, attempt_count=1)
    _usage(db_session, job, cost=0.10, tokens=500)
    await db_session.commit()

    stats = await check_task_circuit_breaker(db_session, job)
    assert stats["tripped"] is False
    assert stats["total_cost_usd"] == pytest.approx(0.10)
    assert stats["total_tokens"] == 500

    # Retry proceeds normally under the limits.
    result = await retry_failed_job(db_session, WorkItemPrincipal(owner), job.id, auto=True)
    assert result["requeued"] is True


@pytest.mark.asyncio
async def test_get_task_spend_sums_only_this_job(db_session):
    _, job_a = await _failed_job(db_session)
    _, job_b = await _failed_job(db_session)
    _usage(db_session, job_a, cost=1.5, tokens=300)
    _usage(db_session, job_b, cost=9.9, tokens=9_000)
    await db_session.commit()

    tokens_a, cost_a = await get_task_spend(db_session, job_a.id)
    assert tokens_a == 300
    assert cost_a == pytest.approx(1.5)


@pytest.mark.asyncio
async def test_breaker_429_status_is_distinct_from_conflict(db_session):
    owner, job = await _failed_job(db_session)
    _usage(db_session, job, cost=TASK_COST_HARD_LIMIT_USD + 1, tokens=1)
    await db_session.commit()

    with pytest.raises(HTTPException) as exc:
        await check_task_circuit_breaker(db_session, job)
    assert exc.value.status_code == 429


@pytest.mark.asyncio
async def test_unpriced_model_with_measured_tokens_does_not_freeze(db_session):
    """Unpriced models (e.g. gateway aliases) record tokens_only: retry stays
    available under the token/attempt gates instead of freezing the job."""
    owner, job = await _failed_job(db_session)
    _usage(db_session, job, cost=None, tokens=10_000)
    await db_session.commit()

    stats = await check_task_circuit_breaker(db_session, job)
    assert stats["tripped"] is False
    assert stats["total_tokens"] == 10_000
    assert stats["total_cost_usd"] is None

    result = await retry_failed_job(db_session, WorkItemPrincipal(owner), job.id, auto=True)
    assert result["requeued"] is True


@pytest.mark.asyncio
async def test_unknown_provider_usage_fails_closed_in_task_budget(db_session):
    """No token measurement at all still fails closed."""
    owner, job = await _failed_job(db_session)
    db_session.add(
        AIUsageRecord(
            call_id=f"unknown-cb-{uuid.uuid4().hex}",
            project_id=job.project_id,
            task_type="agent",
            provider="openai",
            model="custom-unpriced-model",
            run_id=job.id,
            prompt_tokens=None,
            completion_tokens=None,
            cached_tokens=None,
            total_tokens=None,
            cost_usd=None,
            measurement_status="unknown",
            outcome_status="error",
        )
    )
    await db_session.commit()

    with pytest.raises(CircuitBreakerTriggered, match="未知"):
        await check_task_circuit_breaker(db_session, job)

    await db_session.refresh(job)
    assert job.status == ExecutionJobStatus.cancelled.value
    assert job.error_code == CIRCUIT_BREAKER_ERROR_CODE
