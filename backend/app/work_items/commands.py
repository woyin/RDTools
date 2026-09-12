"""Governed write use cases for Work Items.

Creation (and later: updates, assignments, transitions) flows through these
commands so every entry point — Web router, MCP tools, built-in agents —
applies the same permission, owner, association, and audit rules. Commands
flush their writes; the caller owns the transaction boundary.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.audit_logs.service import AuditService
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.work_items.access import (
    WorkItemPrincipal,
    ensure_work_item_associations,
    ensure_work_item_owner,
)
from app.work_items.schemas import WorkItemCreate
from app.models.work_item import WorkItem


async def create_work_item(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    data: WorkItemCreate,
    *,
    entrypoint: str = "http",
) -> WorkItem:
    """Create one work item under the governed rules.

    Validates project create permission, owner eligibility, and association
    coherence; inserts the item with the acting identity as reporter; and
    writes the creation audit entry in the same transaction. The caller
    commits on success — an audit failure aborts the whole write.
    """
    if data.project_id:
        await ensure_project_permission(
            db, principal.user, data.project_id,
            PermissionResource.work_items, PermissionAction.create,
        )
    await ensure_work_item_owner(db, data.owner_id, data.project_id)
    await ensure_work_item_associations(
        db,
        project_id=data.project_id,
        portfolio_id=data.portfolio_id,
        team_id=data.team_id,
        parent_id=data.parent_id,
    )

    work_item = WorkItem(**data.model_dump(), reporter_id=principal.user.id)
    db.add(work_item)
    await db.flush()
    await db.refresh(work_item)

    await AuditService.log_action(
        db,
        user_id=principal.user.id,
        action="work_item.create",
        entity_type="work_item",
        entity_id=str(work_item.id),
        changes={
            "title": work_item.title,
            "type": work_item.type,
            "status": work_item.status,
            "project_id": str(work_item.project_id) if work_item.project_id else None,
            "owner_id": str(work_item.owner_id) if work_item.owner_id else None,
            "revision": work_item.revision,
            "entrypoint": entrypoint,
        },
        actor_type=principal.user.actor_type,
    )
    return work_item
