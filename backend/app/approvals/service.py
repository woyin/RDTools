"""Approval service layer."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService
from app.automations.service import trigger_automations
from app.approvals.schemas import ApprovalAIReviewRequest, ApprovalCreate, ApprovalDecision, ApprovalUpdate
from app.core.base_crud import crud_service
from app.core.workflows import ensure_workflow_transition
from app.models.approval import ApprovalEntityType, ApprovalRequest, ApprovalStatus
from app.models.user import User
from app.models.workflow import WorkflowEntityType


class ApprovalService:

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self._crud = crud_service(ApprovalRequest, db)

    async def get_approval(self, approval_id: uuid.UUID) -> ApprovalRequest:
        return await self._crud.get(approval_id)

    async def list_approvals(
        self,
        project_id: uuid.UUID | None = None,
        status_filter: str | None = None,
    ) -> list[ApprovalRequest]:
        filters: dict = {}
        if status_filter is not None:
            filters["status"] = status_filter
        items, _ = await self._crud.list(project_id=project_id, filters=filters, limit=1000)
        return items

    async def create_approval(self, data: ApprovalCreate, requester_id: uuid.UUID) -> ApprovalRequest:
        return await self._crud.create(data, requester_id=requester_id)

    async def update_approval(self, approval_id: uuid.UUID, data: ApprovalUpdate) -> ApprovalRequest:
        return await self._crud.update(approval_id, data)

    async def delete_approval(self, approval_id: uuid.UUID) -> None:
        await self._crud.delete(approval_id)

    async def decide_approval(
        self,
        approval_id: uuid.UUID,
        data: ApprovalDecision,
        current_user: User,
    ) -> ApprovalRequest:
        if data.status not in {ApprovalStatus.approved, ApprovalStatus.rejected, ApprovalStatus.cancelled}:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="审批决策状态无效")

        approval = await self._crud.get(approval_id)

        await ensure_workflow_transition(
            self.db, current_user, approval.project_id,
            WorkflowEntityType.approval, approval.status, data.status.value,
        )

        # ADR-0002: optimistic-lock the pending -> decided transition.
        # Only the request that actually flips the row proceeds into
        # trigger_automations + resume; a concurrent decide returns the
        # already-decided row as-is. This also deduplicates automation firing.
        from sqlalchemy import update
        from app.models.approval import ApprovalRequest as _ApprovalRequest
        new_status = data.status.value
        previous_status = approval.status
        result = await self.db.execute(
            update(_ApprovalRequest)
            .where(
                _ApprovalRequest.id == approval_id,
                _ApprovalRequest.status == ApprovalStatus.pending.value,
            )
            .values(
                status=new_status,
                decision_notes=data.decision_notes,
                approver_id=current_user.id,
                decided_at=datetime.now(UTC),
            )
            .returning(_ApprovalRequest.id)
        )
        won = result.scalar_one_or_none() is not None
        if not won:
            # Someone else already decided this approval. Refresh and return
            # the current state without firing automations or resuming.
            await self.db.refresh(approval)
            return approval

        await trigger_automations(
            self.db, approval.project_id, "approval_decided",
            f"approval:{approval.id}:{previous_status}->{new_status}",
            current_user.id,
        )
        await self.db.refresh(approval)

        # ADR-0002: if this approval gated an agent run and was approved,
        # resume the suspended step in the background. The HTTP caller gets
        # the decided approval immediately; resume failures land as
        # run.status=failed with a structured error_code (decision 5).
        if (
            new_status == ApprovalStatus.approved.value
            and approval.entity_type == ApprovalEntityType.custom.value
            and approval.entity_id is not None
        ):
            import asyncio
            from app.approvals.resume import resume_agent_run
            loop = asyncio.get_running_loop()
            loop.create_task(
                resume_agent_run(
                    run_id=approval.entity_id,
                    approval_id=approval.id,
                    user_id=current_user.id,
                )
            )

        return approval

    async def ai_review_approval(
        self,
        approval_id: uuid.UUID,
        request: ApprovalAIReviewRequest,
        ai_service: AIService,
    ) -> tuple[str, ApprovalRequest]:
        approval = await self._crud.get(approval_id)
        prompt = (
            "请为以下研发审批生成中文审查建议，包含是否建议通过、主要风险、"
            "审批人检查清单和补充材料建议。"
            f"\n是否包含风险：{request.include_risks}"
            f"\n是否包含检查清单：{request.include_checklist}"
            f"\n审批类型：{approval.entity_type}"
            f"\n标题：{approval.title}"
            f"\n描述：{approval.description or '无'}"
            f"\n当前状态：{approval.status}"
        )
        review = await ai_service.chat([{"role": "user", "content": prompt}])
        approval.ai_review = review
        await self.db.flush()
        return review, approval
