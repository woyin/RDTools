"""Worker-interruption recovery and run classification (R13).

When a lease expires without completion, the recovery classifier inspects
the recorded checkpoints to decide the next state:

- ``resumable``: all interrupted tool intents are read-only or idempotent —
  a new attempt may re-execute them.
- ``reconciliation_required``: at least one external-unsafe tool fired with
  an unknown outcome — no new attempt may start until a human verifies it.
- ``interrupted``: the coding session itself died mid-run with no
  recoverable checkpoints; the workspace is PRESERVED for an explicit new
  attempt (never auto-deleted while a live task may reference it).
- ``completed``: the job actually finished before the lease expired — the
  recorded result is reused, never re-run.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.execution.checkpoints import (
    STATUS_INTENT,
)
from app.models.agent_run import AgentRunStep
from app.models.execution_job import (
    ExecutionJob,
    ExecutionJobStatus,
)

RECOVERY_RESUMABLE = "resumable"
RECOVERY_RECONCILIATION = "reconciliation_required"
RECOVERY_COMPLETED = "completed"
RECOVERY_INTERRUPTED = "interrupted"


def classify_recovery(
    *,
    job_status: str,
    checkpoint_statuses: list[tuple[int, str | None, str | None]],
    live_session_alive: bool = False,
) -> dict[str, Any]:
    """Classify one expired job from its checkpoint trail (pure function).

    ``checkpoint_statuses`` is [(index, classification, step_status)].
    Never marks an unknown-outcome step as completed.
    """
    if job_status == "succeeded":
        return {
            "recovery": RECOVERY_COMPLETED,
            "action": "reuse_recorded_result",
            "pending_intents": [],
        }

    if live_session_alive:
        return {
            "recovery": RECOVERY_INTERRUPTED,
            "action": "wait_live_worker",
            "pending_intents": [],
        }

    pending = []
    for index, classification, step_status in checkpoint_statuses:
        if step_status != STATUS_INTENT:
            continue
        if classification in ("read_only", "idempotent_write"):
            pending.append({"index": index, "action": "re_execute"})
        else:
            return {
                "recovery": RECOVERY_RECONCILIATION,
                "action": "human_verification",
                "pending_intents": [{"index": index, "reason": "external_outcome_unknown"}],
            }

    if pending:
        return {
            "recovery": RECOVERY_RESUMABLE,
            "action": "start_new_attempt",
            "pending_intents": pending,
        }
    return {
        "recovery": RECOVERY_INTERRUPTED,
        "action": "start_new_attempt",
        "pending_intents": [],
    }


async def recover_expired_jobs(
    db: AsyncSession,
    *,
    live_session_alive: bool = False,
) -> list[dict[str, Any]]:
    """Scan expired-lease jobs and classify each one. Read-only scan."""
    now = datetime.now(timezone.utc)
    jobs = (
        await db.execute(
            select(ExecutionJob).where(
                ExecutionJob.status.in_(
                    [ExecutionJobStatus.leased.value, ExecutionJobStatus.running.value]
                ),
                ExecutionJob.lease_expires_at.isnot(None),
                ExecutionJob.lease_expires_at <= now,
            )
        )
    ).scalars().all()

    results: list[dict[str, Any]] = []
    for job in jobs:
        run_id = (job.payload or {}).get("run_id")
        steps: Sequence[AgentRunStep] = []
        if run_id:
            try:
                steps = (
                    await db.execute(
                        select(AgentRunStep).where(
                            AgentRunStep.run_id == uuid.UUID(run_id)
                        )
                    )
                ).scalars().all()
            except ValueError:
                steps = []
        checkpoint_statuses = [
            (s.index, s.classification, s.step_status) for s in steps
        ]
        verdict = classify_recovery(
            job_status=job.status,
            checkpoint_statuses=checkpoint_statuses,
            live_session_alive=live_session_alive,
        )
        results.append({"job_id": str(job.id), **verdict})
    return results


async def requeue_expired_job(
    db: AsyncSession,
    *,
    job_id: uuid.UUID,
    backoff_seconds: int = 30,
) -> bool:
    """Return an expired job to the pending pool with backoff.

    Refuses when the job is not in an expired lease state, so a live
    worker's job is never stolen.
    """
    from sqlalchemy import update

    now = datetime.now(timezone.utc)
    result = await db.execute(
        update(ExecutionJob)
        .where(
            ExecutionJob.id == job_id,
            ExecutionJob.status.in_(
                [ExecutionJobStatus.leased.value, ExecutionJobStatus.running.value]
            ),
            ExecutionJob.lease_expires_at.isnot(None),
            ExecutionJob.lease_expires_at <= now,
        )
        .values(
            status=ExecutionJobStatus.pending.value,
            lease_owner=None,
            lease_token=None,
            lease_expires_at=None,
            available_at=datetime.now(timezone.utc) + timedelta(seconds=backoff_seconds),
        )
        .execution_options(synchronize_session="fetch")
        .returning(ExecutionJob.id)
    )
    return result.scalar_one_or_none() is not None
