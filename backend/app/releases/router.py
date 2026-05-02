"""Release management router."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService, get_ai_service
from app.automations.service import trigger_automations
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.core.workflows import ensure_workflow_transition
from app.models.permission import PermissionAction, PermissionResource
from app.models.release import Release, ReleaseItem
from app.models.user import User
from app.models.work_item import WorkItem
from app.models.workflow import WorkflowEntityType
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

router = APIRouter(prefix="/releases", tags=["发布管理"])


@router.get("/", response_model=list[ReleaseResponse])
async def list_releases(
    project_id: uuid.UUID | None = None,
    skip: int = 0,
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if project_id:
        await ensure_project_permission(
            db,
            current_user,
            project_id,
            PermissionResource.releases,
            PermissionAction.view,
        )
    query = select(Release)
    if project_id:
        query = query.where(Release.project_id == project_id)
    result = await db.execute(query.order_by(Release.created_at.desc()).offset(skip).limit(limit))
    return result.scalars().all()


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
    result = await db.execute(select(Release).where(Release.id == release_id))
    release = result.scalar_one_or_none()
    if not release:
        raise HTTPException(status_code=404, detail="发布记录不存在")

    await ensure_project_permission(
        db,
        current_user,
        release.project_id,
        PermissionResource.releases,
        PermissionAction.edit,
    )
    update_data = data.model_dump(exclude_unset=True)
    if "status" in update_data:
        next_status = getattr(update_data["status"], "value", update_data["status"])
        await ensure_workflow_transition(
            db,
            current_user,
            release.project_id,
            WorkflowEntityType.release,
            release.status,
            next_status,
        )
        await trigger_automations(
            db,
            release.project_id,
            "status_changed",
            f"release:{release.id}:{release.status}->{next_status}",
            current_user.id,
        )
        if next_status == "ready":
            await trigger_automations(
                db,
                release.project_id,
                "release_ready",
                f"release:{release.id}:ready",
                current_user.id,
            )
    for field, value in update_data.items():
        setattr(release, field, getattr(value, "value", value))
    await db.flush()
    await db.refresh(release)
    return release


@router.delete("/{release_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_release(
    release_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Release).where(Release.id == release_id))
    release = result.scalar_one_or_none()
    if not release:
        raise HTTPException(status_code=404, detail="发布记录不存在")

    await ensure_project_permission(
        db,
        current_user,
        release.project_id,
        PermissionResource.releases,
        PermissionAction.delete,
    )
    await db.delete(release)
    await db.flush()


@router.get("/{release_id}/items", response_model=list[ReleaseItemResponse])
async def list_release_items(
    release_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    release_result = await db.execute(select(Release).where(Release.id == release_id))
    release = release_result.scalar_one_or_none()
    if not release:
        raise HTTPException(status_code=404, detail="发布记录不存在")
    await ensure_project_permission(
        db,
        current_user,
        release.project_id,
        PermissionResource.releases,
        PermissionAction.view,
    )
    result = await db.execute(
        select(ReleaseItem).where(ReleaseItem.release_id == release_id)
    )
    return result.scalars().all()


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
    release_result = await db.execute(select(Release).where(Release.id == release_id))
    release = release_result.scalar_one_or_none()
    if not release:
        raise HTTPException(status_code=404, detail="发布记录不存在")

    await ensure_project_permission(
        db,
        current_user,
        release.project_id,
        PermissionResource.releases,
        PermissionAction.edit,
    )
    title = data.title
    if data.work_item_id:
        work_item_result = await db.execute(
            select(WorkItem).where(WorkItem.id == data.work_item_id)
        )
        work_item = work_item_result.scalar_one_or_none()
        if not work_item:
            raise HTTPException(status_code=404, detail="事项不存在")
        title = title or work_item.title
    item = ReleaseItem(
        release_id=release_id,
        **data.model_dump(exclude={"title"}),
        title=title,
    )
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

    release = await db.get(Release, release_id)
    if release:
        await ensure_project_permission(
            db,
            current_user,
            release.project_id,
            PermissionResource.releases,
            PermissionAction.edit,
        )
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(item, field, getattr(value, "value", value))
    await db.flush()
    await db.refresh(item)
    return item


@router.delete("/{release_id}/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_release_item(
    release_id: uuid.UUID,
    item_id: uuid.UUID,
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

    release = await db.get(Release, release_id)
    if release:
        await ensure_project_permission(
            db,
            current_user,
            release.project_id,
            PermissionResource.releases,
            PermissionAction.delete,
        )
    await db.delete(item)
    await db.flush()


@router.post("/{release_id}/notes/draft", response_model=ReleaseNotesDraftResponse)
async def draft_release_notes(
    release_id: uuid.UUID,
    data: ReleaseNotesDraftRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    release_result = await db.execute(select(Release).where(Release.id == release_id))
    release = release_result.scalar_one_or_none()
    if not release:
        raise HTTPException(status_code=404, detail="发布记录不存在")
    await ensure_project_permission(
        db,
        current_user,
        release.project_id,
        PermissionResource.releases,
        PermissionAction.view,
    )
    item_result = await db.execute(
        select(ReleaseItem).where(ReleaseItem.release_id == release_id)
    )
    items = list(item_result.scalars().all())
    context_lines = [
        f"受众：{data.audience}",
        f"发布名称：{release.name}",
        f"版本：{release.version}",
        f"状态：{release.status}",
        f"现有发布说明：{release.release_notes or '无'}",
    ]
    if data.include_risks:
        context_lines.append(f"风险摘要：{release.risk_summary or '无'}")
    if data.include_test_status:
        context_lines.append("验证状态：请根据发布项状态推断，并标注需要人工补充的地方。")
    context_lines.append("发布项：")
    for item in items:
        context_lines.append(
            f"- {item.title} | 状态：{item.status} | 风险：{item.risk or '无'} | 备注：{item.notes or '无'}"
        )
    if data.extra_notes:
        context_lines.append(f"补充说明：{data.extra_notes}")
    try:
        notes = await ai_service.draft_release_notes("\n".join(context_lines))
    except Exception as exc:
        notes = "\n".join(
            [
                f"# {release.name} {release.version}",
                "",
                "## 发布摘要",
                release.description or "待补充发布摘要。",
                "",
                "## 发布项",
                *(f"- {item.title}（{item.status}）" for item in items),
                "",
                "## 已知风险",
                release.risk_summary or f"AI 发布说明生成失败：{exc}",
            ]
        )
    release.release_notes = notes
    await db.flush()
    return ReleaseNotesDraftResponse(release_id=release_id, notes=notes, draft=notes)
