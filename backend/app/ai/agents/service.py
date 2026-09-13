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

import json
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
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
from app.models.agent_run import AgentRun, AgentRunStatus as ModelStatus, AgentRunStep
from app.models.approval import ApprovalRequest, ApprovalStatus
from app.models.user import User

logger = get_logger("app.ai.agents.service")


def _event_payload(event: dict[str, object]) -> dict[str, object]:
    """Convert a runtime event into a JSON-safe dict for SSE broadcast."""
    etype = event.get("type")
    step = event.get("step")
    if isinstance(step, AgentStep):
        return {
            "type": etype,
            "step": {
                "index": step.index,
                "thought": step.thought,
                "tool": step.tool,
                "arguments": step.arguments,
                "observation": (step.observation or "")[:4000],
                "error": step.error,
                "timestamp": step.timestamp,
            },
            "final": event.get("final", False),
        }
    if etype == "approval_required":
        return {
            "type": etype,
            "tool": event.get("tool"),
            "arguments": event.get("arguments"),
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
        run = AgentRun(
            project_id=project_id,
            user_id=user.id,
            goal=goal,
            context=context,
            work_item_id=work_item_id,
            repository_id=repository_id,
            status=ModelStatus.running.value,
            started_at=datetime.now(UTC),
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

        provider = _get_provider()
        service = AIService(provider=provider, db=self.db, current_user=user)
        runtime = AgentRuntime(provider, service=service, max_steps=max_steps)

        # R10: persist the tool intent BEFORE execution; _persist then marks
        # the same row completed/failed. Read-only/idempotent tools can be
        # re-executed on recovery; external-unsafe ones need verification.
        from app.execution.checkpoints import (
            classify_tool,
            complete_tool_intent,
            record_tool_intent,
        )

        pending_intents: dict[int, uuid.UUID] = {}

        async def _record_intent(index: int, tool_name: str, arguments: dict) -> None:
            row_id = await record_tool_intent(
                self.db, run_id=run.id, index=index,
                tool=tool_name,
                arguments_json=json.dumps(arguments, ensure_ascii=False),
            )
            pending_intents[index] = row_id

        async def _persist(step: AgentStep) -> None:
            checkpoint_id = pending_intents.get(step.index)
            if checkpoint_id is not None:
                await complete_tool_intent(
                    self.db,
                    checkpoint_id,
                    observation=step.observation,
                    error=step.error,
                )
                run.step_count = step.index + 1
                return
            self.db.add(
                AgentRunStep(
                    run_id=run.id,
                    index=step.index,
                    thought=step.thought,
                    tool=step.tool,
                    arguments_json=json.dumps(step.arguments, ensure_ascii=False),
                    observation=step.observation,
                    error=step.error,
                    classification=classify_tool(step.tool) if step.tool else None,
                    step_status="failed" if step.error else "completed",
                )
            )
            await self.db.flush()
            run.step_count = step.index + 1

        runtime.intent_recorder = _record_intent

        try:
            # Drive the agent via the streaming generator (ADR-0001, Branch B).
            # Each event is broadcast on the run's EventStreamService channel so
            # SSE subscribers see steps in real time.
            from app.events.service import event_service
            channel = str(run.id)
            final_answer = ""
            final_status = ModelStatus.failed
            async for event in runtime.run_events(
                goal=goal, context=context, on_step=_persist
            ):
                # Broadcast a JSON-safe copy to SSE subscribers.
                await event_service.broadcast(channel, _event_payload(event))
                category, observation = _classify_step_event(event)
                if category == "final":
                    final_answer = observation
                    final_status = ModelStatus.completed
                elif category == "exhausted":
                    final_status = ModelStatus.failed
                    final_answer = "达到最大步数仍未完成。"
            run.status = final_status.value
            run.answer = final_answer
        except ApprovalRequired as caught:
            # A mutating tool requires human approval: persist the pending
            # step, create an ApprovalRequest, and pause the run.
            approval = ApprovalRequest(
                project_id=project_id,
                entity_type="custom",
                title=f"Agent 审批: 调用 {caught.tool.name}",
                description=(
                    f"工具: {caught.tool.name}\n"
                    f"参数: {json.dumps(caught.arguments, ensure_ascii=False)}\n"
                    f"推理: {caught.step.thought}"
                ),
                status=ApprovalStatus.pending.value,
                requester_id=user.id,
                ai_review=caught.step.thought,
            )
            self.db.add(approval)
            await self.db.flush()
            run.status = ModelStatus.awaiting_approval.value
            run.approval_request_id = approval.id
            run.answer = (
                f"Agent 在调用工具 '{caught.tool.name}' 前暂停，已创建审批请求，"
                f"等待人工审批 (approval_id={approval.id})。"
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("agent run %s failed", run.id)
            run.status = ModelStatus.failed.value
            run.answer = f"Agent 执行失败：{exc}"
        finally:
            run.finished_at = datetime.now(UTC)

        await AuditService.log_action(
            self.db,
            user_id=user.id,
            action="agent.run.finish",
            entity_type="agent_run",
            entity_id=str(run.id),
            changes={"status": run.status},
        )
        await self.db.flush()
        return run

    async def start_run_background(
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
        """Create the run row, spawn the run in the background, return immediately.

        Used by the streaming endpoint path: the caller gets the run id at
        once and subscribes to ``/runs/{id}/stream`` (SSE). The heavy work
        happens detached, broadcasting events on the run's EventStreamService
        channel.
        """
        from app.core.database import async_session

        run = AgentRun(
            project_id=project_id,
            user_id=user.id,
            goal=goal,
            context=context,
            work_item_id=work_item_id,
            repository_id=repository_id,
            status=ModelStatus.running.value,
            started_at=datetime.now(UTC),
        )
        self.db.add(run)
        await self.db.flush()
        run_id = run.id
        user_id = user.id

        # Commit the run row so the background task (using its own session)
        # can see it. Without this the request session's rollback-on-exit
        # would undo the insert, and _drive_existing_run would not find it.
        await self.db.commit()

        async def _bg() -> None:
            # Detached background work — must use its own engine-backed
            # session so async IO works outside the request's scope.
            async with async_session() as bg_db:
                bg_service = AgentService(bg_db)
                bg_user = await bg_db.get(User, user_id)
                # Re-fetch the run row so this background task owns the same
                # row (the request session is closed by now).
                await bg_service._drive_existing_run(
                    run_id=run_id, user=bg_user, goal=goal,
                    project_id=project_id, context=context, max_steps=max_steps,
                )

        # R11: when job dispatch is enabled, commit run + job in ONE
        # transaction and let the durable worker claim it. The legacy
        # in-process path stays for existing runs (never migrated).
        from app.core.config import get_settings

        if get_settings().execution.job_dispatch:
            from app.models.execution_job import ExecutionJob, ExecutionJobAction

            job = ExecutionJob(
                project_id=project_id,
                action=ExecutionJobAction.agent_run.value,
                idempotency_key=f"agent_run:{run_id}",
                payload={
                    "run_id": str(run_id),
                    "goal": goal,
                    "project_id": str(project_id) if project_id else None,
                    "context": context,
                    "max_steps": max_steps,
                    "user_id": str(user_id),
                },
            )
            self.db.add(job)
            await self.db.commit()
            return run

        # Legacy in-process dispatch: schedule on the running loop. The loop
        # holds a strong reference via the task; ``_bg`` opens its own
        # session so it does not depend on the request's (now closing) one.
        import asyncio
        loop = asyncio.get_running_loop()
        loop.create_task(_bg())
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
        return {
            "changed_files": [line for line in status_out.splitlines() if line.strip()],
            "diff": diff_out[:20000],
        }

    def _approval_payload(self, caught: ApprovalRequired, workspace_path: str | None) -> dict:
        payload: dict = {
            "tool": caught.tool.name,
            "arguments": caught.arguments,
            "thought": caught.step.thought,
        }
        # ADR-0001 Branch F (Q3a): merge structured findings from the
        # injected review_diff pass (carried on ApprovalRequired) into
        # the payload so the Approvals UI can render a Findings panel.
        if getattr(caught, "extra_payload", None):
            payload.update(caught.extra_payload)
        return payload

    async def _pause_for_approval(
        self,
        *,
        run: AgentRun,
        service: AIService,
        caught: ApprovalRequired,
        project_id: uuid.UUID | None,
        user: User,
        channel: str,
    ) -> None:
        """ADR-0002: create the ApprovalRequest and pause the run."""
        from app.events.service import event_service

        workspace_path = await self._resolve_agent_workspace(service, caught)
        payload = self._approval_payload(caught, workspace_path)
        if workspace_path:
            payload.update(await self._pending_change_payload(workspace_path))
        approval = ApprovalRequest(
            project_id=project_id,
            entity_type="custom",
            entity_id=run.id,
            title=f"Agent 审批: 调用 {caught.tool.name}",
            description=(
                f"工具: {caught.tool.name}\n"
                f"参数: {json.dumps(caught.arguments, ensure_ascii=False)}\n"
                f"推理: {caught.step.thought}"
            ),
            payload_json=json.dumps(payload, ensure_ascii=False),
            status=ApprovalStatus.pending.value,
            requester_id=user.id,
            ai_review=caught.step.thought,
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
        await event_service.broadcast(channel, {
            "type": "approval_required",
            "tool": caught.tool.name,
            "approval_request_id": str(approval.id),
        })

    async def _drive_existing_run(
        self,
        *,
        run_id: uuid.UUID,
        user,
        goal: str,
        project_id: uuid.UUID | None,
        context: str | None,
        max_steps: int,
    ) -> AgentRun:
        """Drive an already-created run row to completion (background path)."""
        run = await self.db.get(AgentRun, run_id)
        if run is None:
            return None  # type: ignore[return-value]
        provider = _get_provider()
        service = AIService(provider=provider, db=self.db, current_user=user)
        runtime = AgentRuntime(provider, service=service, max_steps=max_steps)
        from app.events.service import event_service
        channel = str(run.id)

        # R10: persist the tool intent BEFORE execution; _persist then marks
        # the same row completed/failed. Read-only/idempotent tools can be
        # re-executed on recovery; external-unsafe ones need verification.
        from app.execution.checkpoints import (
            classify_tool,
            complete_tool_intent,
            record_tool_intent,
        )

        pending_intents: dict[int, uuid.UUID] = {}

        async def _record_intent(index: int, tool_name: str, arguments: dict) -> None:
            row_id = await record_tool_intent(
                self.db, run_id=run.id, index=index,
                tool=tool_name,
                arguments_json=json.dumps(arguments, ensure_ascii=False),
            )
            pending_intents[index] = row_id

        async def _persist(step: AgentStep) -> None:
            checkpoint_id = pending_intents.get(step.index)
            if checkpoint_id is not None:
                await complete_tool_intent(
                    self.db,
                    checkpoint_id,
                    observation=step.observation,
                    error=step.error,
                )
                run.step_count = step.index + 1
                return
            self.db.add(
                AgentRunStep(
                    run_id=run.id,
                    index=step.index,
                    thought=step.thought,
                    tool=step.tool,
                    arguments_json=json.dumps(step.arguments, ensure_ascii=False),
                    observation=step.observation,
                    error=step.error,
                    classification=classify_tool(step.tool) if step.tool else None,
                    step_status="failed" if step.error else "completed",
                )
            )
            await self.db.flush()
            run.step_count = step.index + 1

        runtime.intent_recorder = _record_intent

        try:
            final_answer = ""
            final_status = ModelStatus.failed
            async for event in runtime.run_events(
                goal=goal, context=context, on_step=_persist
            ):
                await event_service.broadcast(channel, _event_payload(event))
                category, observation = _classify_step_event(event)
                if category == "final":
                    final_answer = observation
                    final_status = ModelStatus.completed
                elif category == "exhausted":
                    final_status = ModelStatus.failed
                    final_answer = "达到最大步数仍未完成。"
            run.status = final_status.value
            run.answer = final_answer
        except ApprovalRequired as caught:
            await self._pause_for_approval(
                run=run,
                service=service,
                caught=caught,
                project_id=project_id,
                user=user,
                channel=channel,
            )
        except Exception as exc:  # noqa: BLE001
            # ADR-0002: classify into a stable error_code + Chinese message.
            classified = classify_exception(exc)
            logger.exception("agent run %s failed (code=%s)", run.id, classified.code)
            run.status = ModelStatus.failed.value
            run.error_code = classified.code
            run.answer = classified.user_message
            await event_service.broadcast(
                channel,
                {"type": "error", "message": classified.user_message, "error_code": classified.code},
            )
        finally:
            # ADR-0002: awaiting_approval is a pause, not a finish — leave
            # finished_at null so queries for "in-flight" runs include it.
            # The background task still returns (and emits `done` so the SSE
            # stream closes cleanly); resume reopens the loop on approval.
            if run.status != ModelStatus.awaiting_approval.value:
                run.finished_at = datetime.now(UTC)
            await event_service.broadcast(channel, {"type": "done", "status": run.status})

        await AuditService.log_action(
            self.db,
            user_id=user.id,
            action="agent.run.finish",
            entity_type="agent_run",
            entity_id=str(run.id),
            changes={"status": run.status},
        )
        await self.db.commit()
        return run

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------

    async def get_run(self, run_id: uuid.UUID) -> AgentRun | None:
        result = await self.db.execute(
            select(AgentRun).where(AgentRun.id == run_id)
        )
        return result.scalar_one_or_none()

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
        return list(result.scalars().all())
