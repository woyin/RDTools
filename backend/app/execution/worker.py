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
from datetime import UTC, datetime

from app.core.observability.logging import get_logger
from app.execution.jobs import DEFAULT_LEASE_SECONDS
from app.execution.redaction import redact_execution_text

logger = get_logger("app.execution.worker")

POLL_INTERVAL_SECONDS = 1.0
CANCEL_POLL_INTERVAL_SECONDS = 1.0


async def _validate_coding_job(db, job):
    """Verify the persisted coding-job lineage, bundle, user, and input hash."""
    from app.core.config import get_settings
    from app.models.agent_run import ContextBundle
    from app.models.coding_agent_run import CodingAgentRun
    from app.models.user import User
    from app.code_agent.service import CodeAgentService

    payload = job.payload or {}
    if job.coding_run_id is None or payload.get("kind") != "coding_run":
        raise ValueError("invalid coding job lineage")
    run = await db.get(CodingAgentRun, job.coding_run_id, populate_existing=True)
    if run is None or payload.get("coding_run_id") != str(run.id):
        raise ValueError("coding run missing or mismatched")
    if str(run.project_id) != str(job.project_id) or payload.get("user_id") != str(run.user_id):
        raise ValueError("coding job scope mismatch")
    context_bundle = (
        await db.get(ContextBundle, run.context_bundle_id)
        if run.context_bundle_id is not None else None
    )
    bundle_hash = context_bundle.input_hash if context_bundle is not None else None
    if (
        (str(run.context_bundle_id) if run.context_bundle_id else None)
        != payload.get("context_bundle_id")
        or bundle_hash != payload.get("context_bundle_hash")
        or (run.context_bundle_id is not None and context_bundle is None)
    ):
        raise ValueError("coding context bundle mismatch")
    user = await db.get(User, run.user_id, populate_existing=True)
    if user is None or not user.is_active:
        raise ValueError("coding run initiator missing or inactive")
    expected_hash = CodeAgentService._coding_input_hash(
        repository_id=run.repository_id,
        project_id=run.project_id,
        user_id=run.user_id,
        work_item_id=run.work_item_id,
        prompt=run.prompt,
        agent_name=run.agent_name,
        timeout_seconds=(run.timeout_seconds
                         or get_settings().code_agent.default_timeout_seconds),
        context_bundle_hash=bundle_hash,
        authorization_snapshot=run.authorization_snapshot,
    )
    if payload.get("input_hash") != expected_hash or (
        run.input_version is not None and run.input_version != expected_hash
    ):
        raise ValueError("coding input mismatch")
    return run, "run_coding_attempt"


async def _run_coding_attempt(db, run, *, job_id: uuid.UUID, lease_token: uuid.UUID, worker_id: str):
    """Run the durable coding attempt under the current job lease."""
    from app.code_agent.service import CodeAgentService
    from app.execution import jobs as job_ops

    return await CodeAgentService(db).run_durable(
        run_id=run.id,
        lease=job_ops.JobLease(job_id, lease_token, worker_id),
    )


async def _settle_coding_job(
    db, run, *, job_id: uuid.UUID, lease_token: uuid.UUID, worker_id: str,
) -> None:
    """Complete the coding job from the finished run's status."""
    from app.execution import jobs as job_ops
    from app.models.execution_job import ExecutionJobStatus

    succeeded = run.status == "completed"
    await job_ops.complete_job(
        db, job_id=job_id, lease_token=lease_token, worker_id=worker_id,
        outcome=(ExecutionJobStatus.succeeded if succeeded else ExecutionJobStatus.failed),
        error_code=None if succeeded else "coding_run_failed",
        error_detail=None if succeeded else (run.error or run.status),
    )
    await db.commit()


def _coding_failure_detail(exc: Exception) -> tuple[str, str]:
    """Return the persisted error code and detail for a coding failure."""
    from app.ai.agents.errors import AgentError
    from sqlalchemy.exc import DBAPIError

    detail = type(exc).__name__
    error_code = "coding_run_failed"
    if isinstance(exc, AgentError):
        error_code = exc.code
        detail = redact_execution_text(exc.user_message) or detail
    if isinstance(exc, DBAPIError):
        original = getattr(exc, "orig", None)
        sqlstate = getattr(original, "sqlstate", None)
        constraint = getattr(getattr(original, "diag", None), "constraint_name", None)
        detail = "/".join(part for part in (detail, sqlstate, constraint) if part)
    elif type(exc).__name__ == "CodeAgentError" and str(exc).startswith("coding_attempt_"):
        detail = str(exc)
    return error_code, detail


