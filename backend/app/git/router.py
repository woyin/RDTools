"""Git / repositories router: CRUD + git operations."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.git.schemas import (
    CommitInfo,
    FileTreeItem,
    RepositoryCreate,
    RepositoryResponse,
    RepositoryUpdate,
)
from app.git.service import GitService
from app.models.repository import Repository
from app.models.user import User

router = APIRouter(prefix="/repos", tags=["git"])


@router.get("/", response_model=list[RepositoryResponse])
async def list_repositories(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.repositories, PermissionAction.view,
    )
    query = select(Repository)
    if project_id:
        query = query.where(Repository.project_id == project_id)
    result = await db.execute(query)
    return result.scalars().all()


@router.post(
    "/", response_model=RepositoryResponse, status_code=status.HTTP_201_CREATED
)
async def create_repository(
    data: RepositoryCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, data.project_id,
        PermissionResource.repositories, PermissionAction.create,
    )
    _validate_repository_url(data.url)
    repo = Repository(**data.model_dump())
    db.add(repo)
    await db.flush()
    await db.refresh(repo)
    return repo


@router.get("/{repo_id}", response_model=RepositoryResponse)
async def get_repository(
    repo_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Repository).where(Repository.id == repo_id))
    repo = result.scalar_one_or_none()
    if not repo:
        raise HTTPException(status_code=404, detail="仓库不存在")
    await ensure_project_permission(
        db, current_user, repo.project_id,
        PermissionResource.repositories, PermissionAction.view,
    )
    await ensure_project_permission(
        db, current_user, repo.project_id,
        PermissionResource.repositories, PermissionAction.view,
    )
    await ensure_project_permission(
        db, current_user, repo.project_id,
        PermissionResource.repositories, PermissionAction.view,
    )
    await ensure_project_permission(
        db, current_user, repo.project_id,
        PermissionResource.repositories, PermissionAction.delete,
    )
    await ensure_project_permission(
        db, current_user, repo.project_id,
        PermissionResource.repositories, PermissionAction.edit,
    )
    await ensure_project_permission(
        db, current_user, repo.project_id,
        PermissionResource.repositories, PermissionAction.view,
    )
    return repo


@router.put("/{repo_id}", response_model=RepositoryResponse)
async def update_repository(
    repo_id: uuid.UUID,
    data: RepositoryUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Repository).where(Repository.id == repo_id))
    repo = result.scalar_one_or_none()
    if not repo:
        raise HTTPException(status_code=404, detail="仓库不存在")

    update_data = data.model_dump(exclude_unset=True)
    if "url" in update_data:
        _validate_repository_url(update_data["url"])
    for field, value in update_data.items():
        setattr(repo, field, value)

    await db.flush()
    await db.refresh(repo)
    return repo


@router.delete("/{repo_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_repository(
    repo_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Repository).where(Repository.id == repo_id))
    repo = result.scalar_one_or_none()
    if not repo:
        raise HTTPException(status_code=404, detail="仓库不存在")
    await db.delete(repo)
    await db.flush()


async def _get_repo_dir(repo: Repository):
    """Ensure the repository is cloned and return the local path."""
    try:
        return await GitService.ensure_cloned(repo.url, str(repo.id))
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=f"Git 操作失败: {exc}")


@router.get("/{repo_id}/commits", response_model=list[CommitInfo])
async def list_commits(
    repo_id: uuid.UUID,
    ref: str | None = None,
    path: str | None = None,
    limit: int = Query(20, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Repository).where(Repository.id == repo_id))
    repo = result.scalar_one_or_none()
    if not repo:
        raise HTTPException(status_code=404, detail="仓库不存在")

    repo_dir = await _get_repo_dir(repo)
    effective_ref = ref or repo.default_branch or "HEAD"
    limit = min(max(limit, 1), 100)

    try:
        return await GitService.list_commits(repo_dir, effective_ref, limit, path)
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=f"Git 操作失败: {exc}")


@router.get("/{repo_id}/tree", response_model=list[FileTreeItem])
async def list_tree(
    repo_id: uuid.UUID,
    ref: str | None = None,
    path: str = "",
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Repository).where(Repository.id == repo_id))
    repo = result.scalar_one_or_none()
    if not repo:
        raise HTTPException(status_code=404, detail="仓库不存在")

    repo_dir = await _get_repo_dir(repo)
    effective_ref = ref or repo.default_branch or "HEAD"

    try:
        return await GitService.list_tree(repo_dir, effective_ref, path)
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=f"Git 操作失败: {exc}")


@router.get("/{repo_id}/blob")
async def get_blob(
    repo_id: uuid.UUID,
    path: str,
    ref: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Repository).where(Repository.id == repo_id))
    repo = result.scalar_one_or_none()
    if not repo:
        raise HTTPException(status_code=404, detail="仓库不存在")

    repo_dir = await _get_repo_dir(repo)
    effective_ref = ref or repo.default_branch or "HEAD"

    try:
        content = await GitService.get_file_content(repo_dir, effective_ref, path)
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=f"Git 操作失败: {exc}")

    return {"content": content, "path": path}


def _validate_repository_url(url: str) -> None:
    from urllib.parse import urlsplit

    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise HTTPException(
            status_code=400, detail="仓库 URL 必须使用不含凭据的 HTTPS 地址"
        )
