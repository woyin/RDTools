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
from app.ai.service import AIService, _get_provider
from app.audit_logs.service import AuditService
from app.core.observability.logging import get_logger
from app.models.agent_run import AgentRun, AgentRunStatus as ModelStatus, AgentRunStep
from app.models.approval import ApprovalRequest, ApprovalStatus
from app.models.user import User

logger = get_logger("app.ai.agents.service")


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
            result: AgentRunResult = await runtime.run(
                goal=goal, context=context, on_step=_persist
            )
            run.status = result.status.value
            run.answer = result.answer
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

