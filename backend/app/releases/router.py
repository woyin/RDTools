"""Release management router."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.release import Release, ReleaseItem
from app.models.user import User
from app.models.work_item import WorkItem
from app.releases.schemas import (
    ReleaseCreate,
    ReleaseItemCreate,
    ReleaseItemResponse,
    ReleaseItemUpdate,
    ReleaseResponse,
    ReleaseUpdate,
)

router = APIRouter(prefix="/releases", tags=["发布管理"])


@router.get("/", response_model=list[ReleaseResponse])
async def list_releases(
    project_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = select(Release)
    if project_id:
        query = query.where(Release.project_id == project_id)
    result = await db.execute(query.order_by(Release.created_at.desc()))
    return result.scalars().all()


@router.post("/", response_model=ReleaseResponse, status_code=status.HTTP_201_CREATED)
async def create_release(
    data: ReleaseCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    release = Release(**data.model_dump())
    db.add(release)
    await db.flush()
    await db.refresh(release)
    return release


@router.get("/{release_id}", response_model=ReleaseResponse)
async def get_release(
    release_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Release).where(Release.id == release_id))
    release = result.scalar_one_or_none()
    if not release:
        raise HTTPException(status_code=404, detail="发布记录不存在")
    return release


@router.put("/{release_id}", response_model=ReleaseResponse)
async def update_release(
    release_id: uuid.UUID,
    data: ReleaseUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Release).where(Release.id == release_id))
    release = result.scalar_one_or_none()
    if not release:
        raise HTTPException(status_code=404, detail="发布记录不存在")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(release, field, getattr(value, "value", value))
    await db.flush()
    await db.refresh(release)
    return release


@router.get("/{release_id}/items", response_model=list[ReleaseItemResponse])
async def list_release_items(
    release_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(ReleaseItem).where(ReleaseItem.release_id == release_id)
    )
    return result.scalars().all()


@router.post("/{release_id}/items", response_model=ReleaseItemResponse, status_code=status.HTTP_201_CREATED)
async def create_release_item(
    release_id: uuid.UUID,
    data: ReleaseItemCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    title = data.title
    if data.work_item_id:
        work_item_result = await db.execute(
            select(WorkItem).where(WorkItem.id == data.work_item_id)
        )
        work_item = work_item_result.scalar_one_or_none()
        if not work_item:
            raise HTTPException(status_code=404, detail="事项不存在")
        title = title or work_item.title
    item = ReleaseItem(release_id=release_id, **data.model_dump(exclude={"title"}), title=title)
    db.add(item)
    await db.flush()
    await db.refresh(item)
    return item


@router.put("/{release_id}/items/{item_id}", response_model=ReleaseItemResponse)
async def update_release_item(
    release_id: uuid.UUID,
    item_id: uuid.UUID,
    data: ReleaseItemUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(ReleaseItem).where(
            ReleaseItem.release_id == release_id,
            ReleaseItem.id == item_id,
        )
    )
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="发布项不存在")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(item, field, getattr(value, "value", value))
    await db.flush()
    await db.refresh(item)
    return item
