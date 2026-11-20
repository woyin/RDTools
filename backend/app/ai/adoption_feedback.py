"""F4: post-adoption quality feedback for one AI decision receipt (§4.4).

Two subjects share one contract: a typed AI draft receipt (ai_draft_adoptions)
and an applied schedule suggestion receipt (ai_schedule_adoptions). Each
receipt carries exactly one quality_feedback JSON value; resubmitting
overwrites it.

The feedback is a quality signal only: it never changes business state, never
enters the decision ledger, and the audit row records the choice and the reason
length but never the reason text.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit_logs.service import AuditService
from app.core.deps import get_current_user
from app.core.database import get_db
from app.core.execution_context import get_execution_context
from app.core.permissions import ensure_project_permission
from app.models.ai_draft import AIDraft, AIDraftStatus
from app.models.ai_draft_adoption import AIDraftAdoption
from app.models.ai_schedule import AIScheduleSuggestion
from app.models.ai_schedule_adoption import AIScheduleAdoption
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User, UserRole
from app.work_items.access import WorkItemPrincipal

Usefulness = Literal["useful", "not_useful"]

# One shared refusal: feedback is only meaningful after the human decided.
NOT_DECIDED_MESSAGE = "请先采纳或拒绝，再提交质量反馈"
NOT_REVIEWER_MESSAGE = "只有采纳人可以提交质量反馈"


class AdoptionFeedbackRequest(BaseModel):
    """The one feedback body both subjects accept."""

    model_config = ConfigDict(extra="forbid")

    usefulness: Usefulness
    reason: str | None = Field(default=None, max_length=200)


class AdoptionFeedbackResponse(BaseModel):
    """The stored feedback, or all nulls when this caller has none stored."""

    usefulness: Usefulness | None = None
    reason: str | None = None
    updated_at: str | None = None


def feedback_value(usefulness: str, reason: str | None) -> dict[str, Any]:
    """The frozen stored shape: usefulness, reason and a server timestamp."""
    return {
        "usefulness": usefulness,
        "reason": reason,
        "updated_at": datetime.now(UTC).isoformat(),
    }


def _empty_feedback() -> AdoptionFeedbackResponse:
    return AdoptionFeedbackResponse()


def _readable_feedback(
    stored: dict[str, Any] | None, *, decided_by: uuid.UUID, viewer: User
) -> AdoptionFeedbackResponse:
    """Only the decision author sees the stored reason; others get nulls."""
    if not stored or decided_by != viewer.id:
        return _empty_feedback()
    return AdoptionFeedbackResponse(
        usefulness=stored.get("usefulness"),
        reason=stored.get("reason"),
        updated_at=stored.get("updated_at"),
    )


async def _may_administer(db: AsyncSession, user: User, project_id: uuid.UUID) -> bool:
    """Project administrator: settings.administer on top of the caller's role."""
    if user.role == UserRole.admin.value:
        return True
    try:
        await ensure_project_permission(
            db, user, project_id, PermissionResource.settings, PermissionAction.administer
        )
    except HTTPException:
        return False
    return True


async def _ensure_feedback_actor(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    *,
    project_id: uuid.UUID,
    receipt_decided_by: uuid.UUID,
    resource: PermissionResource,
) -> None:
    """The decision author or a project administrator, holding the edit cell."""
    principal._ensure_scope_allows_project(project_id)
    await ensure_project_permission(
        db, principal.user, project_id, resource, PermissionAction.edit
    )
    if receipt_decided_by == principal.user.id:
        return
    if await _may_administer(db, principal.user, project_id):
        return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=NOT_REVIEWER_MESSAGE)


async def _draft_receipt(
    db: AsyncSession, draft_id: uuid.UUID
) -> tuple[AIDraft, AIDraftAdoption]:
    """Resolve a decided draft and its receipt, or refuse with 409."""
    draft = await db.get(AIDraft, draft_id)
    if draft is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="草稿不存在")
    receipt = await db.scalar(
        select(AIDraftAdoption)
        .where(AIDraftAdoption.draft_id == draft_id)
        .order_by(AIDraftAdoption.created_at.desc())
        .limit(1)
    )
    if (
        receipt is None
        or draft.status not in (AIDraftStatus.accepted.value, AIDraftStatus.rejected.value)
    ):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=NOT_DECIDED_MESSAGE)
    return draft, receipt


async def submit_draft_feedback(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft_id: uuid.UUID,
    request: AdoptionFeedbackRequest,
) -> AdoptionFeedbackResponse:
    """Store the one quality feedback value on a decided draft receipt."""
    draft, receipt = await _draft_receipt(db, draft_id)
    await _ensure_feedback_actor(
        db,
        principal,
        project_id=draft.project_id,
        receipt_decided_by=receipt.decided_by,
        resource=PermissionResource.work_items,
    )
    value = feedback_value(request.usefulness, request.reason)
    receipt.quality_feedback = value
    await db.flush()
    await _audit_feedback(
        db,
        principal=principal,
        action="ai_draft.adoption_feedback",
        entity_id=str(draft_id),
        request=request,
    )
    return AdoptionFeedbackResponse(**value)


async def get_draft_feedback(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft_id: uuid.UUID,
) -> AdoptionFeedbackResponse:
    """Return this reviewer's own stored feedback; never another person's."""
    draft, receipt = await _draft_receipt(db, draft_id)
    await _ensure_feedback_actor(
        db,
        principal,
        project_id=draft.project_id,
        receipt_decided_by=receipt.decided_by,
        resource=PermissionResource.work_items,
    )
    return _readable_feedback(
        receipt.quality_feedback, decided_by=receipt.decided_by, viewer=principal.user
    )


