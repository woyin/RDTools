"""Git integration router.

Git webhook handling is done through the integrations webhook receiver.
This module is kept for potential future dedicated endpoints.
"""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.integration import GitWorkItemLink, Integration
from app.models.user import User
from app.work_items.access import WorkItemPrincipal, get_visible_work_item

router = APIRouter(prefix="/git-integration", tags=["Git 集成"])


@router.get("/work-items/{work_item_id}/links")
async def list_work_item_git_links(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List provider links only after the work item itself is visible."""
    item = await get_visible_work_item(
        db, WorkItemPrincipal.from_request(current_user), work_item_id,
    )
    if item.project_id is None:
        return {"links": []}
    rows = (await db.execute(
        select(GitWorkItemLink, Integration)
        .join(Integration, Integration.id == GitWorkItemLink.integration_id)
        .where(
            GitWorkItemLink.project_id == item.project_id,
            GitWorkItemLink.work_item_id == item.id,
        )
        .order_by(GitWorkItemLink.created_at.desc(), GitWorkItemLink.link_type)
    )).all()
    return {
        "links": [
            {
                "id": link.id,
                "link_type": link.link_type,
                "external_id": link.external_id,
                "title": link.title,
                "url": link.url,
                "branch": link.branch,
                "author": link.author,
                "integration_id": integration.id,
                "integration_name": integration.name,
                "provider": integration.integration_type,
                "created_at": link.created_at,
            }
            for link, integration in rows
        ]
    }
