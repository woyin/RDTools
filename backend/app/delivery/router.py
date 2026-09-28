"""Read and create API for the durable provider-publication ledger."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.delivery.publication import (
    create_publication_intent,
    get_publication_intent,
    list_publication_intents,
)
from app.delivery.publication_schemas import (
    PublicationIntentCreate,
    PublicationIntentResponse,
)
from app.models.delivery_publication import (
    DeliveryPublicationIntent,
    DeliveryPublicationStatus,
)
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