async def _schedule_receipt(
    db: AsyncSession,
    sprint_id: uuid.UUID,
    suggestion_id: uuid.UUID,
) -> tuple[AIScheduleSuggestion, AIScheduleAdoption]:
    """Resolve an applied suggestion of this sprint and its receipt, or 409."""
    suggestion = await db.get(AIScheduleSuggestion, suggestion_id)
    if suggestion is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="建议不存在")
    if suggestion.sprint_id is not None and suggestion.sprint_id != sprint_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="建议不属于该迭代")
    receipt = await db.scalar(
        select(AIScheduleAdoption)
        .where(AIScheduleAdoption.suggestion_id == suggestion_id)
        .order_by(AIScheduleAdoption.created_at.desc())
        .limit(1)
    )
    if receipt is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=NOT_DECIDED_MESSAGE)
    return suggestion, receipt


async def submit_schedule_feedback(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    sprint_id: uuid.UUID,
    suggestion_id: uuid.UUID,
    request: AdoptionFeedbackRequest,
) -> AdoptionFeedbackResponse:
    """Store the one quality feedback value on an applied suggestion receipt."""
    suggestion, receipt = await _schedule_receipt(db, sprint_id, suggestion_id)
    await _ensure_feedback_actor(
        db,
        principal,
        project_id=suggestion.project_id,
        receipt_decided_by=receipt.decided_by,
        resource=PermissionResource.sprints,
    )
    value = feedback_value(request.usefulness, request.reason)
    receipt.quality_feedback = value
    await db.flush()
    await _audit_feedback(
        db,
        principal=principal,
        action="ai_schedule_suggestion.adoption_feedback",
        entity_id=str(suggestion_id),
        request=request,
    )
    return AdoptionFeedbackResponse(**value)


async def get_schedule_feedback(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    sprint_id: uuid.UUID,
    suggestion_id: uuid.UUID,
) -> AdoptionFeedbackResponse:
    """Return this reviewer's own stored feedback for one applied suggestion."""
    _suggestion, receipt = await _schedule_receipt(db, sprint_id, suggestion_id)
    await _ensure_feedback_actor(
        db,
        principal,
        project_id=_suggestion.project_id,
        receipt_decided_by=receipt.decided_by,
        resource=PermissionResource.sprints,
    )
    return _readable_feedback(
        receipt.quality_feedback, decided_by=receipt.decided_by, viewer=principal.user
    )


async def _audit_feedback(
    db: AsyncSession,
    *,
    principal: WorkItemPrincipal,
    action: str,
    entity_id: str,
    request: AdoptionFeedbackRequest,
) -> None:
    """Record the signal without the reason text (§5.3 sanitization)."""
    context = get_execution_context()
    await AuditService.log_work_item_mutation(
        db,
        user_id=principal.user.id,
        action=action,
        entity_id=entity_id,
        entrypoint=context.entrypoint if context else "http",
        extra={
            "usefulness": request.usefulness,
            "reason_length": len(request.reason or ""),
            "has_reason": request.reason is not None,
        },
        actor_type=principal.user.actor_type,
    )


# --- HTTP surface (registered by the integration owner) ---------------------

draft_feedback_router = APIRouter(prefix="/work-items", tags=["AI 草稿采纳反馈"])
schedule_feedback_router = APIRouter(prefix="/sprints", tags=["AI 排期采纳反馈"])


@draft_feedback_router.post(
    "/ai-drafts/{draft_id}/adoption-feedback",
    response_model=AdoptionFeedbackResponse,
)
async def submit_draft_adoption_feedback(
    draft_id: uuid.UUID,
    request: AdoptionFeedbackRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AdoptionFeedbackResponse:
    """提交或覆盖一次草稿采纳质量反馈。"""
    return await submit_draft_feedback(
        db, WorkItemPrincipal.from_request(current_user), draft_id, request
    )


@draft_feedback_router.get(
    "/ai-drafts/{draft_id}/adoption-feedback",
    response_model=AdoptionFeedbackResponse,
)
async def read_draft_adoption_feedback(
    draft_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AdoptionFeedbackResponse:
    """读取本人已提交的草稿采纳质量反馈。"""
    return await get_draft_feedback(
        db, WorkItemPrincipal.from_request(current_user), draft_id
    )


@schedule_feedback_router.post(
    "/{sprint_id}/schedule-suggestions/{suggestion_id}/feedback",
    response_model=AdoptionFeedbackResponse,
)
async def submit_schedule_adoption_feedback(
    sprint_id: uuid.UUID,
    suggestion_id: uuid.UUID,
    request: AdoptionFeedbackRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AdoptionFeedbackResponse:
    """提交或覆盖一次排期建议采纳质量反馈。"""
    return await submit_schedule_feedback(
        db, WorkItemPrincipal.from_request(current_user), sprint_id, suggestion_id, request
    )


@schedule_feedback_router.get(
    "/{sprint_id}/schedule-suggestions/{suggestion_id}/feedback",
    response_model=AdoptionFeedbackResponse,
)
async def read_schedule_adoption_feedback(
    sprint_id: uuid.UUID,
    suggestion_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AdoptionFeedbackResponse:
    """读取本人已提交的排期建议采纳质量反馈。"""
    return await get_schedule_feedback(
        db, WorkItemPrincipal.from_request(current_user), sprint_id, suggestion_id
    )
