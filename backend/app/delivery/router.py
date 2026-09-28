"""Read and create API for the durable provider-publication ledger."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.ci_integration.schemas import PublicationCheckSummary
from app.ci_integration.service import reconcile_publication_checks
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.delivery.publication import (
    create_publication_intent,
    get_publication_intent,
    list_publication_intents,
)
from app.delivery.verification import summarize_publication_checks
from app.delivery.publication_schemas import (
    PublicationIntentCreate,
    PublicationIntentResponse,
)
from app.models.delivery_publication import (
    DeliveryPublicationIntent,
    DeliveryPublicationStatus,
)
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.work_items.access import WorkItemPrincipal

router = APIRouter(prefix="/delivery/publications", tags=["交付发布"])


@router.post(
    "/",
    response_model=PublicationIntentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_publication(
    request: PublicationIntentCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DeliveryPublicationIntent:
    return await create_publication_intent(
        db,
        WorkItemPrincipal.from_request(current_user),
        request,
    )


@router.get("/", response_model=list[PublicationIntentResponse])
async def list_publications(
    project_id: uuid.UUID,
    status_filter: DeliveryPublicationStatus | None = Query(None, alias="status"),
    limit: int = Query(100, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[DeliveryPublicationIntent]:
    return await list_publication_intents(
        db,
        WorkItemPrincipal.from_request(current_user),
        project_id=project_id,
        status_filter=status_filter,
        limit=limit,
    )


@router.get("/{intent_id}", response_model=PublicationIntentResponse)
async def get_publication(
    intent_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DeliveryPublicationIntent:
    return await get_publication_intent(
        db,
        WorkItemPrincipal.from_request(current_user),
        intent_id,
    )


@router.get(
    "/{intent_id}/checks",
    response_model=PublicationCheckSummary,
    tags=["CI 检查"],
)
async def get_publication_checks(
    intent_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PublicationCheckSummary:
    await get_publication_intent(
        db,
        WorkItemPrincipal.from_request(current_user),
        intent_id,
    )
    return await summarize_publication_checks(db, intent_id)


@router.post(
    "/{intent_id}/checks/reconcile",
    response_model=PublicationCheckSummary,
    tags=["CI 检查"],
)
async def reconcile_publication_check_state(
    intent_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PublicationCheckSummary:
    principal = WorkItemPrincipal.from_request(current_user)
    publication = await get_publication_intent(db, principal, intent_id)
    await ensure_project_permission(
        db,
        current_user,
        publication.project_id,
        PermissionResource.integrations,
        PermissionAction.administer,
    )
    return await reconcile_publication_checks(db, intent_id)
