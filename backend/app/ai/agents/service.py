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
    AgentRunResult,
    AgentRunStatus,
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


def _event_payload(event: dict) -> dict:
    """Convert a runtime event into a JSON-safe dict for SSE broadcast."""
    etype = event.get("type")
    step = event.get("step")
    if step is not None:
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
    ) -> AgentRun:
        run = AgentRun(
            project_id=project_id,
            user_id=user.id,
            goal=goal,
            context=context,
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

        async def _persist(step: AgentStep) -> None:
            self.db.add(
                AgentRunStep(
                    run_id=run.id,
                    index=step.index,
                    thought=step.thought,
                    tool=step.tool,
                    arguments_json=json.dumps(step.arguments, ensure_ascii=False),
                    observation=step.observation,
                    error=step.error,
                )
            )
            await self.db.flush()
            run.step_count = step.index + 1

        try:
            # Drive the agent via the streaming generator (ADR-0001, Branch B).
            # Each event is broadcast on the run's EventStreamService channel so
            # SSE subscribers see steps in real time.
            from app.events.service import event_service
            channel = str(run.id)
            final_answer = ""
            final_status = ModelStatus.failed.value
            async for event in runtime.run_events(
                goal=goal, context=context, on_step=_persist
            ):
                etype = event.get("type")
                # Broadcast a JSON-safe copy to SSE subscribers.
                payload = _event_payload(event)
                await event_service.broadcast(channel, payload)
                if etype == "step" and event.get("final"):
                    final_answer = (event.get("step").observation or "") if event.get("step") else ""
                    final_status = ModelStatus.completed.value
                elif etype == "step_budget_exhausted":
                    final_status = ModelStatus.failed.value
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

        # Schedule the task on the running loop. The loop holds a strong
        # reference via the task; ``_bg`` opens its own session so it does
        # not depend on the request's (now closing) session.
        import asyncio
        loop = asyncio.get_running_loop()
        loop.create_task(_bg())
        return run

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

        async def _persist(step: AgentStep) -> None:
            self.db.add(
                AgentRunStep(
                    run_id=run.id,
                    index=step.index,
                    thought=step.thought,
                    tool=step.tool,
                    arguments_json=json.dumps(step.arguments, ensure_ascii=False),
                    observation=step.observation,
                    error=step.error,
                )
            )
            await self.db.flush()
            run.step_count = step.index + 1

        try:
            final_answer = ""
            final_status = ModelStatus.failed.value
            async for event in runtime.run_events(
                goal=goal, context=context, on_step=_persist
            ):
                await event_service.broadcast(channel, _event_payload(event))
                if event.get("type") == "step" and event.get("final"):
                    final_answer = (event.get("step").observation or "") if event.get("step") else ""
                    final_status = ModelStatus.completed.value
                elif event.get("type") == "step_budget_exhausted":
                    final_status = ModelStatus.failed.value
                    final_answer = "达到最大步数仍未完成。"
            run.status = final_status.value
            run.answer = final_answer
        except ApprovalRequired as caught:
            # ADR-0002: persist the workspace path on the run and link the
            # approval back to this run so decide_approval can resume it.
            # The workspace already exists in the per-service cache from the
            # prior drive_coding_agent / read-primitive calls in this loop.
            from app.ai.agents.code_tools import _WORKSPACE_ATTR, _git
            workspace_path: str | None = None
            cache = getattr(service, _WORKSPACE_ATTR, None)
            if cache:
                for (_kind, _pid), ws_path in cache.items():
                    workspace_path = str(ws_path)
                    break
            # Capture the current sandbox diff so the approval page can show
            # the reviewer what changes the agent is asking to turn into a PR.
            # If the in-memory cache is empty (no prior read/coding tool ran),
            # resolve the workspace from the project_id directly.
            if workspace_path is None:
                _pid = caught.arguments.get("project_id")
                if _pid:
                    try:
                        from app.ai.agents.code_tools import (
                            _resolve_project_workspace as _resolve,
                        )
                        _resolved = await _resolve(service, _pid)
                        workspace_path = str(_resolved)
                    except Exception:  # noqa: BLE001
                        pass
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
            if workspace_path:
                _rc, status_out, _ = await _git(
                    ["status", "--porcelain"], cwd=workspace_path
                )
                # Stage everything so untracked files appear in the diff too.
                # This is idempotent: open_pr re-stages before committing.
                await _git(["add", "-A"], cwd=workspace_path)
                _rc, diff_out, _ = await _git(
                    ["diff", "--cached", "--no-color"], cwd=workspace_path
                )
                payload["changed_files"] = [
                    line for line in status_out.splitlines() if line.strip()
                ]
                payload["diff"] = diff_out[:20000]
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
