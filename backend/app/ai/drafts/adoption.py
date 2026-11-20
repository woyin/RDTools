"""Shared transactional adoption base for typed AI drafts (D08).

Extracts the behavior proven by the test-case draft flow (D03): CAS the
pending draft to decided, run the kind's formal-record writer, and persist
the receipt + decision-ledger entry in the SAME transaction. The kind owns
formal-record creation; this module owns the decision protocol.
"""

from __future__ import annotations

import uuid
from typing import Any, Awaitable, Callable

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit_logs.service import AuditService
from app.core.execution_context import get_execution_context
from app.ai.decisions import record_decision
from app.ai.drafts.schemas import AIDraftDecisionRequest
from app.models.ai_decision import AIDecisionType
from app.models.ai_draft import AIDraft, AIDraftStatus
from app.models.ai_draft_adoption import AIDraftAdoption
from app.work_items.access import WorkItemPrincipal


def _content_hash(draft_id: uuid.UUID, request: AIDraftDecisionRequest) -> str:
    import hashlib
    import json

    payload = json.dumps(
        {
            "draft_id": str(draft_id),
            "decision": request.decision,
            "expected_revision": request.expected_revision,
            "note": request.note or "",
            "selected_fields": sorted(request.selected_fields),
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


async def _replay_receipt(
    db: AsyncSession, draft_id: uuid.UUID, operation_id: str, request_hash: str
) -> dict[str, Any] | None:
    result = await db.execute(
        select(AIDraftAdoption).where(
            AIDraftAdoption.draft_id == draft_id,
            AIDraftAdoption.operation_id == operation_id,
        )
    )
    receipt = result.scalar_one_or_none()
    if receipt is None:
        return None
    if receipt.request_hash != request_hash:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="操作 ID 已被其他请求使用，且请求内容不一致",
        )
    return {
        "replayed": True,
        "receipt_id": receipt.id,
        "created": receipt.created_case_ids or [],
    }


async def _resolve_claim_conflict(
    db: AsyncSession,
    draft_id: uuid.UUID,
    request: AIDraftDecisionRequest,
    request_hash: str,
) -> dict[str, Any]:
    """Explain a lost CAS claim; replay a committed receipt when one exists."""
    current = await db.get(AIDraft, draft_id)
    if current is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="草稿不存在")
    await db.refresh(current)
    if current.status != AIDraftStatus.pending.value:
        # The winning transaction may have committed the receipt while
        # this CAS waited on its row lock. Re-read so a concurrent retry
        # with the same operation_id receives the durable response.
        if request.operation_id:
            replay = await _replay_receipt(
                db, draft_id, request.operation_id, request_hash
            )
            if replay is not None:
                return replay
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="草稿已被处理，不能重复决策"
        )
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT, detail="草稿已被其他人更新，请刷新后重试"
    )


async def _record_adoption(
    db: AsyncSession,
    *,
    principal: WorkItemPrincipal,
    draft: AIDraft,
    draft_id: uuid.UUID,
    request: AIDraftDecisionRequest,
) -> None:
    """Write the audit entry and decision-ledger record for one adoption."""
    context = get_execution_context()
    # A rejection adopts nothing, so its audit row records no selected field.
    adopted_fields = (
        sorted(request.selected_fields) if request.decision == "accept" else []
    )
    await AuditService.log_work_item_mutation(
        db,
        user_id=principal.user.id,
        action="ai_draft.decision",
        entity_id=str(draft_id),
        entrypoint=context.entrypoint if context else "http",
        extra={
            "kind": draft.kind,
            "decision": request.decision,
            "selected_fields": adopted_fields,
            "adopted_fields_count": len(adopted_fields),
        },
        actor_type=principal.user.actor_type,
    )
    await record_decision(
        db,
        subject_type="ai_draft",
        subject_id=draft_id,
        decision=AIDecisionType.accepted.value if request.decision == "accept" else AIDecisionType.rejected.value,
        user_id=principal.user.id,
        note=request.note,
        project_id=draft.project_id,
        generation_batch_id=draft.id,
        task_type=draft.kind,
        prompt_version=draft.prompt_version,
        generated_at=draft.created_at,
    )


async def decide_draft(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft_id: uuid.UUID,
    request: AIDraftDecisionRequest,
    *,
    formal_writer: Callable[[AsyncSession, WorkItemPrincipal, AIDraft, AIDraftDecisionRequest], Awaitable[list[dict[str, Any]]]],
) -> dict[str, Any]:
    """Decide one pending typed draft under the shared protocol.

    ``formal_writer`` creates the kind's formal records and returns a list
    of {"id": ..., "kind": ...} references. Everything commits together with
    the caller's transaction: a failure in any part rolls all of it back.
    """
    draft = await db.get(AIDraft, draft_id)
    if draft is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="草稿不存在")

    request_hash = _content_hash(draft_id, request)
    if request.operation_id:
        replay = await _replay_receipt(db, draft_id, request.operation_id, request_hash)
        if replay is not None:
            return replay

    if draft.status != AIDraftStatus.pending.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="草稿已被处理，不能重复决策"
        )

    # CAS claim: exactly one competing decider wins.
    claim = await db.execute(
        update(AIDraft)
        .where(
            AIDraft.id == draft_id,
            AIDraft.status == AIDraftStatus.pending.value,
            AIDraft.revision == request.expected_revision,
        )
        .values(
            status=(
                AIDraftStatus.accepted.value
                if request.decision == "accept"
                else AIDraftStatus.rejected.value
            ),
            decision_note=request.note,
            revision=AIDraft.revision + 1,
        )
        .returning(AIDraft.id)
    )
    if claim.scalar_one_or_none() is None:
        return await _resolve_claim_conflict(db, draft_id, request, request_hash)

    created: list[dict[str, Any]] = []
    if request.decision == "accept":
        created = await formal_writer(db, principal, draft, request)

    receipt = AIDraftAdoption(
        draft_id=draft_id,
        operation_id=request.operation_id,
        request_hash=request_hash,
        decision=request.decision == "accept",
        decided_by=principal.user.id,
        created_case_ids=[str(entry["id"]) for entry in created],
        feedback=request.note,
    )
    db.add(receipt)

    await _record_adoption(
        db,
        principal=principal,
        draft=draft,
        draft_id=draft_id,
        request=request,
    )
    await db.flush()
    return {"replayed": False, "receipt_id": receipt.id, "created": created}


def ensure_same_project(*subjects: uuid.UUID | None, project_id: uuid.UUID) -> None:
    """No cross-project subject references: everything must be in-project."""
    for subject in subjects:
        if subject is not None and subject != project_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="引用对象不属于该项目",
            )
