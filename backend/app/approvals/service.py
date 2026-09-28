"""Approval service layer."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import HTTPException, status
from sqlalchemy import select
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
        if data.status is not None:
            approval = await self._crud.get(approval_id)
            if approval.entity_type == ApprovalEntityType.custom.value and approval.entity_id is not None:
                from app.models.agent_run import AgentRun

                linked_run = await self.db.scalar(select(AgentRun).where(
                    AgentRun.id == approval.entity_id,
                    AgentRun.approval_request_id == approval.id,
                ))
                if linked_run is not None:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Agent 受管审批必须通过决策接口批准或拒绝",
                    )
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
        if approval.status != ApprovalStatus.pending.value:
            return approval

        payload = approval.payload
        payload_findings = payload.get("findings") if isinstance(payload, dict) else None
        review_metadata_missing = (
            isinstance(payload, dict)
            and payload.get("tool") == "open_pr"
            and (
                payload.get("review_status") != "completed"
                or payload.get("coverage_status") != "complete"
            )
        )
        review_incomplete = (
            isinstance(payload, dict)
            and (
                payload.get("review_status") in {"incomplete", "partial", "failed"}
                or payload.get("coverage_status") in {"partial", "incomplete"}
            )
        )
        has_blocking_finding = (
            isinstance(payload, dict)
            and (
                payload.get("blocking") is True
                or any(
                    isinstance(finding, dict) and finding.get("severity") == "error"
                    for finding in (payload_findings if isinstance(payload_findings, list) else [])
                )
            )
        )
        risk_override_reason = (getattr(data, "risk_override_reason", None) or "").strip()
        if (
            data.status == ApprovalStatus.approved
            and (review_metadata_missing or review_incomplete or has_blocking_finding)
            and not risk_override_reason
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="审查未完成或存在阻塞发现；人工批准必须填写风险例外原因",
            )

        decision_notes = (data.decision_notes or "").strip()
        if risk_override_reason:
            override_note = f"风险例外原因：{risk_override_reason}"
            decision_notes = "\n".join(
                item for item in (decision_notes, override_note) if item
            )

        decided_at = datetime.now(UTC).replace(tzinfo=None)
        manifest_json: str | None = None
        manifest_digest: str | None = None
        managed_run = None
        if (
            data.status == ApprovalStatus.approved
            and approval.entity_type == ApprovalEntityType.custom.value
            and approval.entity_id is not None
        ):
            from app.models.agent_run import AgentRun, AgentRunStatus
            from app.approvals.manifest import (
                ApprovalManifestError,
                approval_manifest_matches,
                approved_manifest,
                build_approval_manifest,
                canonical_json,
                manifest_hash,
                manifest_hash_matches,
                workspace_tree_digest,
            )

            candidate_run = await self.db.get(AgentRun, approval.entity_id)
            if candidate_run is not None and candidate_run.approval_request_id == approval.id:
                managed_run = candidate_run
                if managed_run.status != AgentRunStatus.awaiting_approval.value:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Agent 运行已离开审批等待状态，请为新运行重新审批",
                    )
                stored_manifest = approval.approval_manifest
                if (
                    stored_manifest is None
                    or not manifest_hash_matches(
                        stored_manifest, approval.approval_manifest_hash,
                    )
                ):
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="受管审批缺少有效的精确动作清单，请重新发起运行",
                    )
                try:
                    current_manifest = await build_approval_manifest(
                        self.db,
                        managed_run,
                        approval.payload,
                        tree_digest=await workspace_tree_digest(managed_run.workspace_path),
                    )
                except ApprovalManifestError as exc:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=f"无法验证审批输入：{exc}",
                    ) from exc
                if not approval_manifest_matches(stored_manifest, current_manifest):
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="审批动作、输入版本、审查记录或文件树已变化，请重新发起审批",
                    )
                final_manifest = approved_manifest(
                    stored_manifest, approver_id=current_user.id, decided_at=decided_at,
                )
                manifest_json = canonical_json(final_manifest)
                manifest_digest = manifest_hash(final_manifest)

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
                decision_notes=decision_notes or None,
                approver_id=current_user.id,
                decided_at=decided_at,
                **({
                    "approval_manifest_json": manifest_json,
                    "approval_manifest_hash": manifest_digest,
                } if managed_run is not None else {}),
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

        # ADR-0002/R12: approval CAS + the resume job intent commit in the
        # SAME transaction, so a process exit right after the decision still
        # leaves the resume task durable. Duplicate approvals cannot enqueue
        # twice (idempotency key on the approval id). Permission re-checks
        # happen at execution time (worker), not enqueue time.
        if (
            new_status == ApprovalStatus.approved.value
            and approval.entity_type == ApprovalEntityType.custom.value
            and approval.entity_id is not None
        ):
            from app.models.agent_run import AgentRun, AgentRunStatus
            from app.execution.input_identity import approval_resume_input_hash
            from app.models.execution_job import (
                ExecutionJob,
                ExecutionJobAction,
                ExecutionJobStatus,
            )

            linked_run = await self.db.scalar(select(AgentRun).where(
                AgentRun.id == approval.entity_id,
                AgentRun.project_id == approval.project_id,
                AgentRun.approval_request_id == approval.id,
                AgentRun.status == AgentRunStatus.awaiting_approval.value,
            ))
            if linked_run is None:
                # A custom approval can refer to an ordinary business object.
                # It is not an executable resume intent without run linkage.
                return approval

            existing = await self.db.execute(
                select(ExecutionJob).where(
                    ExecutionJob.action == ExecutionJobAction.agent_run.value,
                    ExecutionJob.idempotency_key
                    == f"approval_resume:{approval.id}",
                    ExecutionJob.status.notin_(
                        [
                            ExecutionJobStatus.succeeded.value,
                            ExecutionJobStatus.failed.value,
                        ]
                    ),
                )
            )
            if existing.scalar_one_or_none() is None:
                self.db.add(ExecutionJob(
                    project_id=approval.project_id,
                    agent_run_id=approval.entity_id,
                    lineage_status="bound",
                    action=ExecutionJobAction.agent_run.value,
                    idempotency_key=f"approval_resume:{approval.id}",
                    payload={
                        "kind": "approval_resume",
                        "run_id": str(approval.entity_id),
                        "approval_id": str(approval.id),
                        "user_id": str(current_user.id),
                        "input_hash": approval_resume_input_hash(linked_run, approval),
                    },
                ))
                await self.db.flush()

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
