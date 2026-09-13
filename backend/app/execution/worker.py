"""Durable execution worker (R11).

Claims due ExecutionJobs and drives them, replacing the previous
``loop.create_task`` dispatch for new agent runs. The worker uses the same
persistent job path in every mode:

- production / dev default: an independent worker process
  (``python -m app.execution.worker``) started alongside the web process.
- dev convenience: ``--inline`` runs the claim loop inside the web process
  (single worker semantics guaranteed by A02's single-web-worker rule).

A feature flag (``execution.job_dispatch``) gates the new path for new runs
only; legacy in-process runs are never migrated.
"""

from __future__ import annotations

import asyncio
import uuid

from app.core.observability.logging import get_logger

logger = get_logger("app.execution.worker")

POLL_INTERVAL_SECONDS = 1.0


class AgentJobRunner:
    """Executes one claimed agent_run job in its own DB session."""

    def __init__(self, session_factory):
        self._session_factory = session_factory

    async def execute(self, *, job_id: uuid.UUID, lease_token: uuid.UUID, worker_id: str) -> None:
        from app.execution import jobs as job_ops
        from app.models.execution_job import ExecutionJob

        async with self._session_factory() as db:
            job = await db.get(ExecutionJob, job_id)
            if job is None:
                return
            if job.cancel_requested:
                await job_ops.complete_job(
                    db, job_id=job_id, lease_token=lease_token,
                    worker_id=worker_id, succeeded=False,
                    error_code="cancelled", error_detail="cancelled before start",
                )
                await db.commit()
                return

            payload = job.payload or {}
            goal = payload.get("goal", "")
            project_id = payload.get("project_id")
            context = payload.get("context")
            max_steps = payload.get("max_steps", 8)
            user_id = payload.get("user_id")

            user = await db.get(__import__("app.models.user", fromlist=["User"]).User, uuid.UUID(user_id)) if user_id else None
            if user is None:
                await job_ops.complete_job(
                    db, job_id=job_id, lease_token=lease_token,
                    worker_id=worker_id, succeeded=False,
                    error_code="initiator_missing", error_detail="发起人不存在",
                )
                await db.commit()
                return

            from app.ai.agents.service import AgentService

            service = AgentService(db)
            try:
                await job_ops.mark_running(db, job_id=job_id, lease_token=lease_token)
                await db.commit()

                # Drive the existing run row (created at enqueue time).
                await service._drive_existing_run(
                    run_id=uuid.UUID(payload["run_id"]),
                    user=user,
                    goal=goal,
                    project_id=uuid.UUID(project_id) if project_id else None,
                    context=context,
                    max_steps=max_steps,
                )
                # Drive may raise ApprovalRequired internally — that pauses
                # the run, it is not a job failure.
            except Exception as exc:  # noqa: BLE001
                cancelled = False
                async with self._session_factory() as check_db:
                    fresh = await check_db.get(ExecutionJob, job_id)
                    cancelled = fresh is not None and fresh.cancel_requested
                await job_ops.complete_job(
                    db, job_id=job_id, lease_token=lease_token,
                    worker_id=worker_id, succeeded=False,
                    error_code="cancelled" if cancelled else "execution_error",
                    error_detail=str(exc)[:2000],
                )
                await db.commit()
                return

            await job_ops.complete_job(
                db, job_id=job_id, lease_token=lease_token,
                worker_id=worker_id, succeeded=True,
            )
            await db.commit()


async def run_worker_poll_once(session_factory, worker_id: str) -> int:
    """Claim and execute up to the concurrency cap; returns jobs executed."""
    from app.execution import jobs as job_ops

    executed = 0
    while True:
        async with session_factory() as db:
            job = await job_ops.claim_due_job(db, worker_id=worker_id)
            if job is None:
                break
            job_id, token = job.id, job.lease_token
        await AgentJobRunner(session_factory).execute(
            job_id=job_id, lease_token=token, worker_id=worker_id,
        )
        executed += 1
    return executed


async def worker_loop(session_factory, worker_id: str) -> None:
    """Long-running claim loop."""
    logger.info("execution worker started: %s", worker_id)
    while True:
        try:
            executed = await run_worker_poll_once(session_factory, worker_id)
            if executed == 0:
                await asyncio.sleep(POLL_INTERVAL_SECONDS)
        except Exception:  # noqa: BLE001
            logger.exception("worker poll failed; backing off")
            await asyncio.sleep(5.0)


def main() -> None:
    """Entry point: python -m app.execution.worker"""
    import asyncio

    from app.core.database import async_session

    worker_id = f"worker-{uuid.uuid4().hex[:8]}"
    asyncio.run(worker_loop(async_session, worker_id))


if __name__ == "__main__":
    main()