async def _record_coding_failure(
    db, exc: Exception, *, stage: str, coding_run_id, job_id: uuid.UUID,
    lease_token: uuid.UUID, worker_id: str,
) -> None:
    """Fail the coding run and job after a discarded attempt transaction."""
    from app.execution import jobs as job_ops
    from app.execution.events_stream import (
        append_run_event,
        commit_and_publish_run_events,
    )
    from app.models.coding_agent_run import CodingAgentRun
    from app.models.execution_job import ExecutionJob

    error_code, detail = _coding_failure_detail(exc)
    failed_run = await db.get(CodingAgentRun, coding_run_id) if coding_run_id else None
    current_job = await db.get(ExecutionJob, job_id, populate_existing=True)
    if failed_run is not None and failed_run.status in {"pending", "running"}:
        failed_run.status = "failed"
        failed_run.error = "编码任务执行失败"
        failed_run.finished_at = datetime.now(UTC).replace(tzinfo=None)
        await append_run_event(
            db, run_id=failed_run.id, type="error",
            payload={"status": failed_run.status, "error": failed_run.error},
            attempt=max(1, current_job.attempt_count if current_job is not None else 1),
        )
    await job_ops.complete_job(
        db, job_id=job_id, lease_token=lease_token, worker_id=worker_id,
        succeeded=False, error_code=error_code,
        error_detail=f"{stage}:{detail}",
    )
    await commit_and_publish_run_events(db)


async def _run_scheduled_kind(db, job, kind: str, scheduled_for: datetime) -> None:
    """Dispatch one validated scheduled task kind to its implementation."""
    if kind == "daily_snapshot":
        from app.scheduler.snapshot import take_daily_snapshots

        await take_daily_snapshots(
            db=db, project_id=job.project_id, snapshot_date=scheduled_for.date()
        )
    elif kind == "ai_health":
        from app.scheduler.ai_health import run_daily_health_analysis

        await run_daily_health_analysis(db=db, project_id=job.project_id)
    elif kind == "workspace_sweep":
        from app.scheduler.workspace_sweeper import sweep_workspaces

        await sweep_workspaces(db=db, project_id=job.project_id)
    else:
        raise ValueError("unsupported scheduled task")


async def _complete_ai_automation_task(
    db, job, *, job_id: uuid.UUID, lease_token: uuid.UUID, worker_id: str,
) -> None:
    """Execute an AI automation task and settle the job from its run status."""
    from app.automations.ai_drafts import execute_ai_automation
    from app.execution import jobs as job_ops
    from app.models.execution_job import ExecutionJobStatus

    run = await execute_ai_automation(db, job)
    await db.refresh(job)
    outcome = (
        ExecutionJobStatus.cancelled
        if run.status == "cancelled" or job.cancel_requested
        else ExecutionJobStatus.failed
        if run.status == "failed"
        else ExecutionJobStatus.succeeded
    )
    await job_ops.complete_job(
        db,
        job_id=job_id,
        lease_token=lease_token,
        worker_id=worker_id,
        outcome=outcome,
        error_code=run.error_code if outcome == ExecutionJobStatus.failed else None,
        error_detail="AI automation draft run failed" if outcome == ExecutionJobStatus.failed else None,
    )
    await db.commit()


def _automation_error_code(exc: Exception) -> str:
    """Map an automation failure onto its persisted error code."""
    if isinstance(exc, TimeoutError):
        return "provider_timeout"
    if isinstance(exc, ValueError) and str(exc) in {
        "automation_source_invalid", "automation_draft_kind_invalid",
        "automation_dedupe_key_missing", "automation_run_missing",
    }:
        return str(exc)
    exception_detail = getattr(exc, "detail", None)
    candidate = exception_detail.get("code") if isinstance(exception_detail, dict) else None
    if isinstance(candidate, str) and candidate.replace("_", "").isalnum():
        return candidate[:50]
    return "ai_automation_failed"


async def _mark_automation_run_failed(db, payload, exc: Exception) -> str:
    """Record the automation run failure; return the job's error code."""
    from app.automations.ai_drafts import automation_idempotency_key
    from app.models.automation import AutomationRun, AutomationRunStatus
    from sqlalchemy import select

    dedupe_key = payload.get("dedupe_key")
    run = await db.scalar(select(AutomationRun).where(
        AutomationRun.idempotency_key == automation_idempotency_key(str(dedupe_key)),
    )) if isinstance(dedupe_key, str) else None
    if run is None:
        return "ai_automation_failed"
    run.status = AutomationRunStatus.failed.value
    run.result = "执行失败，查看错误代码"
    error_code = _automation_error_code(exc)
    run.error_code = error_code
    run.executed_at = datetime.now(UTC).replace(tzinfo=None)
    return error_code


