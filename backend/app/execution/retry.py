"""Bounded retry policy for failed execution jobs (R17).

Failure classes decide whether a retry is automatic:
- transient (provider timeout, sandbox hiccup): auto-retry with backoff,
  bounded by max_attempts and cumulative-time budget.
- auth/permission: NEVER auto-retried — a human must fix the cause.
- unreplayable (external_unsafe intent without outcome): never auto-retried;
  recovery routes to reconciliation (R13).
- cancelled: never auto-retried.

An explicit user retry creates a NEW attempt bound to the original input;
editing the task brief requires a NEW run instead.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.execution_job import (
    ExecutionAttempt,
    ExecutionJob,
    ExecutionJobStatus,
)
from app.work_items.access import WorkItemPrincipal

MAX_AUTO_ATTEMPTS = 3
MAX_CUMULATIVE_SECONDS = 1800  # 30 minutes across all attempts
DEFAULT_BACKOFF_SECONDS = 30

# Error codes classified as transient (auto-retry eligible).
TRANSIENT_ERROR_CODES = {
    "llm_unavailable",
    "tool_timeout",
    "provider_timeout",
    "sandbox_hiccup",
}
# Auth/permission failures: human intervention required.
PERMANENT_ERROR_CODES = {
    "provider_auth",
    "permission_denied",
    "initiator_missing",
}


def classify_failure(error_code: str | None) -> str:
    """transient | permanent | unknown (conservative: manual retry only)."""
    if error_code in TRANSIENT_ERROR_CODES:
        return "transient"
    if error_code in PERMANENT_ERROR_CODES:
        return "permanent"
    return "unknown"


async def _load_retryable_job(db: AsyncSession, job_id: uuid.UUID) -> ExecutionJob:
    """Load a failed job and reject every state that must not be retried."""
    job = await db.get(ExecutionJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="任务不存在")
    if job.status != ExecutionJobStatus.failed.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="仅失败任务可重试",
        )
    if job.cancel_requested:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="已取消的任务不会自动重试",
        )
    if job.error_code == "reconciliation_required":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="外部操作结果尚未对账，不能通过重试重新执行。",
        )
    if job.error_code in {"retry_exhausted", "input_mismatch"}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="原任务输入不匹配或执行上限已满，请重新发起任务。")
    return job


async def _retry_bound_agent_run(db: AsyncSession, job: ExecutionJob) -> Any:
    """Verify the bound agent run still matches its recorded input and is replayable."""
    from app.execution.checkpoints import plan_resume
    from app.execution.recovery import _matches_recorded_input
    from app.models.agent_run import AgentRun

    if job.agent_run_id is None:
        return None
    run = await db.get(AgentRun, job.agent_run_id)
    if run is None or not await _matches_recorded_input(db, job, run):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="原任务输入不匹配，不能重试；请重新发起运行。",
        )
    resume_plan = await plan_resume(db, job.agent_run_id)
    if any(action["action"] == "needs_verification" for action in resume_plan["actions"]):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="运行含未对账的工具效果，不能通过重试重新执行。",
        )
    return run


async def _retry_bound_coding_run(db: AsyncSession, job: ExecutionJob) -> Any:
    """Verify the bound coding run still matches its recorded input."""
    from app.execution.recovery import _matches_coding_input
    from app.models.coding_agent_run import CodingAgentRun

    if job.coding_run_id is None:
        return None
    run = await db.get(CodingAgentRun, job.coding_run_id)
    if run is None or not await _matches_coding_input(db, job, run):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="原编码任务输入不匹配，不能重试；请重新发起运行。",
        )
    return run


async def _resolve_retry_run(db: AsyncSession, job: ExecutionJob) -> Any:
    """Return the run that a retry will reset, or None for run-less jobs."""
    if job.agent_run_id is not None:
        return await _retry_bound_agent_run(db, job)
    return await _retry_bound_coding_run(db, job)


async def _ensure_cumulative_time_budget(db: AsyncSession, job_id: uuid.UUID) -> None:
    """Reject an auto retry whose attempts already consumed the time budget."""
    started_rows = (
        await db.execute(
            select(ExecutionAttempt.started_at).where(
                ExecutionAttempt.job_id == job_id,
                ExecutionAttempt.started_at.isnot(None),
            )
        )
    ).all()
    if not started_rows:
        return
    earliest = min(r[0] for r in started_rows)
    finished_rows = (
        await db.execute(
            select(ExecutionAttempt.finished_at).where(
                ExecutionAttempt.job_id == job_id,
                ExecutionAttempt.finished_at.isnot(None),
            )
        )
    ).all()
    if not finished_rows:
        return
    latest = max(r[0] for r in finished_rows)
    if latest and earliest and (latest - earliest).total_seconds() > MAX_CUMULATIVE_SECONDS:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="累计执行时间超出预算，请人工处理",
        )


async def _ensure_cumulative_token_budget(db: AsyncSession, job: ExecutionJob, job_id: uuid.UUID) -> None:
    """Reject a retry when project token budget is already spent or unknown."""
    if not job.project_id:
        return
    from app.models.ai_usage import AIUsageRecord
    from app.models.executor_capacity import ExecutorCapacity
    from sqlalchemy import func

    # Sum total tokens spent by this job/run across all attempts
    token_sum_res = await db.execute(
        select(
            func.sum(AIUsageRecord.total_tokens),
            func.count().filter(AIUsageRecord.total_tokens.is_(None)),
        ).where(
            or_(
                AIUsageRecord.job_id == job_id,
                AIUsageRecord.run_id == job_id,
            )
        )
    )
    total_tokens_value, unknown_token_records = token_sum_res.one()
    if unknown_token_records:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="任务累计 Token 用量未知，不能按零额度自动重试；请人工核对。",
        )
    total_tokens_spent = int(total_tokens_value or 0)

    cap_res = await db.execute(
        select(ExecutorCapacity.token_budget).where(
            ExecutorCapacity.project_id == job.project_id,
            ExecutorCapacity.capacity_kind == "agent",
            ExecutorCapacity.token_budget.isnot(None),
        )
    )
    caps = cap_res.scalars().all()
    for budget in caps:
        if budget and total_tokens_spent >= budget:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"任务累计 Token 消耗 ({total_tokens_spent}) 已超出项目预算上限 ({budget})",
            )


async def _requeue_failed_job(
    db: AsyncSession,
    job_id: uuid.UUID,
    *,
    backoff_seconds: int,
    retry_run: Any,
) -> None:
    """CAS-flip the failed job back to pending and reset its bound run."""
    result = await db.execute(
        update(ExecutionJob)
        .where(
            ExecutionJob.id == job_id,
            ExecutionJob.status == ExecutionJobStatus.failed.value,
        )
        .values(
            status=ExecutionJobStatus.pending.value,
            error_code=None,
            error_detail=None,
            available_at=datetime.now(timezone.utc) + timedelta(seconds=backoff_seconds),
        )
        .returning(ExecutionJob.id)
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="任务已被其他操作处理",
        )
    if retry_run is not None:
        retry_run.status = "pending"
        retry_run.finished_at = None
    await db.flush()


async def retry_failed_job(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    job_id: uuid.UUID,
    *,
    auto: bool = False,
    backoff_seconds: int = DEFAULT_BACKOFF_SECONDS,
) -> dict[str, Any]:
    """Requeue a failed job as a new attempt under the bounded policy.

    Guards:
    - the job must exist and be failed (not cancelled/succeeded);
    - auto retries require a transient failure classification;
    - attempt count is bounded; cumulative time is bounded;
    - cancelled jobs are never auto-retried;
    - the requeue is a CAS flip so concurrent retries make exactly one
      attempt.
    """
    job = await _load_retryable_job(db, job_id)
    retry_run = await _resolve_retry_run(db, job)

    failure_class = classify_failure(job.error_code)
    if auto and failure_class != "transient":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"错误类别 {failure_class} 不支持自动重试",
        )
    # E10: task-level circuit breaker — hard cost/attempt limits apply even
    # when the project has no capacity row configured. Runs BEFORE the auto
    # retry cap so the frozen state is distinguishable (429 vs 409).
    from app.execution.circuit_breaker import check_task_circuit_breaker

    await check_task_circuit_breaker(db, job)

    if auto and job.attempt_count >= MAX_AUTO_ATTEMPTS:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"已达最大自动重试次数（{MAX_AUTO_ATTEMPTS}）",
        )

    if auto:
        await _ensure_cumulative_time_budget(db, job_id)

    # T15: Check cumulative token budget across attempts against project capacity
    await _ensure_cumulative_token_budget(db, job, job_id)

    await _requeue_failed_job(
        db, job_id, backoff_seconds=backoff_seconds, retry_run=retry_run
    )
    return {
        "requeued": True,
        "attempt_count": job.attempt_count,
        "backoff_seconds": backoff_seconds,
        "failure_class": failure_class,
    }


async def retry_same_key_guard(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    job_id: uuid.UUID,
    retry_key: str,
) -> dict[str, Any]:
    """Same retry key must not create duplicate attempts."""
    existing = await db.execute(
        select(ExecutionAttempt).where(
            ExecutionAttempt.job_id == job_id,
            ExecutionAttempt.lease_owner == retry_key,
        )
    )
    row = existing.scalars().first()
    if row is not None:
        return {"duplicate": True, "attempt": row.attempt}
    return {"duplicate": False}
