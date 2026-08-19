"""Wiki router: HTTP mapping only (use cases live in service)."""

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.permission import PermissionAction
from app.models.user import User
from app.wiki import service as svc
from app.wiki.schemas import (
    WikiCommentCreate,
    WikiCommentResponse,
    WikiPageCreate,
    WikiPageResponse,
    WikiPageTreeResponse,
    WikiPageUpdate,
    WikiPageVersionResponse,
    WikiSearchResult,
    WikiSpaceCreate,
    WikiSpaceResponse,
    WikiSpaceUpdate,
)

router = APIRouter(prefix="/wiki", tags=["wiki"])


# ===========================================================================
# Spaces
# ===========================================================================

@router.get("/spaces", response_model=list[WikiSpaceResponse])
async def list_spaces(
    project_id: uuid.UUID = Query(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await svc.authorize_project(db, current_user, project_id, PermissionAction.view)
    return await svc.list_spaces(db, project_id)


@router.post(
    "/spaces", response_model=WikiSpaceResponse, status_code=status.HTTP_201_CREATED
)
async def create_space(
    data: WikiSpaceCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await svc.authorize_project(db, current_user, data.project_id, PermissionAction.edit)
    return await svc.create_space(db, data.model_dump())


@router.get("/spaces/{space_id}", response_model=WikiSpaceResponse)
async def get_space(
    space_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    space = await svc.get_space(db, space_id)
    await svc.authorize_project(db, current_user, space.project_id, PermissionAction.view)
    return space


@router.put("/spaces/{space_id}", response_model=WikiSpaceResponse)
async def update_space(
    space_id: uuid.UUID,
    data: WikiSpaceUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    space = await svc.get_space(db, space_id)
    await svc.authorize_project(db, current_user, space.project_id, PermissionAction.edit)
    return await svc.update_space(db, space_id, data.model_dump(exclude_unset=True))


@router.delete("/spaces/{space_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_space(
    space_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    space = await svc.get_space(db, space_id)
    await svc.authorize_project(db, current_user, space.project_id, PermissionAction.delete)
    await svc.delete_space(db, space_id)


# ===========================================================================
# Pages
# ===========================================================================

@router.get("/pages", response_model=list[WikiPageResponse])
async def list_pages(
    space_id: uuid.UUID = Query(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pid = await svc.space_project_id(db, space_id)
    await svc.authorize_project(db, current_user, pid, PermissionAction.view)
    return await svc.list_pages(db, space_id)


@router.get("/pages/tree", response_model=list[WikiPageTreeResponse])
async def get_page_tree(
    space_id: uuid.UUID = Query(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pid = await svc.space_project_id(db, space_id)
    await svc.authorize_project(db, current_user, pid, PermissionAction.view)
    return await svc.get_page_tree(db, space_id)


@router.post(
    "/pages", response_model=WikiPageResponse, status_code=status.HTTP_201_CREATED
)
async def create_page(
    data: WikiPageCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pid = await svc.space_project_id(db, data.space_id)
    await svc.authorize_project(db, current_user, pid, PermissionAction.edit)
    return await svc.create_page(db, current_user, data.model_dump())


@router.get("/pages/{page_id}", response_model=WikiPageResponse)
async def get_page(
    page_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pid = await svc.page_project_id(db, page_id)
    await svc.authorize_project(db, current_user, pid, PermissionAction.view)
    return await svc.get_page(db, page_id)


@router.put("/pages/{page_id}", response_model=WikiPageResponse)
async def update_page(
    page_id: uuid.UUID,
    data: WikiPageUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pid = await svc.page_project_id(db, page_id)
    await svc.authorize_project(db, current_user, pid, PermissionAction.edit)
    return await svc.update_page(db, current_user, page_id, data.model_dump(exclude_unset=True))


@router.delete("/pages/{page_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_page(
    page_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pid = await svc.page_project_id(db, page_id)
    await svc.authorize_project(db, current_user, pid, PermissionAction.delete)
    await svc.delete_page(db, page_id)


# ===========================================================================
# Versions
# ===========================================================================

@router.get(
    "/pages/{page_id}/versions", response_model=list[WikiPageVersionResponse]
)
async def list_page_versions(
    page_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pid = await svc.page_project_id(db, page_id)
    await svc.authorize_project(db, current_user, pid, PermissionAction.view)
    return await svc.list_page_versions(db, page_id)


@router.get(
    "/pages/{page_id}/versions/{version_id}",
    response_model=WikiPageVersionResponse,
)
async def get_page_version(
    page_id: uuid.UUID,
    version_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pid = await svc.page_project_id(db, page_id)
    await svc.authorize_project(db, current_user, pid, PermissionAction.view)
    return await svc.get_page_version(db, page_id, version_id)


# ===========================================================================
# Comments
# ===========================================================================

@router.get(
    "/pages/{page_id}/comments", response_model=list[WikiCommentResponse]
)
async def list_comments(
    page_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pid = await svc.page_project_id(db, page_id)
    await svc.authorize_project(db, current_user, pid, PermissionAction.view)
    return await svc.list_comments(db, page_id)


@router.post(
    "/pages/{page_id}/comments",
    response_model=WikiCommentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_comment(
    page_id: uuid.UUID,
    data: WikiCommentCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pid = await svc.page_project_id(db, page_id)
    await svc.authorize_project(db, current_user, pid, PermissionAction.view)
    return await svc.create_comment(db, current_user, page_id, data.model_dump())


@router.delete("/comments/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_comment(
    comment_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    comment = await svc.get_comment(db, comment_id)
    pid = await svc.page_project_id(db, comment.page_id)
    await svc.authorize_project(db, current_user, pid, PermissionAction.view)
    await svc.delete_comment(db, current_user, comment_id)


# ===========================================================================
# Search
# ===========================================================================

@router.get("/search", response_model=list[WikiSearchResult])
async def search_pages(
    q: str = Query(..., min_length=1),
    project_id: uuid.UUID = Query(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await svc.authorize_project(db, current_user, project_id, PermissionAction.view)
    return await svc.search_pages(db, q, project_id)
