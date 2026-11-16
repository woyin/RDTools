"""Task-level cost and attempt circuit breakers (E10, R30).

A circuit breaker protects against runaway agents: when one task's
cumulative AI spend or retry count exceeds the configured hard limit, the
next retry is refused with a circuit-breaker error and the job is frozen
for human intervention. Unlike the T15 per-project capacity check, the
E10 breaker applies a fixed per-TASK budget even when the project has no
capacity row configured.
"""

from __future__ import annotations

import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.observability.logging import get_logger
from app.models.ai_usage import AIUsageRecord
from app.models.execution_job import ExecutionJob, ExecutionJobStatus

logger = get_logger("app.execution.circuit_breaker")

#: Default per-task hard limits (E10 acceptance defaults).
TASK_COST_HARD_LIMIT_USD = 5.00
TASK_ATTEMPT_HARD_LIMIT = 5

#: Job error_code stamped when the breaker trips.
CIRCUIT_BREAKER_ERROR_CODE = "circuit_breaker_triggered"


class CircuitBreakerTriggered(HTTPException):
    """Raised when a task exceeds its cost or attempt hard limit."""

    def __init__(self, detail: str) -> None:
        super().__init__(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=detail,
        )


async def get_task_spend(
    db: AsyncSession, job_id: uuid.UUID
) -> tuple[int | None, float | None]:
    """Return known spend; ``None`` means at least one observation is unknown.

    Tokens and cost degrade independently: an unpriced model leaves cost
    unknown while tokens stay measurable.
    """
    res = await db.execute(
        select(
            func.sum(AIUsageRecord.total_tokens),
            func.sum(AIUsageRecord.cost_usd),
            func.count().filter(AIUsageRecord.total_tokens.is_(None)),
            func.count().filter(AIUsageRecord.cost_usd.is_(None)),
        ).where(
            or_(
                AIUsageRecord.job_id == job_id,
                AIUsageRecord.run_id == job_id,
            )
        )
    )
    row = res.one()
    tokens = None if row[2] else int(row[0] or 0)
    cost = None if row[3] else float(row[1] or 0.0)
    return tokens, cost


async def check_task_circuit_breaker(
    db: AsyncSession,
    job: ExecutionJob,
    *,
    cost_limit_usd: float = TASK_COST_HARD_LIMIT_USD,
    attempt_limit: int = TASK_ATTEMPT_HARD_LIMIT,
) -> dict[str, object]:
    """Evaluate the breaker. Raises :class:`CircuitBreakerTriggered` and
    freezes the job when a hard limit is exceeded; returns usage stats
    otherwise.

    An unpriced model records measured tokens with unknown cost; that alone
    must not freeze a job - the token and attempt gates still bound runaway
    spend. Only usage with no token measurement at all fails closed.
    """
    total_tokens, total_cost = await get_task_spend(db, job.id)

    if total_tokens is None:
        await freeze_job_for_budget(db, job)
        raise CircuitBreakerTriggered(
            "任务累计 AI token 用量未知，已暂停自动重试并冻结任务，请人工核对"
        )

    if total_cost is not None and total_cost >= cost_limit_usd:
        await freeze_job_for_budget(db, job)
        raise CircuitBreakerTriggered(
            f"任务级熔断：累计 AI 成本 ${total_cost:.2f} 已达硬上限 ${cost_limit_usd:.2f}，"
            "任务已冻结，请人工接管"
        )
    if job.attempt_count >= attempt_limit:
        await freeze_job_for_budget(db, job)
        raise CircuitBreakerTriggered(
            f"任务级熔断：尝试次数 {job.attempt_count} 已达硬上限 {attempt_limit}，"
            "任务已冻结，请人工接管"
        )
    return {
        "total_tokens": total_tokens,
        "total_cost_usd": total_cost,
        "cost_limit_usd": cost_limit_usd,
        "attempt_count": job.attempt_count,
        "attempt_limit": attempt_limit,
        "tripped": False,
    }


async def freeze_job_for_budget(db: AsyncSession, job: ExecutionJob) -> None:
    """Freeze a tripped task: terminal status + breaker error code, so no
    worker can pick it up again without human intervention."""
    from datetime import datetime, timezone

    job.status = ExecutionJobStatus.cancelled.value
    job.error_code = CIRCUIT_BREAKER_ERROR_CODE
    job.error_detail = "circuit breaker: budget or attempt hard limit exceeded"
    job.cancel_requested = True
    job.lease_owner = None
    job.lease_token = None
    job.lease_expires_at = None
    job.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    await db.flush()
    logger.warning(
        "circuit breaker tripped for job %s: frozen for human intervention",
        job.id,
    )
