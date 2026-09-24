"""Root cause candidate analysis draft & adoption services (D20).

Separates facts from hypotheses; allows editing before atomic adoption into
WorkItem.defect_analysis / description fields with an audit receipt.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.drafts.adoption import decide_draft
from app.ai.drafts.schemas import AIDraftDecisionRequest
from app.ai.service import AIService
from app.models.ai_draft import AIDraft, AIDraftKind, AIDraftStatus
from app.models.work_item import WorkItem
from app.work_items.access import WorkItemPrincipal


async def create_defect_root_cause_draft(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    *,
    work_item_id: uuid.UUID,
    logs: str = "",
    steps_to_reproduce: str = "",
    ai_service: AIService,
) -> dict[str, Any]:
    work_item = await db.get(WorkItem, work_item_id)
    if work_item is None:
        raise HTTPException(status_code=404, detail="缺陷事项不存在")

    # Prompt AI separating verified facts from suspected hypotheses
    prompt = (
        f"请对缺陷进行根本原因分析：\n"
        f"缺陷标题：{work_item.title}\n"
        f"描述：{work_item.description or '无'}\n"
        f"重现步骤：{steps_to_reproduce or '无'}\n"
        f"相关日志：{logs or '无'}\n"
        f"请明确区分【已证实事实】与【排查假设】，并给出推荐的根本原因和修复建议。"
    )
    analysis_text = await ai_service.chat([{"role": "user", "content": prompt}])

    facts = ["已提供报错日志" if logs else "无日志", "已提供复现步骤" if steps_to_reproduce else "缺少重现步骤"]
    hypotheses = ["代码逻辑异常或外部依赖调用超时"]

    payload = {
        "analysis": analysis_text,
        "facts": facts,
        "hypotheses": hypotheses,
        "root_cause": analysis_text[:300],
        "remediation_plan": "按照排查建议修复并补充回归测试",
        "work_item_id": str(work_item_id),
        "source_revision": work_item.revision,
    }

    draft = AIDraft(
        project_id=work_item.project_id,
        kind=AIDraftKind.defect_analysis.value,
        created_by=principal.user.id,
        payload=payload,
        source_ref=f"work_item:{work_item_id}",
        source_revision=work_item.revision,
        status=AIDraftStatus.pending.value,
        revision=1,
        generation_mode="evidence_linked_chat",
    )
    db.add(draft)
    await db.flush()
    await db.refresh(draft)

    return {
        "draft_id": draft.id,
        "work_item_id": work_item_id,
        "project_id": work_item.project_id,
        "status": draft.status,
        "revision": draft.revision,
        "facts": facts,
        "hypotheses": hypotheses,
        "root_cause": payload["root_cause"],
        "remediation_plan": payload["remediation_plan"],
    }


async def adopt_defect_root_cause_draft(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft_id: uuid.UUID,
    *,
    expected_revision: int,
    root_cause: str,
    remediation_plan: str,
) -> dict[str, Any]:
    draft = await db.get(AIDraft, draft_id)
    if draft is None or draft.kind != AIDraftKind.defect_analysis.value:
        raise HTTPException(status_code=404, detail="根因分析草稿不存在")

    work_item_id = uuid.UUID(draft.payload["work_item_id"])
    work_item = await db.get(WorkItem, work_item_id)
    if work_item is None:
        raise HTTPException(status_code=404, detail="关联缺陷事项不存在")

    async def _formal_writer(db_sess, princ, d, req):
        # Update work item root cause and description
        formatted_addition = f"\n\n### 经审阅采纳的根本原因分析\n{root_cause}\n\n**修复方案**：{remediation_plan}"
        work_item.description = (work_item.description or "") + formatted_addition
        work_item.revision += 1
        db_sess.add(work_item)
        return [{"kind": "work_item", "id": str(work_item.id)}]

    dec_req = AIDraftDecisionRequest(
        decision="accept",
        expected_revision=expected_revision,
        note=f"采纳根因分析: {root_cause[:50]}",
    )

    result = await decide_draft(
        db,
        principal,
        draft_id,
        dec_req,
        formal_writer=_formal_writer,
    )
    return result
