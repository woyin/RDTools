"""Tests for T15: task budget enforcement across attempts."""

import uuid
from decimal import Decimal
import pytest
from fastapi import HTTPException

from app.execution.retry import retry_failed_job
from app.models.ai_usage import AIUsageRecord
from app.models.executor_capacity import ExecutorCapacity
from app.models.execution_job import ExecutionJob, ExecutionJobStatus
from app.work_items.access import WorkItemPrincipal


@pytest.mark.asyncio
async def test_retry_rejected_when_cumulative_tokens_exceed_project_budget(
    db_session, seed_project, seed_user
):
    """T15: Re-attempt rejected if total tokens across prior attempts exceed agent budget."""
    job_id = uuid.uuid4()

    # 1. Project has agent capacity with 10,000 token budget
    cap = ExecutorCapacity(
        project_id=seed_project.id,
        user_id=seed_user.id,
        capacity_kind="agent",
        token_budget=10_000,
        revision=1,
    )
    db_session.add(cap)

    # 2. Failed job
    job = ExecutionJob(
        id=job_id,
        project_id=seed_project.id,
        action="agent_run",
        payload={"run_id": str(job_id)},
        status=ExecutionJobStatus.failed.value,
        error_code="transient_network_timeout",
        attempt_count=1,
    )
    db_session.add(job)

    # 3. Usage record shows 12,000 tokens already consumed
    usage = AIUsageRecord(
        call_id=f"call-{uuid.uuid4().hex}",
        project_id=seed_project.id,
        run_id=job_id,
        task_type="agent",
        provider="anthropic",
        model="claude-3-5-sonnet",
        prompt_tokens=10_000,
        completion_tokens=2_000,
        total_tokens=12_000,
        cost_usd=Decimal("0.06"),
        measurement_status="measured",
    )
    db_session.add(usage)
    await db_session.flush()

    # 4. Attempt to retry should raise 409 budget exceeded
    principal = WorkItemPrincipal.from_request(seed_user)
    with pytest.raises(HTTPException) as excinfo:
        await retry_failed_job(db_session, principal, job_id, auto=False)

    assert excinfo.value.status_code == 409
    assert "超出项目预算上限" in excinfo.value.detail
