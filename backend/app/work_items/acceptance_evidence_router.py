"""F3: acceptance evidence endpoints (list, create, delete).

Mounted by the route-registration task; the service module holds every rule.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.work_items.acceptance_evidence import (
    AcceptanceEvidenceCreate,
    create_acceptance_evidence,
    delete_acceptance_evidence,
    list_acceptance_evidence,
)
from app.work_items.access import WorkItemPrincipal

router = APIRouter(prefix="/work-items", tags=["统一事项池"])


@router.get("/{work_item_id}/acceptance-evidence")
async def read_acceptance_evidence(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """List the item's evidence with the current revision's conclusion."""
    return await list_acceptance_evidence(
        db, WorkItemPrincipal.from_request(user), work_item_id
    )


@router.post("/{work_item_id}/acceptance-evidence", status_code=status.HTTP_201_CREATED)
async def add_acceptance_evidence(
    work_item_id: uuid.UUID,
    payload: AcceptanceEvidenceCreate,
    response: Response,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Append one evidence row; a repeated payload returns the stored row (200)."""
    row, created = await create_acceptance_evidence(
        db, WorkItemPrincipal.from_request(user), work_item_id, payload
    )
    if not created:
        response.status_code = status.HTTP_200_OK
    return {
        "id": str(row.id),
        "kind": row.kind,
        "url": row.url,
        "title": row.title,
        "sha": row.sha,
        "test_name": row.test_name,
        "test_status": row.test_status,
        "verdict": row.verdict,
        "note": row.note,
        "work_item_revision": row.work_item_revision,
        "created_by": str(row.created_by),
    }


@router.delete(
    "/{work_item_id}/acceptance-evidence/{evidence_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_acceptance_evidence(
    work_item_id: uuid.UUID,
    evidence_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Response:
    """Delete one evidence row and audit the removal."""
    await delete_acceptance_evidence(
        db, WorkItemPrincipal.from_request(user), work_item_id, evidence_id
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