async def _fail_scheduled_task(
    db, exc: Exception, *, job_id: uuid.UUID, lease_token: uuid.UUID, worker_id: str,
) -> None:
    """Settle a failed scheduled task, including its automation run audit."""
    from app.execution import jobs as job_ops
    from app.models.execution_job import ExecutionJob, ExecutionJobStatus

    fresh_job = await db.get(ExecutionJob, job_id, populate_existing=True)
    if fresh_job is None or fresh_job.lease_token != lease_token:
        raise job_ops.JobLeaseError(job_id, "scheduled job lease was lost") from exc
    is_ai_automation = (
        isinstance(fresh_job.payload, dict)
        and fresh_job.payload.get("kind") == "ai_automation"
    )
    error_code = "scheduled_task_failed"
    if is_ai_automation:
        error_code = await _mark_automation_run_failed(db, fresh_job.payload, exc)
    await job_ops.complete_job(
        db,
        job_id=job_id,
        lease_token=lease_token,
        worker_id=worker_id,
        outcome=ExecutionJobStatus.failed,
        error_code=(
            error_code
            if is_ai_automation else "scheduled_task_failed"
        ),
        error_detail=(
            "AI automation draft failed"
            if is_ai_automation
            else redact_execution_text(type(exc).__name__) or "task failed"
        ),
    )
    await db.commit()


async def _resume_approved_agent_run(db, job, *, approval_id, user, lease):
    """Resume an approved run after re-verifying its recorded input identity."""
    from app.ai.agents.errors import AgentError
    from app.approvals.resume import resume_agent_run
    from app.execution.recovery import _matches_recorded_input
    from app.models.agent_run import AgentRun
    from app.models.approval import ApprovalRequest

    recorded_run = await db.get(AgentRun, job.agent_run_id, populate_existing=True)
    recorded_approval = await db.get(ApprovalRequest, approval_id, populate_existing=True)
    if (recorded_run is not None and recorded_approval is not None
            and recorded_approval.status == "approved"
            and recorded_run.approval_request_id == recorded_approval.id
            and not await _matches_recorded_input(db, job, recorded_run)):
        raise AgentError("input_mismatch", "审批恢复任务的原始动作或范围已变化。")
    return await resume_agent_run(
        run_id=job.agent_run_id,
        approval_id=approval_id,
        user_id=user.id, session=db,
        lease=lease,
    )


async def _start_recorded_agent_run(db, job, *, payload, user, lease):
    """Drive a durable agent run after re-verifying its recorded input."""
    from app.ai.agents.errors import AgentError
    from app.ai.agents.service import AgentService
    from app.execution.recovery import _matches_recorded_input
    from app.models.agent_run import AgentRun

    recorded_run = await db.get(AgentRun, job.agent_run_id, populate_existing=True)
    if recorded_run is None or not await _matches_recorded_input(db, job, recorded_run):
        raise AgentError("input_mismatch", "任务的原始输入已变化，请重新发起运行。")
    return await AgentService(db)._drive_existing_run(
        run_id=job.agent_run_id, user=user, goal=payload.get("goal", ""),
        project_id=job.project_id, context=payload.get("context"),
        max_steps=payload.get("max_steps", 8),
        lease=lease,
    )


