"""Agent service: orchestrates runtime execution + persistence + audit/HITL wiring.

This is the glue layer between the HTTP router and the provider-agnostic
:class:`AgentRuntime`. It:

* creates an ``AgentRun`` row before execution,
* persists each :class:`AgentStep` as it completes (via an ``on_step`` callback),
* writes an ``audit_logs`` entry for traceability,
* catches :class:`ApprovalRequired` to flip the run to ``awaiting_approval``
  and create a linked ``ApprovalRequest`` so a human can approve/deny.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from datetime import UTC, datetime
from dataclasses import dataclass
from typing import Any, Literal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.agents.runtime import (
    AgentRuntime,
    AgentStep,
    ApprovalRequired,
)
from app.ai.agents.errors import classify_exception
from app.ai.service import AIService, _get_provider
from app.audit_logs.service import AuditService
from app.core.observability.logging import get_logger
from app.execution.jobs import JobLease, JobLeaseError
from app.execution.input_identity import agent_input_hash
from app.execution.redaction import redact_execution_text, redact_execution_value
from app.models.agent_run import AgentRun, AgentRunStatus as ModelStatus, AgentRunStep
from app.models.approval import ApprovalRequest, ApprovalStatus
from app.models.user import User

logger = get_logger("app.ai.agents.service")
_LIVE_AGENT_RUNS: dict[uuid.UUID, asyncio.Task] = {}


@dataclass
class _RunContext:
    """Read scope opened for one attempt: rendered context, bundle and token."""

    runtime_context: str | None
    bundle: Any
    execution_context_token: Any
    user: User


def _event_payload(event: dict[str, object]) -> dict[str, object]:
    """Convert a runtime event into a JSON-safe dict for SSE broadcast."""
    etype = event.get("type")
    step = event.get("step")
    if isinstance(step, AgentStep):
        return {
            "type": etype,
            "step": {
                "index": step.index,
                "thought": "",
                "tool": step.tool,
                "arguments": redact_execution_value(step.arguments),
                "observation": (redact_execution_text(step.observation) or "")[:4000],
                "error": redact_execution_text(step.error),
                "timestamp": step.timestamp,
            },
            "final": event.get("final", False),
        }
    if etype == "approval_required":
        return {
            "type": etype,
            "tool": event.get("tool"),
            "arguments": redact_execution_value(event.get("arguments")),
        }
    return {"type": etype}


def _classify_step_event(event: dict[str, object]) -> tuple[str, str]:
    """Classify a runtime event; returns (category, final_observation)."""
    etype = event.get("type")
    step = event.get("step")
    if etype == "step" and event.get("final") and isinstance(step, AgentStep):
        return "final", step.observation or ""
    if etype == "step_budget_exhausted":
        return "exhausted", ""
    return "step", ""


class AgentService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    def _configure_checkpoints(
        self, run, service, runtime, *, lease: JobLease | None = None,
        attempt_number: int = 1,
    ):
        """Share the same durable boundary across inline and worker execution."""
        executed_indices: set[int] = set()
        runtime.tool_executor = self._checkpoint_executor(
            run, service, lease=lease, executed_indices=executed_indices,
        )
        return self._checkpoint_persister(
            run, lease=lease, attempt_number=attempt_number,
            executed_indices=executed_indices,
        )

    async def _frozen_bundle_value(self, run):
        """Load the run's frozen bundle, refusing one that no longer matches."""
        from app.execution.checkpoints import CheckpointError

        if run.context_bundle_id is None:
            return None
        from app.models.agent_run import ContextBundle

        saved_bundle = await self.db.get(ContextBundle, run.context_bundle_id)
        if (
            saved_bundle is None or saved_bundle.project_id != run.project_id
            or saved_bundle.work_item_id != run.work_item_id
            or saved_bundle.created_by != run.user_id
        ):
            raise CheckpointError(
                "input_mismatch", "运行固定事项快照不存在或关联不一致。"
            )
        return saved_bundle.bundle

    def _checkpoint_executor(
        self, run, service, *, lease: JobLease | None, executed_indices: set[int],
    ):
        """Return the runtime hook that executes one tool inside the boundary."""
        from app.core.execution_context import reset_execution_context, set_execution_context
        from app.execution.authorization import (
            authorize_agent_tool, resolve_run_execution_context,
            reload_run_initiator,
        )
        from app.execution.checkpoints import execute_checkpointed_tool

        async def execute(index, tool, arguments):
            executed_indices.add(index)
            effect_token = None
            previous_user = service.current_user

            async def authorize_effect():
                nonlocal effect_token
                current_user = await reload_run_initiator(self.db, run.user_id)
                current_context = await resolve_run_execution_context(
                    self.db, current_user, project_id=run.project_id,
                    authorization_snapshot=run.authorization_snapshot,
                )
                effect_token = set_execution_context(current_context)
                service.current_user = current_user
                await authorize_agent_tool(
                    self.db, current_user, project_id=run.project_id,
                    bundle=await self._frozen_bundle_value(run),
                    tool=tool, arguments=arguments,
                )
            if lease is not None and tool.name == "drive_coding_agent":
                service._execution_context = {
                    "run_id": run.id,
                    "operation_id": uuid.uuid5(run.id, f"step:{index}"),
                    "lease": lease,
                    "work_item_id": run.work_item_id,
                }
            try:
                return await execute_checkpointed_tool(
                    self.db, run_id=run.id, index=index, tool=tool,
                    arguments=arguments, service=service, lease=lease,
                    before_effect=authorize_effect,
                    operation_id=(uuid.uuid5(run.id, f"step:{index}")
                                  if lease is not None else None),
                )
            finally:
                if effect_token is not None:
                    reset_execution_context(effect_token)
                service.current_user = previous_user
                if hasattr(service, "_execution_context"):
                    delattr(service, "_execution_context")

        return execute

    def _step_row(self, run, step: AgentStep) -> AgentRunStep:
        """Build the persisted transcript row for one runtime step."""
        # Approval proposals/final answers have no executed tool effect.
        # Do not retain model reasoning in the persisted transcript.
        return AgentRunStep(
            run_id=run.id, index=step.index, tool=step.tool,
            arguments_json=json.dumps(redact_execution_value(step.arguments), ensure_ascii=False),
            observation=redact_execution_text(step.observation), error=redact_execution_text(step.error),
            step_status=("awaiting_approval" if step.error == "awaiting_approval"
                         else "failed" if step.error else "completed"),
        )

    def _checkpoint_persister(
        self, run, *, lease: JobLease | None, attempt_number: int,
        executed_indices: set[int],
    ):
        """Return the step callback that persists and publishes each step."""
        from app.execution.checkpoints import CheckpointError

        async def persist(step: AgentStep):
            from app.execution.events_stream import append_run_event, commit_and_publish_run_events

            if lease is not None:
                await lease.ensure_current(self.db, lock=True)
            if step.tool and redact_execution_value(step.arguments) != step.arguments:
                raise CheckpointError("unsafe_tool_arguments", "工具参数包含凭据或内部推理，请移除后重试。")
            if step.index not in executed_indices:
                self.db.add(self._step_row(run, step))
            run.step_count = max(run.step_count or 0, step.index + 1)
            step_message = _event_payload({
                "type": "step", "step": step,
                "final": step.tool is None and step.observation is not None,
            })
            await append_run_event(
                self.db, run_id=run.id, type="step",
                payload={key: value for key, value in step_message.items() if key != "type"},
                attempt=attempt_number,
            )
            await commit_and_publish_run_events(self.db)

        return persist

    async def _consume_run_events(
        self, runtime: AgentRuntime, *, goal: str, context: str | None,
        on_step, history: list[AgentStep],
    ) -> tuple[str, ModelStatus]:
        """Drive the runtime until it answers; a replayed answer wins."""
        if history and history[-1].tool is None and history[-1].observation is not None:
            return history[-1].observation, ModelStatus.completed
        final_answer = ""
        final_status = ModelStatus.failed
        async for event in runtime.run_events(
            goal=goal, context=context, on_step=on_step, resume_steps=history,
        ):
            category, observation = _classify_step_event(event)
            if category == "final":
                final_answer = observation
                final_status = ModelStatus.completed
            elif category == "exhausted":
                final_status = ModelStatus.failed
                final_answer = "达到最大步数仍未完成。"
        return final_answer, final_status

    # ------------------------------------------------------------------
    # Run execution
    # ------------------------------------------------------------------

    async def start_run(
        self,
        *,
        user: User,
        goal: str,
        project_id: uuid.UUID | None = None,
        context: str | None = None,
        max_steps: int = 8,
        work_item_id: uuid.UUID | None = None,
        repository_id: uuid.UUID | None = None,
    ) -> AgentRun:
        await self._ensure_work_item_ready(work_item_id)
        bundle_id, bundle_hash, _ = await self._freeze_work_item_context(
            user=user,
            project_id=project_id,
            work_item_id=work_item_id,
            execution_budget={"agent_max_steps": max_steps},
        )
        from app.core.execution_context import snapshot_execution_authorization

        authorization_snapshot = snapshot_execution_authorization(user.id)
        input_version = agent_input_hash(
            goal=goal, context=context, max_steps=max_steps, project_id=project_id,
            work_item_id=work_item_id, repository_id=repository_id, user_id=user.id,
            context_bundle_hash=bundle_hash,
            authorization_snapshot=authorization_snapshot,
        )
        run = AgentRun(
            project_id=project_id,
            user_id=user.id,
            goal=goal,
            context=context,
            work_item_id=work_item_id,
            context_bundle_id=bundle_id,
            authorization_snapshot=authorization_snapshot,
            repository_id=repository_id,
            input_version=input_version,
            status=ModelStatus.running.value,
            started_at=datetime.now(UTC).replace(tzinfo=None),
        )
        self.db.add(run)
        await self.db.flush()

        await AuditService.log_action(
            self.db,
            user_id=user.id,
            action="agent.run.start",
            entity_type="agent_run",
            entity_id=str(run.id),
            changes={"goal": goal, "project_id": str(project_id) if project_id else None},
        )

        from app.ai.providers.base import AIUsageContext

        provider = _get_provider()
        usage_context = AIUsageContext(
            project_id=project_id,
            user_id=user.id,
            task_type="agent",
            subject_id=str(run.id),
            run_id=run.id,
            work_item_id=work_item_id,
            prompt_version="agent-react.v1",
        )
        service = AIService(
            provider=provider,
            db=self.db,
            current_user=user,
            usage_context=usage_context,
        )
        runtime = AgentRuntime(service.provider, service=service, max_steps=max_steps)

        from app.execution.events_stream import append_run_event, commit_and_publish_run_events

        await append_run_event(
            self.db, run_id=run.id, type="started", payload={"status": run.status},
            attempt=max(1, run.attempt),
        )
        await commit_and_publish_run_events(self.db)

        _persist = self._configure_checkpoints(run, service, runtime)
        channel = str(run.id)

        try:
            # Drive the agent via the streaming generator (ADR-0001, Branch B).
            # _configure_checkpoints persists and publishes each step only
            # after its transaction commits, preserving the replay cursor.
            channel = str(run.id)
            final_answer, final_status = await self._consume_run_events(
                runtime, goal=goal, context=context,
                on_step=_persist, history=[],
            )
            run.status = final_status.value
            run.answer = redact_execution_text(final_answer)
        except ApprovalRequired as caught:
            await self._pause_for_approval(
                run=run, service=service, caught=caught, project_id=project_id,
                user=user, channel=channel,
            )
        except Exception as exc:  # noqa: BLE001
            logger.error("agent run %s failed (%s)", run.id, type(exc).__name__)
            run.status = ModelStatus.failed.value
            run.answer = f"Agent 执行失败（{type(exc).__name__}）"
        finally:
            run.finished_at = datetime.now(UTC).replace(tzinfo=None)

        await AuditService.log_action(
            self.db,
            user_id=user.id,
            action="agent.run.finish",
            entity_type="agent_run",
            entity_id=str(run.id),
            changes={"status": run.status},
        )
        terminal_type = (
            "approval_required" if run.status == ModelStatus.awaiting_approval.value
            else "done" if run.status == ModelStatus.completed.value else "error"
        )
        terminal_payload = {"status": run.status}
        if run.answer is not None:
            terminal_payload["answer"] = run.answer
        if run.error_code is not None:
            terminal_payload["error_code"] = run.error_code
        if run.approval_request_id is not None:
            terminal_payload["approval_request_id"] = str(run.approval_request_id)
        await append_run_event(
            self.db, run_id=run.id, type=terminal_type, payload=terminal_payload,
            attempt=max(1, run.attempt),
        )
        await commit_and_publish_run_events(self.db)
        return run

    async def start_run_background(
        self,
        *,
        user: User,
        goal: str,
        operation_id: str | None = None,
        execution_mode: Literal["auto", "durable"] = "auto",
        project_id: uuid.UUID | None = None,
        context: str | None = None,
        max_steps: int = 8,
        work_item_id: uuid.UUID | None = None,
        repository_id: uuid.UUID | None = None,
    ) -> AgentRun:
        """Create the run row, spawn the run in the background, return immediately.

        Used by the streaming endpoint path: the caller gets the run id at
        once and subscribes to ``/runs/{id}/stream`` (SSE). The heavy work
        happens detached, broadcasting events on the run's EventStreamService
        channel.
        """
        from app.core.config import get_settings

        dispatch_enabled = get_settings().execution.job_dispatch
        await self._ensure_work_item_ready(work_item_id)
        requires_durable = execution_mode == "durable" or operation_id is not None
        has_delivery_reference = work_item_id is not None or repository_id is not None
        if project_id is None and (requires_durable or (dispatch_enabled and has_delivery_reference)):
            raise HTTPException(422, "受管执行必须指定 project_id")
        if requires_durable and not dispatch_enabled:
            raise HTTPException(503, "持久执行尚未启用")
        # Preserve project-less exploratory runs as the explicitly marked
        # legacy mode; they never become jobs with a made-up project.
        durable = dispatch_enabled and project_id is not None
        goal = goal.strip()
        context = (context or "").strip() or None
        bundle_id, bundle_hash, bundle_created = await self._freeze_work_item_context(
            user=user,
            project_id=project_id,
            work_item_id=work_item_id,
            execution_budget={"agent_max_steps": max_steps},
        )
        from app.core.execution_context import snapshot_execution_authorization

        authorization_snapshot = snapshot_execution_authorization(user.id)
        input_hash = agent_input_hash(
            goal=goal, context=context, max_steps=max_steps, project_id=project_id,
            work_item_id=work_item_id, repository_id=repository_id, user_id=user.id,
            context_bundle_hash=bundle_hash,
            authorization_snapshot=authorization_snapshot,
        )
        operation_key = self._operation_key(user, operation_id) if durable else None
        if operation_key is not None:
            existing = await self._reusable_operation(
                operation_key, input_hash,
                bundle_id=bundle_id, bundle_created=bundle_created,
            )
            if existing is not None:
                return existing

        run = AgentRun(
            project_id=project_id,
            user_id=user.id,
            goal=goal,
            context=context,
            work_item_id=work_item_id,
            context_bundle_id=bundle_id,
            authorization_snapshot=authorization_snapshot,
            repository_id=repository_id,
            input_version=input_hash,
            execution_mode="durable" if durable else "legacy",
            status=ModelStatus.running.value if not durable else "pending",
            started_at=(None if durable else datetime.now(UTC).replace(tzinfo=None)),
        )
        self.db.add(run)
        await self.db.flush()
        run_id = run.id
        user_id = user.id

        # R11: when job dispatch is enabled, commit run + job in ONE
        # transaction and let the durable worker claim it. The legacy
        # in-process path stays for existing runs (never migrated).
        if durable:
            return await self._dispatch_durable_job(
                run, run_id=run_id, user_id=user_id, operation_key=operation_key,
                input_hash=input_hash, bundle_id=bundle_id, bundle_hash=bundle_hash,
                goal=goal, project_id=project_id, context=context, max_steps=max_steps,
            )

        # Legacy in-process dispatch: schedule on the running loop. The loop
        # holds a strong reference via the task; the detached runner opens its
        # own session so it does not depend on the request's (now closing) one.
        await self._publish_queued(run, run_id=run_id)
        loop = asyncio.get_running_loop()
        task = loop.create_task(self._drive_detached(
            run_id=run_id, user_id=user_id, goal=goal, project_id=project_id,
            context=context, max_steps=max_steps,
        ))
        _LIVE_AGENT_RUNS[run_id] = task
        task.add_done_callback(
            lambda completed: _LIVE_AGENT_RUNS.pop(run_id, None)
            if _LIVE_AGENT_RUNS.get(run_id) is completed else None
        )
        return run

    def _operation_key(self, user: User, operation_id: str | None) -> str | None:
        """Idempotency key for one client operation, stable across retries."""
        if operation_id is None:
            return None
        digest = hashlib.sha256(f"{user.id}:{operation_id}".encode()).hexdigest()
        return "agent_op:" + digest

    async def _reusable_operation(
        self, operation_key: str, input_hash: str, *,
        bundle_id: uuid.UUID | None, bundle_created: bool,
    ) -> AgentRun | None:
        """Return the run already dispatched for this operation, if any.

        The freshly frozen bundle is dropped so a duplicate request leaves no
        orphan evidence behind.
        """
        existing = await self._find_dispatched_operation(operation_key, input_hash)
        if existing is None:
            return None
        if bundle_created and bundle_id is not None:
            from app.models.agent_run import ContextBundle

            candidate_bundle = await self.db.get(ContextBundle, bundle_id)
            if candidate_bundle is not None:
                await self.db.delete(candidate_bundle)
                await self.db.flush()
        return existing

    async def _publish_queued(self, run: AgentRun, *, run_id: uuid.UUID) -> None:
        """Announce the queued run once its transaction has committed."""
        from app.execution.events_stream import append_run_event, commit_and_publish_run_events

        await append_run_event(
            self.db, run_id=run_id, type="queued", payload={"status": run.status},
            attempt=max(1, run.attempt),
        )
        await commit_and_publish_run_events(self.db)

    async def _dispatch_durable_job(
        self, run: AgentRun, *, run_id: uuid.UUID, user_id: uuid.UUID,
        operation_key: str | None, input_hash: str,
        bundle_id: uuid.UUID | None, bundle_hash: str | None,
        goal: str, project_id: uuid.UUID | None, context: str | None,
        max_steps: int,
    ) -> AgentRun:
        """Commit run and job in ONE transaction and let the durable worker claim it."""
        from app.models.execution_job import ExecutionJob, ExecutionJobAction

        job = ExecutionJob(
            project_id=project_id,
            agent_run_id=run_id,
            lineage_status="bound",
            action=ExecutionJobAction.agent_run.value,
            idempotency_key=operation_key or f"agent_run:{run_id}",
            payload={
                "input_hash": input_hash,
                "context_bundle_id": str(bundle_id) if bundle_id else None,
                "context_bundle_hash": bundle_hash,
                "run_id": str(run_id),
                "goal": goal,
                "project_id": str(project_id) if project_id else None,
                "context": context,
                "max_steps": max_steps,
                "user_id": str(user_id),
            },
        )
        self.db.add(job)
        try:
            # append_run_event first issues a seq lookup whose autoflush
            # flushes the pending job — the unique violation on
            # uq_execution_job_intent fires HERE, not at commit, so this
            # call must stay inside the guarded block.
            await self._publish_queued(run, run_id=run_id)
        except IntegrityError:
            # A concurrent same-key request may have committed first. The
            # rollback removes this candidate run as well as its job.
            await self.db.rollback()
            if operation_key:
                existing = await self._find_dispatched_operation(operation_key, input_hash)
                if existing is not None:
                    return existing
            raise
        return run

    async def _drive_detached(
        self, *, run_id: uuid.UUID, user_id: uuid.UUID, goal: str,
        project_id: uuid.UUID | None, context: str | None, max_steps: int,
    ) -> None:
        """Run one detached legacy agent run in its own database session."""
        from app.core.database import async_session

        # Detached background work — must use its own engine-backed
        # session so async IO works outside the request's scope.
        async with async_session() as bg_db:
            try:
                bg_service = AgentService(bg_db)
                bg_user = await bg_db.get(User, user_id)
                # Re-fetch the run row so this background task owns the same
                # row (the request session is closed by now).
                await bg_service._drive_existing_run(
                    run_id=run_id, user=bg_user, goal=goal,
                    project_id=project_id, context=context, max_steps=max_steps,
                )
            except asyncio.CancelledError:
                await bg_db.rollback()
                cancelled_run = await bg_db.get(AgentRun, run_id, populate_existing=True)
                if cancelled_run is not None and cancelled_run.status in {
                    ModelStatus.running.value, "pending",
                }:
                    cancelled_run.status = ModelStatus.cancelled.value
                    cancelled_run.finished_at = datetime.now(UTC).replace(tzinfo=None)
                    from app.execution.events_stream import (
                        append_run_event, commit_and_publish_run_events,
                    )

                    await append_run_event(
                        bg_db, run_id=run_id, type="cancelled",
                        payload={"phase": "legacy_process_stopped"},
                    )
                    await commit_and_publish_run_events(bg_db)
                raise

    async def _freeze_work_item_context(
        self,
        *,
        user: User,
        project_id: uuid.UUID | None,
        work_item_id: uuid.UUID | None,
        execution_budget: dict[str, object],
    ) -> tuple[uuid.UUID | None, str | None, bool]:
        if work_item_id is None:
            return None, None, False

        from app.ai.context_bundle import build_task_context_bundle, save_context_bundle
        from app.models.work_item import WorkItem
        from app.work_items.access import WorkItemPrincipal

        item = await self.db.get(WorkItem, work_item_id)
        if item is None or item.project_id != project_id:
            raise HTTPException(422, "工作项不存在或不属于该项目")
        principal = WorkItemPrincipal.from_request(user)
        bundle = await build_task_context_bundle(
            self.db,
            principal,
            item,
            execution_budget=execution_budget,
        )
        bundle_id = await save_context_bundle(self.db, principal, item, bundle)
        return bundle_id, bundle["input_hash"], True

    async def _ensure_work_item_ready(
        self, work_item_id: uuid.UUID | None
    ) -> None:
        from app.work_items.execution_readiness import (
            get_unresolved_required_clarifications,
        )

        questions = await get_unresolved_required_clarifications(
            self.db, work_item_id
        )
        if questions:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "unresolved_clarifications",
                    "message": "事项仍有未解决的必答澄清问题",
                },
            )

    async def cancel_run(self, run_id: uuid.UUID, user: User) -> AgentRun:
        """Request cancellation and report process completion separately."""
        from app.execution.jobs import (
            CancellationOutcome, request_run_cancel,
        )
        from app.models.execution_job import ExecutionJobAction

        run = await self.get_run(run_id)
        if run is None:
            raise HTTPException(404, "Agent run not found")
        if run.user_id != user.id and run.project_id is None:
            raise HTTPException(403, "无权取消该运行")

        outcome = await request_run_cancel(
            self.db, run_id=run.id, action=ExecutionJobAction.agent_run,
        )
        legacy_cancelled = False
        if outcome == CancellationOutcome.not_found:
            task = _LIVE_AGENT_RUNS.get(run.id)
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                await self.db.refresh(run, attribute_names=["status", "finished_at"])
                if run.status in {ModelStatus.running.value, "pending"}:
                    # The task can be cancelled before its coroutine reaches
                    # the handler that normally persists its terminal state.
                    run.status = ModelStatus.cancelled.value
                    run.finished_at = datetime.now(UTC).replace(tzinfo=None)
                    legacy_cancelled = True
            elif run.execution_mode == "legacy" and run.status in {
                ModelStatus.running.value, "pending", ModelStatus.awaiting_approval.value,
            }:
                # No local legacy task means no process remains to stop.
                run.status = ModelStatus.cancelled.value
                run.finished_at = datetime.now(UTC).replace(tzinfo=None)
                legacy_cancelled = True
        elif outcome == CancellationOutcome.cancelled:
            run.status = ModelStatus.cancelled.value
            run.finished_at = datetime.now(UTC).replace(tzinfo=None)

        setattr(run, "cancel_requested", outcome in {
            CancellationOutcome.cancel_requested, CancellationOutcome.cancelled,
        })
        if legacy_cancelled:
            from app.execution.events_stream import append_run_event

            await append_run_event(
                self.db, run_id=run.id, type="cancelled",
                payload={"phase": "legacy_process_stopped", "status": run.status},
                attempt=max(1, run.attempt),
            )
        await self.db.flush()
        return run

    async def _find_dispatched_operation(self, key: str, input_hash: str) -> AgentRun | None:
        from app.models.execution_job import ExecutionJob, ExecutionJobAction

        job = await self.db.scalar(select(ExecutionJob).where(
            ExecutionJob.action == ExecutionJobAction.agent_run.value,
            ExecutionJob.idempotency_key == key,
        ))
        if job is None:
            return None
        if (job.payload or {}).get("input_hash") != input_hash:
            raise HTTPException(409, "相同 operation_id 已用于不同的运行输入")
        run = await self.db.get(AgentRun, job.agent_run_id) if job.agent_run_id else None
        if run is None:
            raise HTTPException(409, "已有请求缺少可确认的运行关联，请核对原任务")
        return run

    async def _resolve_agent_workspace(self, service: AIService, caught: ApprovalRequired) -> str | None:
        """ADR-0002: resolve the sandbox workspace for a paused run.

        Prefers the in-memory workspace cache populated by earlier
        read/coding tool calls; falls back to resolving from the project_id.
        """
        from app.ai.agents.code_tools import _WORKSPACE_ATTR

        cache = getattr(service, _WORKSPACE_ATTR, None)
        if cache:
            for (_kind, _pid), ws_path in cache.items():
                return str(ws_path)
        project_id = caught.arguments.get("project_id")
        if not project_id:
            return None
        try:
            from app.ai.agents.code_tools import (
                _resolve_project_workspace as _resolve,
            )
            return str(await _resolve(service, project_id))
        except Exception:  # noqa: BLE001
            return None

    async def _pending_change_payload(self, workspace_path: str) -> dict[str, object]:
        """Capture the sandbox diff so the approval page can show the changes
        the agent is asking to turn into a PR."""
        from app.ai.agents.code_tools import _git

        _rc, status_out, _ = await _git(["status", "--porcelain"], cwd=workspace_path)
        # Stage everything so untracked files appear in the diff too.
        # This is idempotent: open_pr re-stages before committing.
        await _git(["add", "-A"], cwd=workspace_path)
        _rc, diff_out, _ = await _git(
            ["diff", "--cached", "--no-color"], cwd=workspace_path
        )
        from app.approvals.manifest import workspace_tree_digest

        return {
            "changed_files": [line for line in status_out.splitlines() if line.strip()],
            "diff": diff_out[:20000],
            "tree_digest": await workspace_tree_digest(workspace_path),
        }

    def _approval_payload(self, caught: ApprovalRequired, workspace_path: str | None) -> dict:
        payload: dict = {
            "tool": caught.tool.name,
            "arguments": caught.arguments,
        }
        # ADR-0001 Branch F (Q3a): merge structured findings from the
        # injected review_diff pass (carried on ApprovalRequired) into
        # the payload so the Approvals UI can render a Findings panel.
        if getattr(caught, "extra_payload", None):
            payload.update(caught.extra_payload)
        return redact_execution_value(payload)

    async def _pause_for_approval(
        self,
        *,
        run: AgentRun,
        service: AIService,
        caught: ApprovalRequired,
        project_id: uuid.UUID | None,
        user: User,
        channel: str,
        lease: JobLease | None = None,
    ) -> None:
        """ADR-0002: create the ApprovalRequest and pause the run."""
        workspace_path = await self._resolve_agent_workspace(service, caught)
        payload = self._approval_payload(caught, workspace_path)
        repository_ids = getattr(service, "_code_workspace_repository_ids", {})
        selected_project_id = str(caught.arguments.get("project_id") or project_id or "")
        selected_repository_id = repository_ids.get(selected_project_id)
        if not selected_repository_id and project_id is not None:
            from app.models.repository import Repository

            selected_repository_id = await self.db.scalar(
                select(Repository.id)
                .where(Repository.project_id == project_id)
                .order_by(Repository.created_at, Repository.id)
                .limit(1)
            )
        if selected_repository_id:
            payload["target_repository_id"] = str(selected_repository_id)
        if workspace_path:
            payload.update(await self._pending_change_payload(workspace_path))
        from app.approvals.manifest import (
            ApprovalManifestError,
            build_approval_manifest,
            canonical_json,
            manifest_hash,
        )

        try:
            approval_manifest = await build_approval_manifest(
                self.db, run, payload, tree_digest=payload.get("tree_digest"),
            )
        except ApprovalManifestError as exc:
            from app.ai.agents.errors import AgentError

            raise AgentError("approval_snapshot_failed", str(exc)) from exc
        if lease is not None:
            await lease.ensure_current(self.db, lock=True)
        approval = ApprovalRequest(
            project_id=project_id,
            entity_type="custom",
            entity_id=run.id,
            title=f"Agent 审批: 调用 {caught.tool.name}",
            description=(
                f"工具: {caught.tool.name}\n"
                f"参数: {json.dumps(redact_execution_value(caught.arguments), ensure_ascii=False)}"
            ),
            payload_json=json.dumps(redact_execution_value(payload), ensure_ascii=False),
            approval_manifest_json=canonical_json(approval_manifest),
            approval_manifest_hash=manifest_hash(approval_manifest),
            status=ApprovalStatus.pending.value,
            requester_id=user.id,
            ai_review=None,
        )
        self.db.add(approval)
        await self.db.flush()
        run.status = ModelStatus.awaiting_approval.value
        run.approval_request_id = approval.id
        if workspace_path is not None:
            run.workspace_path = workspace_path
        run.answer = (
            f"Agent 在调用工具 '{caught.tool.name}' 前暂停，已创建审批请求，"
            f"等待人工审批 (approval_id={approval.id})。"
        )

    async def _drive_existing_run(
        self,
        *,
        run_id: uuid.UUID,
        user,
        goal: str,
        project_id: uuid.UUID | None,
        context: str | None,
        max_steps: int,
        lease: JobLease | None = None,
    ) -> AgentRun:
        """Drive an already-created run row to completion (background path)."""
        run = await self.db.get(AgentRun, run_id)
        if run is None:
            return None  # type: ignore[return-value]
        from app.execution.events_stream import (
            append_run_event, commit_and_publish_run_events,
        )

        attempt_number, usage_attempt_id = await self._prepare_attempt(run, lease)
        run.status = ModelStatus.running.value
        if run.started_at is None:
            run.started_at = datetime.now(UTC).replace(tzinfo=None)
        await append_run_event(
            self.db, run_id=run.id, type="started", payload={"status": run.status},
            attempt=attempt_number,
        )
        await commit_and_publish_run_events(self.db)

        if lease is not None and await self._complete_from_replayed_step(
            run, lease, user, attempt_number,
        ):
            return run
        service, runtime = self._build_run_service(
            run, user, lease=lease, usage_attempt_id=usage_attempt_id,
            max_steps=max_steps,
        )
        channel = str(run.id)

        _persist = self._configure_checkpoints(
            run, service, runtime, lease=lease, attempt_number=attempt_number,
        )

        terminal_type = "done"
        terminal_payload: dict[str, object] = {}
        execution_context_token = None
        try:
            opened = await self._open_run_context(run, user, service, context)
            execution_context_token = opened.execution_context_token
            user = opened.user
            history = await self._replay_history(run, service, lease, opened.bundle)
            final_answer, final_status = await self._consume_run_events(
                runtime, goal=goal, context=opened.runtime_context,
                on_step=_persist, history=history,
            )
            run.status = final_status.value
            run.answer = redact_execution_text(final_answer)
        except ApprovalRequired as caught:
            await self._pause_for_approval(
                run=run,
                service=service,
                caught=caught,
                project_id=project_id,
                user=user,
                channel=channel, lease=lease,
            )
            terminal_type = "approval_required"
            terminal_payload = {
                "tool": caught.tool.name,
                "approval_request_id": str(run.approval_request_id),
            }
        except JobLeaseError:
            raise
        except Exception as exc:  # noqa: BLE001
            # ADR-0002: classify into a stable error_code + Chinese message.
            classified = classify_exception(exc)
            logger.error("agent run %s failed (code=%s, type=%s)", run.id, classified.code, type(exc).__name__)
            run.status = ModelStatus.failed.value
            run.error_code = classified.code
            run.answer = redact_execution_text(classified.user_message)
            terminal_type = "error"
            terminal_payload = {"message": run.answer or "", "error_code": classified.code}
        finally:
            if execution_context_token is not None:
                from app.core.execution_context import reset_execution_context

                reset_execution_context(execution_context_token)
        return await self._finish_run(
            run, user, terminal_type=terminal_type,
            terminal_payload=terminal_payload, attempt_number=attempt_number,
            lease=lease,
        )

    async def _prepare_attempt(
        self, run: AgentRun, lease: JobLease | None,
    ) -> tuple[int, uuid.UUID | None]:
        """Resolve the durable attempt number and its usage attribution."""
        attempt_number = max(1, run.attempt)
        usage_attempt_id = None
        if lease is None:
            return attempt_number, usage_attempt_id
        await lease.ensure_current(self.db, lock=True)
        if run.status == ModelStatus.cancelled.value:
            from app.ai.agents.errors import AgentError

            raise AgentError("run_cancelled", "已取消的运行不能重新执行。")
        from app.models.execution_job import ExecutionAttempt, ExecutionJob

        attempt_number = max(1, await self.db.scalar(
            select(ExecutionJob.attempt_count).where(ExecutionJob.id == lease.job_id)
        ) or run.attempt)
        usage_attempt_id = await self.db.scalar(
            select(ExecutionAttempt.id).where(
                ExecutionAttempt.job_id == lease.job_id,
                ExecutionAttempt.attempt == attempt_number,
            )
        )
        return attempt_number, usage_attempt_id

    async def _complete_from_replayed_step(
        self, run: AgentRun, lease: JobLease, user: User, attempt_number: int,
    ) -> bool:
        """Finish the run when its last persisted step is already the answer."""
        from app.execution.events_stream import append_run_event, commit_and_publish_run_events

        final_step = await self.db.scalar(select(AgentRunStep).where(
            AgentRunStep.run_id == run.id,
        ).order_by(AgentRunStep.index.desc()).limit(1))
        if not (
            final_step is not None and final_step.tool is None
            and final_step.step_status == "completed"
            and final_step.observation is not None
        ):
            return False
        await lease.ensure_current(self.db, lock=True)
        run.status = ModelStatus.completed.value
        run.answer = final_step.observation
        run.finished_at = datetime.now(UTC).replace(tzinfo=None)
        await AuditService.log_action(
            self.db, user_id=user.id, action="agent.run.finish",
            entity_type="agent_run", entity_id=str(run.id),
            changes={"status": run.status},
        )
        await append_run_event(
            self.db, run_id=run.id, type="done",
            payload={"status": run.status, "answer": run.answer},
            attempt=attempt_number,
        )
        await commit_and_publish_run_events(self.db)
        return True

    def _build_run_service(
        self, run: AgentRun, user: User, *, lease: JobLease | None,
        usage_attempt_id: uuid.UUID | None, max_steps: int,
    ) -> tuple[AIService, AgentRuntime]:
        """Build the provider, usage attribution and runtime for one attempt."""
        from app.ai.providers.base import AIUsageContext

        provider = _get_provider()
        usage_context = AIUsageContext(
            project_id=run.project_id,
            user_id=user.id,
            task_type="agent",
            subject_id=str(run.id),
            run_id=run.id,
            job_id=lease.job_id if lease is not None else None,
            attempt_id=usage_attempt_id,
            work_item_id=run.work_item_id,
            prompt_version="agent-react.v1",
        )
        service = AIService(
            provider=provider,
            db=self.db,
            current_user=user,
            usage_context=usage_context,
        )
        runtime = AgentRuntime(service.provider, service=service, max_steps=max_steps)
        return service, runtime

    async def _open_run_context(
        self, run: AgentRun, user: User, service: AIService, context: str | None,
    ) -> _RunContext:
        """Authorize the read scope and render the frozen bundle into the goal context."""
        from app.core.execution_context import set_execution_context
        from app.execution.authorization import (
            authorize_run_context_read, reload_run_initiator,
            resolve_run_execution_context,
        )

        runtime_context = context
        bundle = None
        execution_context_token = None
        if run.context_bundle_id is not None:
            user = await reload_run_initiator(self.db, run.user_id)
            service.current_user = user
            execution_context = await resolve_run_execution_context(
                self.db, user, project_id=run.project_id,
                authorization_snapshot=run.authorization_snapshot,
            )
            execution_context_token = set_execution_context(execution_context)
            await authorize_run_context_read(
                self.db, user, project_id=run.project_id,
            )
        if run.context_bundle_id is not None:
            from app.ai.context_bundle import render_bundle_context
            from app.ai.agents.errors import AgentError
            from app.models.agent_run import ContextBundle

            bundle = await self.db.get(ContextBundle, run.context_bundle_id)
            if (
                bundle is None or bundle.project_id != run.project_id
                or bundle.work_item_id != run.work_item_id
                or bundle.created_by != run.user_id
            ):
                raise AgentError(
                    "input_mismatch", "运行固定事项快照不存在或关联不一致。"
                )
            runtime_context = "\n\n".join(
                part for part in (context, render_bundle_context(bundle.bundle))
                if part
            )
        return _RunContext(
            runtime_context=runtime_context,
            bundle=bundle,
            execution_context_token=execution_context_token,
            user=user,
        )

    async def _replay_intent(
        self, run: AgentRun, service: AIService, lease: JobLease, row: AgentRunStep,
        tool, bundle,
    ) -> None:
        """Re-execute one intent-recorded step behind the same authorization gate."""
        from app.core.execution_context import reset_execution_context, set_execution_context
        from app.execution.authorization import (
            authorize_agent_tool, reload_run_initiator, resolve_run_execution_context,
        )
        from app.execution.checkpoints import execute_checkpointed_tool

        replay_arguments = json.loads(row.arguments_json or "{}")
        replay_context_tokens = []

        async def authorize_replayed_effect(
            replay_tool=tool, arguments=replay_arguments,
        ):
            current_user = await reload_run_initiator(self.db, run.user_id)
            current_context = await resolve_run_execution_context(
                self.db, current_user, project_id=run.project_id,
                authorization_snapshot=run.authorization_snapshot,
            )
            replay_token = set_execution_context(current_context)
            replay_context_tokens.append(replay_token)
            service.current_user = current_user
            await authorize_agent_tool(
                self.db, current_user, project_id=run.project_id,
                bundle=(bundle.bundle if bundle is not None else None),
                tool=replay_tool, arguments=arguments,
            )

        try:
            await execute_checkpointed_tool(
                self.db, run_id=run.id, index=row.index, tool=tool,
                arguments=replay_arguments, service=service,
                operation_id=row.operation_id, lease=lease,
                before_effect=authorize_replayed_effect,
            )
        finally:
            for replay_token in reversed(replay_context_tokens):
                reset_execution_context(replay_token)
        await self.db.refresh(row)

    async def _replay_history(
        self, run: AgentRun, service: AIService, lease: JobLease | None, bundle,
    ) -> list[AgentStep]:
        """Replay or reconcile the steps persisted by an earlier attempt."""
        history: list[AgentStep] = []
        if lease is None:
            return history
        from app.ai.agents.tools import get_tool
        from app.execution.checkpoints import CheckpointError, replayable_intent

        saved = list(await self.db.scalars(select(AgentRunStep).where(
            AgentRunStep.run_id == run.id,
        ).order_by(AgentRunStep.index)))
        for row in saved:
            if row.step_status == "intent_recorded" and row.tool:
                tool = get_tool(row.tool)
                if tool is None or not replayable_intent(row):
                    raise CheckpointError("reconciliation_required", "原步骤缺少可验证的操作身份。")
                await self._replay_intent(run, service, lease, row, tool, bundle)
            if row.tool and row.step_status != "completed":
                raise CheckpointError("reconciliation_required", "原步骤结果尚未确认。")
            history.append(AgentStep(
                index=row.index, thought="", tool=row.tool,
                arguments=json.loads(row.arguments_json or "{}"),
                observation=row.observation, error=row.error,
            ))
        return history

    async def _finish_run(
        self, run: AgentRun, user: User, *, terminal_type: str,
        terminal_payload: dict[str, object], attempt_number: int,
        lease: JobLease | None,
    ) -> AgentRun:
        """Write the terminal audit, event and completion timestamp in order."""
        from app.execution.events_stream import append_run_event, commit_and_publish_run_events

        if lease is not None:
            await lease.ensure_current(self.db, lock=True)
        # Cancellation and lost leases propagate before any terminal writes.
        if run.status != ModelStatus.awaiting_approval.value:
            run.finished_at = datetime.now(UTC).replace(tzinfo=None)

        await AuditService.log_action(
            self.db,
            user_id=user.id,
            action="agent.run.finish",
            entity_type="agent_run",
            entity_id=str(run.id),
            changes={"status": run.status},
        )
        terminal_payload = {"status": run.status, **terminal_payload}
        if run.answer is not None and run.status != ModelStatus.awaiting_approval.value:
            terminal_payload.setdefault("answer", run.answer)
        await append_run_event(
            self.db, run_id=run.id, type=terminal_type, payload=terminal_payload,
            attempt=attempt_number,
        )
        if terminal_type == "approval_required":
            await append_run_event(
                self.db, run_id=run.id, type="done",
                payload={"status": run.status}, attempt=attempt_number,
            )
        await commit_and_publish_run_events(self.db)
        return run

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------

    async def get_run(self, run_id: uuid.UUID) -> AgentRun | None:
        result = await self.db.execute(
            select(AgentRun).where(AgentRun.id == run_id)
        )
        run = result.scalar_one_or_none()
        if run is not None:
            await self._populate_cancel_requested([run])
        return run

    async def list_runs(
        self,
        *,
        project_id: uuid.UUID | None = None,
        user_id: uuid.UUID | None = None,
        limit: int = 50,
    ) -> list[AgentRun]:
        stmt = select(AgentRun).order_by(AgentRun.created_at.desc()).limit(limit)
        if project_id is not None:
            stmt = stmt.where(AgentRun.project_id == project_id)
        if user_id is not None:
            stmt = stmt.where(AgentRun.user_id == user_id)
        result = await self.db.execute(stmt)
        runs = list(result.scalars().all())
        await self._populate_cancel_requested(runs)
        return runs

    async def _populate_cancel_requested(self, runs: list[AgentRun]) -> None:
        if not runs:
            return
        from app.models.execution_job import ExecutionJob

        run_ids = {run.id for run in runs}
        rows = await self.db.execute(
            select(ExecutionJob.agent_run_id, ExecutionJob.cancel_requested).where(
                ExecutionJob.agent_run_id.in_(run_ids),
            )
        )
        flags: dict[uuid.UUID, bool] = {}
        for run_id, cancel_requested in rows:
            if run_id is not None:
                flags[run_id] = flags.get(run_id, False) or bool(cancel_requested)
        for run in runs:
            setattr(run, "cancel_requested", flags.get(run.id, False))
