"""Release management router."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService, get_ai_service
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.release import Release
from app.models.user import User
from app.releases.schemas import (
    ReleaseCreate,
    ReleaseItemCreate,
    ReleaseItemResponse,
    ReleaseItemUpdate,
    ReleaseNotesDraftRequest,
    ReleaseNotesDraftResponse,
    ReleaseResponse,
    ReleaseUpdate,
)
from app.releases.service import ReleaseService

router = APIRouter(prefix="/releases", tags=["发布管理"])


@router.get("/", response_model=list[ReleaseResponse])
async def list_releases(
    project_id: uuid.UUID | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if project_id is None:
        raise HTTPException(status_code=400, detail="project_id 必填")
    if project_id:
        await ensure_project_permission(
            db,
            current_user,
            project_id,
            PermissionResource.releases,
            PermissionAction.view,
        )
    service = ReleaseService(db)
    return await service.list_releases(project_id=project_id, skip=skip, limit=limit)


@router.post("/", response_model=ReleaseResponse, status_code=status.HTTP_201_CREATED)
async def create_release(
    data: ReleaseCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db,
        current_user,
        data.project_id,
        PermissionResource.releases,
        PermissionAction.create,
    )
    service = ReleaseService(db)
    return await service.create_release(data)


@router.get("/{release_id}", response_model=ReleaseResponse)
async def get_release(
    release_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = ReleaseService(db)
    release = await service.get_release(release_id)
    await ensure_project_permission(
        db,
        current_user,
        release.project_id,
        PermissionResource.releases,
        PermissionAction.view,
    )
    return release


@router.put("/{release_id}", response_model=ReleaseResponse)
async def update_release(
    release_id: uuid.UUID,
    data: ReleaseUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = ReleaseService(db)
    release = await service.get_release(release_id)

    await ensure_project_permission(
        db,
        current_user,
        release.project_id,
        PermissionResource.releases,
        PermissionAction.edit,
    )
    return await service.update_release(release_id, data, current_user)


@router.delete("/{release_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_release(
    release_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = ReleaseService(db)
    release = await service.get_release(release_id)

    await ensure_project_permission(
        db,
        current_user,
        release.project_id,
        PermissionResource.releases,
        PermissionAction.delete,
    )
    await service.delete_release(release_id)


@router.get("/{release_id}/items", response_model=list[ReleaseItemResponse])
async def list_release_items(
    release_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = ReleaseService(db)
    release = await service.get_release(release_id)

    await ensure_project_permission(
        db,
        current_user,
        release.project_id,
        PermissionResource.releases,
        PermissionAction.view,
    )
    return await service.list_release_items(release_id)


@router.post(
    "/{release_id}/items",
    response_model=ReleaseItemResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_release_item(
    release_id: uuid.UUID,
    data: ReleaseItemCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = ReleaseService(db)
    release = await service.get_release(release_id)

    await ensure_project_permission(
        db,
        current_user,
        release.project_id,
        PermissionResource.releases,
        PermissionAction.edit,
    )
    return await service.create_release_item(release_id, data)


@router.put("/{release_id}/items/{item_id}", response_model=ReleaseItemResponse)
async def update_release_item(
    release_id: uuid.UUID,
    item_id: uuid.UUID,
    data: ReleaseItemUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = ReleaseService(db)
    release = await service.get_release(release_id)
    await ensure_project_permission(
        db, current_user, release.project_id,
        PermissionResource.releases, PermissionAction.edit,
    )
    return await service.update_release_item(release_id, item_id, data)


@router.delete("/{release_id}/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_release_item(
    release_id: uuid.UUID,
    item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = ReleaseService(db)
    release = await service.get_release(release_id)
    await ensure_project_permission(
        db, current_user, release.project_id,
        PermissionResource.releases, PermissionAction.delete,
    )
    await service.delete_release_item(release_id, item_id)


@router.post("/{release_id}/notes/draft", response_model=ReleaseNotesDraftResponse)
async def draft_release_notes(
    release_id: uuid.UUID,
    data: ReleaseNotesDraftRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    service = ReleaseService(db)
    release = await service.get_release(release_id)

    await ensure_project_permission(
        db,
        current_user,
        release.project_id,
        PermissionResource.releases,
        PermissionAction.view,
    )
    notes, _ = await service.draft_release_notes(release_id, data, ai_service)
    return ReleaseNotesDraftResponse(release_id=release_id, notes=notes, draft=notes)