class AgentJobRunner:
    """Executes one claimed agent_run job in its own DB session."""

    def __init__(self, session_factory, *, lease_seconds: int = DEFAULT_LEASE_SECONDS):
        self._session_factory = session_factory
        self._lease_seconds = lease_seconds

    async def execute(self, *, job_id: uuid.UUID, lease_token: uuid.UUID, worker_id: str) -> None:
        """Keep the lease alive independently of a model/tool transaction."""
        from app.execution.jobs import JobLeaseError

        if self._lease_seconds <= 0:
            raise ValueError("worker lease_seconds must be positive")
        execution = asyncio.create_task(self._execute_once(
            job_id=job_id, lease_token=lease_token, worker_id=worker_id,
        ))
        renewal = asyncio.create_task(self._renew_lease(
            job_id=job_id, lease_token=lease_token, worker_id=worker_id,
        ))
        cancellation = asyncio.create_task(self._watch_cancellation(
            job_id=job_id, lease_token=lease_token, worker_id=worker_id,
        ))
        try:
            await asyncio.wait(
                {execution, renewal, cancellation}, return_when=asyncio.FIRST_COMPLETED,
            )
            if execution.done():
                try:
                    await execution
                except JobLeaseError:
                    if await self._is_cancellation_requested(job_id, lease_token, worker_id):
                        async with self._session_factory() as db:
                            await self._complete_cancellation(
                                db, job_id=job_id, lease_token=lease_token, worker_id=worker_id,
                            )
                            from app.execution.events_stream import commit_and_publish_run_events

                            await commit_and_publish_run_events(db)
                        return
                    raise
            elif cancellation.done():
                requested = await cancellation
                if requested:
                    execution.cancel()
                    await asyncio.gather(execution, return_exceptions=True)
                    async with self._session_factory() as db:
                        await self._complete_cancellation(
                            db, job_id=job_id, lease_token=lease_token, worker_id=worker_id,
                        )
                        from app.execution.events_stream import commit_and_publish_run_events

                        await commit_and_publish_run_events(db)
                else:
                    raise JobLeaseError(job_id, "execution cancellation monitor stopped")
            else:
                # A renewal error or lost lease is fail-closed. Cancelling
                # the execution unwinds its session and rolls back its work.
                await renewal
        finally:
            execution.cancel()
            renewal.cancel()
            cancellation.cancel()
            await asyncio.gather(execution, renewal, cancellation, return_exceptions=True)

    async def _renew_lease(self, *, job_id: uuid.UUID, lease_token: uuid.UUID, worker_id: str) -> None:
        from app.execution.jobs import JobLeaseError, heartbeat

        while True:
            await asyncio.sleep(self._lease_seconds / 3)
            async with self._session_factory() as db:
                renewed = await heartbeat(db, job_id=job_id, lease_token=lease_token,
                                          worker_id=worker_id, extend_seconds=self._lease_seconds,
                                          allow_cancel_requested=True)
                if not renewed:
                    raise JobLeaseError(job_id, "lease lost during execution")
                await db.commit()

    async def _watch_cancellation(
        self, *, job_id: uuid.UUID, lease_token: uuid.UUID, worker_id: str,
    ) -> bool:
        from sqlalchemy import select

        from app.execution.jobs import JobLeaseError
        from app.models.execution_job import ExecutionJob

        while True:
            await asyncio.sleep(CANCEL_POLL_INTERVAL_SECONDS)
            async with self._session_factory() as db:
                row = (await db.execute(
                    select(
                        ExecutionJob.lease_token, ExecutionJob.lease_owner,
                        ExecutionJob.status, ExecutionJob.cancel_requested,
                    ).where(ExecutionJob.id == job_id)
                )).one_or_none()
            if (row is None or row.lease_token != lease_token
                    or row.lease_owner != worker_id
                    or row.status not in {"leased", "running"}):
                raise JobLeaseError(job_id, "lease lost while watching cancellation")
            if row.cancel_requested:
                return True

    async def _is_cancellation_requested(
        self, job_id: uuid.UUID, lease_token: uuid.UUID, worker_id: str,
    ) -> bool:
        from sqlalchemy import select

        from app.models.execution_job import ExecutionJob

        async with self._session_factory() as db:
            row = (await db.execute(
                select(
                    ExecutionJob.lease_token, ExecutionJob.lease_owner,
                    ExecutionJob.cancel_requested,
                ).where(ExecutionJob.id == job_id)
            )).one_or_none()
        return bool(
            row is not None and row.lease_token == lease_token
            and row.lease_owner == worker_id and row.cancel_requested
        )

    async def _complete_cancellation(
        self, db, *, job_id: uuid.UUID, lease_token: uuid.UUID, worker_id: str,
    ) -> None:
        """Persist terminal cancellation only after the attempt has unwound."""
        from app.execution import jobs as job_ops
        from app.execution.events_stream import append_run_event
        from app.models.agent_run import AgentRun
        from app.models.coding_agent_run import CodingAgentRun
        from app.models.execution_job import ExecutionJob, ExecutionJobStatus

        job = await db.get(ExecutionJob, job_id, populate_existing=True)
        if (job is None or job.lease_token != lease_token
                or job.lease_owner != worker_id or not job.cancel_requested):
            raise job_ops.JobLeaseError(job_id, "cancelled attempt no longer owns the job")
        if job.status not in {"leased", "running"}:
            return

        now = await job_ops.database_now(db)
        run_id = job.agent_run_id or job.coding_run_id
        if job.agent_run_id is not None:
            run = await db.get(AgentRun, job.agent_run_id, populate_existing=True)
            if run is not None and run.status in {"pending", "running", "awaiting_approval"}:
                run.status = "cancelled"
                run.finished_at = now.replace(tzinfo=None)
        elif job.coding_run_id is not None:
            run = await db.get(CodingAgentRun, job.coding_run_id, populate_existing=True)
            if run is not None and run.status in {"pending", "running"}:
                run.status = "cancelled"
                run.finished_at = now.replace(tzinfo=None)
        if run_id is not None:
            await append_run_event(
                db, run_id=run_id, type="cancelled",
                payload={"phase": "process_stopped", "job_id": str(job_id)},
                attempt=max(1, job.attempt_count),
            )
        await job_ops.complete_job(
            db, job_id=job_id, lease_token=lease_token, worker_id=worker_id,
            outcome=ExecutionJobStatus.cancelled, error_code="cancelled",
            error_detail="execution stopped after cancellation request",
            allow_cancel_requested=True,
        )

    async def _execute_once(self, *, job_id: uuid.UUID, lease_token: uuid.UUID, worker_id: str) -> None:
        from app.execution import jobs as job_ops
        from app.models.execution_job import ExecutionJob

        async with self._session_factory() as db:
            job = await db.get(ExecutionJob, job_id)
            if job is None:
                return
            if job.cancel_requested:
                await self._cancel_preexisting_job(
                    db, job, job_id=job_id, lease_token=lease_token, worker_id=worker_id,
                )
                return

            if job.action == "coding_run":
                await job_ops.mark_running(db, job_id=job_id, lease_token=lease_token)
                await db.commit()
                await self._execute_coding_once(
                    db, job, job_id=job_id, lease_token=lease_token, worker_id=worker_id,
                )
                return

            if job.action == "scheduled_task":
                await self._execute_scheduled_once(
                    db, job, job_id=job_id, lease_token=lease_token, worker_id=worker_id,
                )
                return

            if job.action == "project_report_draft":
                await self._execute_report_draft_once(
                    db, job, job_id=job_id, lease_token=lease_token, worker_id=worker_id,
                )
                return

            await self._execute_agent_once(
                db, job, job_id=job_id, lease_token=lease_token, worker_id=worker_id,
            )

    async def _cancel_preexisting_job(
        self, db, job, *, job_id: uuid.UUID, lease_token: uuid.UUID, worker_id: str,
    ) -> None:
        """Complete a job that was already cancelled before this attempt ran."""
        if job.action == "scheduled_task" and (job.payload or {}).get("kind") == "ai_automation":
            from app.automations.ai_drafts import mark_ai_automation_cancelled

            await mark_ai_automation_cancelled(db, job.payload or {})
        await self._complete_cancellation(
            db, job_id=job_id, lease_token=lease_token, worker_id=worker_id,
        )
        from app.execution.events_stream import commit_and_publish_run_events

        await commit_and_publish_run_events(db)

    async def _execute_agent_once(
        self, db, job, *, job_id: uuid.UUID, lease_token: uuid.UUID, worker_id: str,
    ) -> None:
        """Drive one agent_run/approval_resume job and settle its outcome."""
        from app.execution import jobs as job_ops

        try:
            run = await self._drive_agent_run(
                db, job, job_id=job_id, lease_token=lease_token, worker_id=worker_id,
            )
        except job_ops.JobLeaseError:
            await db.rollback()
            raise
        except Exception as exc:  # noqa: BLE001
            await self._record_agent_failure(
                db, exc, job_id=job_id, lease_token=lease_token, worker_id=worker_id,
            )
            return
        await self._settle_agent_run(
            db, run, job_id=job_id, lease_token=lease_token, worker_id=worker_id,
        )

    async def _drive_agent_run(
        self, db, job, *, job_id: uuid.UUID, lease_token: uuid.UUID, worker_id: str,
    ):
        """Validate the persisted payload and drive the recorded agent run."""
        from app.ai.agents.errors import AgentError
        from app.execution import jobs as job_ops
        from app.models.user import User

        await job_ops.mark_running(db, job_id=job_id, lease_token=lease_token)
        await db.commit()
        payload = job.payload or {}
        kind = payload.get("kind", "agent_run")
        if job.action != "agent_run" or job.agent_run_id is None:
            raise AgentError("unsupported_job_action", "任务类型或运行关联无效。")
        if kind not in {"agent_run", "approval_resume"}:
            raise AgentError("unsupported_job_kind", "任务种类尚未支持。")
        try:
            user_id = uuid.UUID(payload["user_id"])
            approval_id = uuid.UUID(payload["approval_id"]) if kind == "approval_resume" else None
        except (ValueError, KeyError, TypeError) as exc:
            raise AgentError("invalid_job_payload", "任务的身份或审批引用无效。") from exc
        user = await db.get(User, user_id)
        if user is None or not user.is_active:
            raise AgentError("initiator_missing", "发起人不存在或已被禁用。")
        lease = job_ops.JobLease(job_id, lease_token, worker_id)
        if kind == "approval_resume":
            assert approval_id is not None
            return await _resume_approved_agent_run(
                db, job, approval_id=approval_id, user=user, lease=lease,
            )
        return await _start_recorded_agent_run(
            db, job, payload=payload, user=user, lease=lease,
        )

    async def _record_agent_failure(
        self, db, exc: Exception, *, job_id: uuid.UUID, lease_token: uuid.UUID, worker_id: str,
    ) -> None:
        """Record a failed agent attempt after discarding its transaction."""
        from app.ai.agents.errors import AgentError
        from app.execution import jobs as job_ops
        from app.models.execution_job import ExecutionJob

        # A failed flush invalidates the transaction. Record the job
        # failure only after discarding that transaction.
        await db.rollback()
        async with self._session_factory() as check_db:
            fresh = await check_db.get(ExecutionJob, job_id)
            cancelled = fresh is not None and fresh.cancel_requested
        await job_ops.complete_job(
            db, job_id=job_id, lease_token=lease_token,
            worker_id=worker_id, succeeded=False,
            error_code="cancelled" if cancelled else getattr(exc, "code", "execution_error"),
            error_detail=(redact_execution_text(exc.user_message) if isinstance(exc, AgentError)
                          else type(exc).__name__),
        )
        await db.commit()

    async def _settle_agent_run(
        self, db, run, *, job_id: uuid.UUID, lease_token: uuid.UUID, worker_id: str,
    ) -> None:
        """Map the driven run's terminal state onto the execution job."""
        from app.execution import jobs as job_ops
        from app.models.execution_job import ExecutionJobStatus

        error_code = error_detail = None
        if run is not None and run.status == "completed":
            outcome = ExecutionJobStatus.succeeded
        elif run is not None and run.status == "awaiting_approval":
            outcome = ExecutionJobStatus.awaiting_approval
        else:
            outcome = ExecutionJobStatus.failed
            error_code = (run.error_code if run is not None else None) or "run_failed"
            error_detail = run.answer if run is not None else "运行记录不存在"
        await job_ops.complete_job(
            db, job_id=job_id, lease_token=lease_token,
            worker_id=worker_id, outcome=outcome,
            error_code=error_code, error_detail=error_detail,
        )
        await db.commit()

    async def _execute_report_draft_once(
        self, db, job, *, job_id: uuid.UUID, lease_token: uuid.UUID, worker_id: str,
    ) -> None:
        """Generate one background project report draft (JR-AI08).

        The total task budget (assembly + model calls + retries) is bounded
        by ``ai.report_draft_task_timeout_seconds``, measured from task
        creation so queued time is never hidden from the caller.
        """
        from app.core.config import get_settings
        from app.execution import jobs as job_ops
        from app.models.execution_job import ExecutionJobStatus
        from app.reports.draft_jobs import (
            ReportDraftJobError,
            execute_project_report_draft,
            validate_report_draft_payload,
        )

        try:
            payload = job.payload if isinstance(job.payload, dict) else {}
            if (
                job.lineage_status != "system"
                or job.agent_run_id is not None
                or job.coding_run_id is not None
            ):
                raise ValueError("report_draft_scope_invalid")
            validate_report_draft_payload(job.project_id, payload)

            budget = get_settings().ai.report_draft_task_timeout_seconds
            created_at = job.created_at
            if created_at is not None and created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=UTC)
            elapsed = (
                (datetime.now(UTC) - created_at).total_seconds()
                if created_at is not None else 0.0
            )
            remaining = max(1.0, float(budget) - elapsed)

            await job_ops.mark_running(db, job_id=job_id, lease_token=lease_token)
            await db.commit()
            await asyncio.wait_for(
                execute_project_report_draft(
                    db, job,
                    total_budget_seconds=int(remaining),
                    draft_timeout_seconds=get_settings().ai.draft_timeout_seconds,
                ),
                timeout=remaining,
            )
            await job_ops.complete_job(
                db, job_id=job_id, lease_token=lease_token, worker_id=worker_id,
                outcome=ExecutionJobStatus.succeeded,
            )
            await db.commit()
        except job_ops.JobLeaseError:
            await db.rollback()
            raise
        except asyncio.TimeoutError:
            await db.rollback()
            await self._fail_report_draft(
                job_id=job_id, lease_token=lease_token, worker_id=worker_id,
                error_code="ai_report_draft_timeout",
                error_detail=(
                    f"报告任务超出总时限（{get_settings().ai.report_draft_task_timeout_seconds} 秒），"
                    "已终止；所有重试均计入时限"
                ),
            )
        except ReportDraftJobError as exc:
            await db.rollback()
            await self._fail_report_draft(
                job_id=job_id, lease_token=lease_token, worker_id=worker_id,
                error_code=exc.code, error_detail=exc.message,
                attempts=getattr(exc, "attempts", None),
            )
        except Exception as exc:  # noqa: BLE001
            await db.rollback()
            await self._fail_report_draft(
                job_id=job_id, lease_token=lease_token, worker_id=worker_id,
                error_code="report_draft_failed",
                error_detail=type(exc).__name__,
            )

    async def _fail_report_draft(
        self, *, job_id: uuid.UUID, lease_token: uuid.UUID, worker_id: str,
        error_code: str, error_detail: str, attempts: list | None = None,
    ) -> None:
        from app.execution import jobs as job_ops
        from app.models.execution_job import ExecutionJob, ExecutionJobStatus
        from sqlalchemy import update as sql_update

        async with self._session_factory() as db:
            # R8-R01: the task detail must show every generation attempt and why
            # it was rejected, including any automatic repair round-trip. Read the
            # payload before completion expires the row's attributes.
            merged_payload = None
            job = None
            if attempts:
                job = await db.get(ExecutionJob, job_id)
                if job is not None and isinstance(job.payload, dict):
                    merged_payload = {
                        **job.payload,
                        "attempts": attempts,
                        "attempt_count": len(attempts),
                    }
            await job_ops.complete_job(
                db, job_id=job_id, lease_token=lease_token, worker_id=worker_id,
                outcome=ExecutionJobStatus.failed,
                error_code=error_code[:50], error_detail=error_detail,
            )
            if merged_payload is not None:
                # complete_job's synchronize_session=fetch refreshes the ORM row
                # from the completed state and would drop the attempt audit trail;
                # write it back without syncing the session.
                await db.execute(
                    sql_update(ExecutionJob)
                    .where(ExecutionJob.id == job_id)
                    .values(payload=merged_payload)
                    .execution_options(synchronize_session=False)
                )
            await db.commit()

    async def _execute_scheduled_once(
        self, db, job, *, job_id: uuid.UUID, lease_token: uuid.UUID, worker_id: str,
    ) -> None:
        from app.execution import jobs as job_ops
        from app.execution.scheduler import validate_scheduled_task_payload
        from app.models.execution_job import ExecutionJobStatus

        try:
            payload = job.payload if isinstance(job.payload, dict) else {}
            if (
                job.lineage_status != "system"
                or job.agent_run_id is not None
                or job.coding_run_id is not None
            ):
                raise ValueError("scheduled job scope mismatch")
            kind, scheduled_for = validate_scheduled_task_payload(
                project_id=job.project_id,
                payload=payload,
                idempotency_key=job.idempotency_key,
            )

            if kind == "ai_automation":
                from app.automations.ai_drafts import mark_ai_automation_running

                await mark_ai_automation_running(db, payload)
            await job_ops.mark_running(db, job_id=job_id, lease_token=lease_token)
            await db.commit()
            if kind == "ai_automation":
                await _complete_ai_automation_task(
                    db, job, job_id=job_id, lease_token=lease_token, worker_id=worker_id,
                )
                return
            await _run_scheduled_kind(db, job, kind, scheduled_for)

            await job_ops.complete_job(
                db,
                job_id=job_id,
                lease_token=lease_token,
                worker_id=worker_id,
                outcome=ExecutionJobStatus.succeeded,
            )
            await db.commit()
        except job_ops.JobLeaseError:
            await db.rollback()
            raise
        except Exception as exc:  # noqa: BLE001
            await db.rollback()
            await _fail_scheduled_task(
                db, exc, job_id=job_id, lease_token=lease_token, worker_id=worker_id,
            )

    async def _execute_coding_once(
        self, db, job, *, job_id: uuid.UUID, lease_token: uuid.UUID, worker_id: str,
    ) -> None:
        from app.execution import jobs as job_ops

        coding_run_id = job.coding_run_id
        stage = "validate_coding_job"
        try:
            run, stage = await _validate_coding_job(db, job)
            coding_run_id = run.id
            stage = "run_coding_attempt"
            run = await _run_coding_attempt(
                db, run, job_id=job_id, lease_token=lease_token, worker_id=worker_id,
            )
            await _settle_coding_job(
                db, run, job_id=job_id, lease_token=lease_token, worker_id=worker_id,
            )
        except job_ops.JobLeaseError:
            await db.rollback()
            raise
        except Exception as exc:  # noqa: BLE001
            await db.rollback()
            await _record_coding_failure(
                db, exc, stage=stage, coding_run_id=coding_run_id,
                job_id=job_id, lease_token=lease_token, worker_id=worker_id,
            )


