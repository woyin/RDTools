"""Typed intake draft: persisted preview + reviewed adoption (D09).

The old preview was ephemeral — adoption re-ran the model and could silently
diverge from what the user reviewed. Now the preview persists as a typed
AIDraft (kind=intake) carrying the raw text and the candidate fields;
adoption creates the formal WorkItem + IntakeSource through the governed
create use case in one transaction, WITHOUT calling the model again.
"""

from __future__ import annotations

import uuid

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.drafts.adoption import decide_draft
from app.ai.drafts.schemas import AIDraftCreate, AIDraftDecisionRequest
from app.models.ai_draft import AIDraft, AIDraftKind, AIDraftStatus
from app.models.project import Project
from app.work_items.access import WorkItemPrincipal
from app.work_items.commands import create_work_item as create_work_item_command
from app.work_items.schemas import WorkItemCreate


async def create_intake_draft(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    *,
    project_id: uuid.UUID,
    raw_text: str,
    suggestion: dict,
    source_type: str = "manual",
    source_url: str | None = None,
    source_reference: str | None = None,
    ai_generation_mode: str | None = None,
    ai_generation_model: str | None = None,
) -> AIDraft:
    """Persist the reviewed intake preview as an adoptable typed draft.

    The raw text and provenance are stored INSIDE the draft: regeneration
    can never lose the original wording, and adoption uses exactly this
    reviewed version (no second model call).
    """
    payload = {
        "title": suggestion.get("title") or raw_text.splitlines()[0][:200],
        "description": suggestion.get("description") or raw_text,
        "type": suggestion.get("type") or "task",
        "priority": suggestion.get("priority") or "medium",
        "acceptance_criteria": suggestion.get("acceptance_criteria"),
        "raw_text": raw_text,
        "source": {
            "type": source_type,
            "url": source_url,
            "reference": source_reference,
        },
        "degraded": bool(suggestion.get("degraded")),
    }
    create = AIDraftCreate(
        kind=AIDraftKind.intake,
        project_id=project_id,
        payload=payload,
        generation_mode=ai_generation_mode,
        generation_model=ai_generation_model,
    )
    create.validate_payload()

    draft = AIDraft(
        project_id=project_id,
        kind=AIDraftKind.intake.value,
        created_by=principal.user.id,
        payload=create.payload,
        source_ref=None,
        generation_mode=ai_generation_mode,
        generation_model=ai_generation_model,
    )
    db.add(draft)
    await db.flush()
    return draft


async def list_intake_drafts(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    *,
    project_id: uuid.UUID | None = None,
    pending_only: bool = True,
    limit: int = 50,
) -> list[AIDraft]:
    """Pending intake drafts the caller can resume reviewing."""
    from sqlalchemy import or_, select

    from app.models.team import ProjectMember
    from app.models.user import UserRole

    user = principal.user
    conditions = [AIDraft.kind == AIDraftKind.intake.value]
    if pending_only:
        conditions.append(AIDraft.status == AIDraftStatus.pending.value)
    if project_id is not None:
        conditions.append(AIDraft.project_id == project_id)
    if user.role != UserRole.admin.value:
        member_of = select(ProjectMember.project_id).where(
            ProjectMember.user_id == user.id
        )
        owned = select(Project.id).where(Project.owner_id == user.id)
        conditions.append(
            or_(AIDraft.project_id.in_(member_of), AIDraft.project_id.in_(owned))
        )
    if principal.scopes.restricts_projects():
        conditions.append(AIDraft.project_id.in_(principal.scopes.projects))
    stmt = (
        select(AIDraft)
        .where(*conditions)
        .order_by(AIDraft.created_at.desc())
        .limit(limit)
    )
    return list((await db.execute(stmt)).scalars().all())


async def get_intake_draft(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft_id: uuid.UUID,
) -> AIDraft:
    draft = await db.get(AIDraft, draft_id)
    if draft is None or draft.kind != AIDraftKind.intake.value:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="草稿不存在")
    if principal.scopes.restricts_projects() and str(draft.project_id) not in (
        principal.scopes.projects
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="草稿不存在")
    from app.core.permissions import ensure_project_permission
    from app.models.permission import PermissionAction, PermissionResource

    await ensure_project_permission(
        db, principal.user, draft.project_id,
        PermissionResource.work_items, PermissionAction.view,
    )
    return draft


async def adopt_intake_draft(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft_id: uuid.UUID,
    request: AIDraftDecisionRequest,
    overrides: dict | None = None,
) -> dict:
    """Adopt a reviewed intake draft through the shared decision protocol.

    The formal writer creates the WorkItem (governed create use case) in the
    same transaction — with the exact reviewed payload and no additional
    model call.
    """
    draft = await db.get(AIDraft, draft_id)
    if draft is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="草稿不存在")
    if draft.kind != AIDraftKind.intake.value:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="不是 Intake 草稿")

    from app.core.permissions import ensure_project_permission
    from app.models.permission import PermissionAction, PermissionResource

    if draft.project_id is not None:
        await ensure_project_permission(
            db,
            principal.user,
            draft.project_id,
            PermissionResource.work_items,
            PermissionAction.create,
        )

    async def _formal_writer(db, principal, draft, request):
        from app.models.work_item import IntakeSource

        payload = dict(draft.payload)
        # The reviewed version wins: user edits made in the UI override the
        # stored suggestion fields without a second model call.
        for key in ("title", "description", "type", "priority",
                    "acceptance_criteria"):
            if overrides and overrides.get(key) is not None:
                payload[key] = overrides[key]
        create = WorkItemCreate(
            title=payload["title"],
            description=payload.get("description"),
            type=payload.get("type", "task"),
            priority=payload.get("priority", "medium"),
            acceptance_criteria=payload.get("acceptance_criteria"),
            project_id=draft.project_id,
        )
        work_item = await create_work_item_command(
            db, principal, create, entrypoint="intake_draft"
        )
        # Provenance travels with the item, same transaction.
        source = payload.get("source") or {}
        db.add(IntakeSource(
            work_item=work_item,
            source_type=source.get("type", "manual"),
            raw_text=payload.get("raw_text", ""),
            source_url=source.get("url"),
            source_reference=source.get("reference"),
            created_by_id=principal.user.id,
        ))
        await db.flush()
        return [{"id": str(work_item.id), "kind": "work_item"}]

    outcome = await decide_draft(db, principal, draft_id, request, formal_writer=_formal_writer)

    # Provenance: link the draft to the created work item so the source
    # association stays traceable from either side. Replays return plain
    # id strings — nothing new to link.
    created = outcome.get("created") or []
    if created and isinstance(created[0], dict):
        work_item_id = uuid.UUID(created[0]["id"])
        draft.source_ref = f"work_item:{work_item_id}"
        await db.flush()
        outcome["work_item_id"] = str(work_item_id)
    elif created:
        outcome["work_item_id"] = str(created[0])
    else:
        outcome["work_item_id"] = None
    return outcome