async def run_worker_poll_once(
    session_factory, worker_id: str, *, lease_seconds: int = DEFAULT_LEASE_SECONDS,
    stop_event: asyncio.Event | None = None,
) -> int:
    """Claim ready jobs and a bounded batch of durable webhook inbox events."""
    from app.execution import jobs as job_ops
    from app.execution.recovery import recover_expired_jobs, requeue_expired_job

    async with session_factory() as recovery_db:
        verdicts = await recover_expired_jobs(recovery_db)
        for verdict in verdicts:
            if verdict["action"] == "start_new_attempt":
                await requeue_expired_job(recovery_db, job_id=uuid.UUID(verdict["job_id"]))
        await recovery_db.commit()

    executed = 0
    while stop_event is None or not stop_event.is_set():
        async with session_factory() as db:
            job = await job_ops.claim_due_job(db, worker_id=worker_id, lease_seconds=lease_seconds)
            if job is None:
                break
            job_id, token = job.id, job.lease_token
            if token is None:
                raise RuntimeError("claimed job has no lease token")
            # The runner opens a different session. Hand off only a durable
            # lease; closing this session without commit would roll it back.
            await db.commit()
        await AgentJobRunner(session_factory, lease_seconds=lease_seconds).execute(
            job_id=job_id, lease_token=token, worker_id=worker_id,
        )
        executed += 1

    from app.delivery.webhooks import (
        process_one_delivery,
        purge_expired_delivery_payloads,
    )
    from app.core.config import get_settings

    if not get_settings().execution.webhook_processing_enabled:
        return executed

    async with session_factory() as db:
        await purge_expired_delivery_payloads(db)
        await db.commit()
    for _ in range(8):
        if stop_event is not None and stop_event.is_set():
            break
        if not await process_one_delivery(session_factory, worker_id):
            break
        executed += 1
    return executed


async def worker_loop(
    session_factory, worker_id: str, *, stop_event: asyncio.Event | None = None,
    drain_timeout_seconds: float = 30,
) -> None:
    """Stop new claims on shutdown and bound the current execution's drain."""
    stop = stop_event if stop_event is not None else asyncio.Event()
    logger.info("execution worker started: %s", worker_id)
    while not stop.is_set():
        polling = asyncio.create_task(run_worker_poll_once(session_factory, worker_id, stop_event=stop))
        shutdown = asyncio.create_task(stop.wait())
        delay = 0
        try:
            await asyncio.wait({polling, shutdown}, return_when=asyncio.FIRST_COMPLETED)
            if stop.is_set():
                try:
                    await asyncio.wait_for(polling, timeout=drain_timeout_seconds)
                except TimeoutError:
                    logger.warning("worker drain deadline reached; unfinished leases remain recoverable")
                return
            executed = await polling
            if executed == 0:
                delay = POLL_INTERVAL_SECONDS
        except Exception as exc:  # noqa: BLE001
            logger.error("worker poll failed (%s); backing off", type(exc).__name__)
            delay = 5.0
        finally:
            polling.cancel()
            shutdown.cancel()
            await asyncio.gather(polling, shutdown, return_exceptions=True)
        if delay:
            try:
                await asyncio.wait_for(stop.wait(), timeout=delay)
            except TimeoutError:
                pass


def main() -> None:
    """Entry point: python -m app.execution.worker"""
    import argparse
    import signal

    from app.core.database import async_session, engine

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--drain-timeout", type=float, default=30,
                        help="seconds to finish an in-flight job after SIGTERM/SIGINT")
    args = parser.parse_args()
    if args.drain_timeout < 0:
        parser.error("--drain-timeout must be nonnegative")
    worker_id = f"worker-{uuid.uuid4().hex[:8]}"

    async def serve() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)
        try:
            await worker_loop(async_session, worker_id, stop_event=stop,
                              drain_timeout_seconds=args.drain_timeout)
        finally:
            for sig in (signal.SIGTERM, signal.SIGINT):
                loop.remove_signal_handler(sig)
            from app.events.redis_notify import close_redis_notify

            await close_redis_notify()
            await engine.dispose()

    asyncio.run(serve())


if __name__ == "__main__":
    main()
