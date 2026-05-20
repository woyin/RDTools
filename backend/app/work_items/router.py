"""Unified work item router."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService, get_ai_service
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.models.work_item import IntakeSource, WorkItem
from app.work_items.schemas import (
    BulkOperationRequest,
    BulkOperationResponse,
    BulkStatusUpdateRequest,
    IntakeCreate,
    IntakeImportRequest,
    IntakeImportResponse,
    IntakePreviewResponse,
    IntakeResponse,
    WorkItemCreate,
    WorkItemResponse,
    WorkItemStatusUpdate,
    WorkItemUpdate,
)
from app.work_items.service import (
    clarify_raw_intake,
    ensure_status_transition,
    suggestion_to_json_text,
)

router = APIRouter(prefix="/work-items", tags=["统一事项池"])


@router.get("/", response_model=list[WorkItemResponse])
async def list_work_items(
    portfolio_id: uuid.UUID | None = None,
    team_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    status_filter: str | None = Query(None, alias="status"),
    type_filter: str | None = Query(None, alias="type"),
    owner_id: uuid.UUID | None = None,
    limit: int = 100,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = select(WorkItem)
    if portfolio_id:
        query = query.where(WorkItem.portfolio_id == portfolio_id)
    if team_id:
        query = query.where(WorkItem.team_id == team_id)
    if project_id:
        query = query.where(WorkItem.project_id == project_id)
    if status_filter:
        query = query.where(WorkItem.status == status_filter)
    if type_filter:
        query = query.where(WorkItem.type == type_filter)
    if owner_id:
        query = query.where(WorkItem.owner_id == owner_id)
    result = await db.execute(query.order_by(WorkItem.created_at.desc()).limit(limit))
    return result.scalars().all()


@router.post("/", response_model=WorkItemResponse, status_code=status.HTTP_201_CREATED)
async def create_work_item(
    data: WorkItemCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    work_item = WorkItem(**data.model_dump(), reporter_id=current_user.id)
    db.add(work_item)
    await db.flush()
    await db.refresh(work_item)
    return work_item


@router.post("/intake", response_model=IntakeResponse, status_code=status.HTTP_201_CREATED)
async def intake_work_item(
    data: IntakeCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    suggestion, degraded = await clarify_raw_intake(ai_service, data.raw_text)
    title = suggestion.get("title") if isinstance(suggestion, dict) else None
    description = suggestion.get("description") if isinstance(suggestion, dict) else data.raw_text
    item_type = suggestion.get("type") if isinstance(suggestion, dict) else "task"
    priority = suggestion.get("priority") if isinstance(suggestion, dict) else "medium"
    acceptance_criteria = suggestion.get("acceptance_criteria") if isinstance(suggestion, dict) else None
    risk = suggestion.get("risk") if isinstance(suggestion, dict) else None
    work_item = WorkItem(
        title=title or data.raw_text.strip().splitlines()[0][:120] or "未整理事项",
        description=description or data.raw_text,
        type=item_type or "task",
        priority=priority or "medium",
        status="needs_triage",
        portfolio_id=data.portfolio_id,
        team_id=data.team_id,
        project_id=data.project_id,
        acceptance_criteria=acceptance_criteria,
        risk=risk,
        source_summary=data.source_reference,
        reporter_id=current_user.id,
    )
    db.add(work_item)
    await db.flush()
    intake = IntakeSource(
        work_item_id=work_item.id,
        source_type=data.source_type.value,
        raw_text=data.raw_text,
        source_url=data.source_url,
        source_reference=data.source_reference,
        created_by_id=current_user.id,
        ai_suggestion=suggestion_to_json_text(suggestion),
    )
    db.add(intake)
    await db.flush()
    await db.refresh(work_item)
    return IntakeResponse(
        intake_id=intake.id,
        work_item=work_item,
        ai_suggestion=suggestion,
        degraded=degraded,
    )


@router.post("/intake/preview", response_model=IntakePreviewResponse)
async def preview_work_item_intake(
    data: IntakeCreate,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    suggestion, degraded = await clarify_raw_intake(ai_service, data.raw_text)
    return IntakePreviewResponse(ai_suggestion=suggestion, degraded=degraded)


@router.post("/import", response_model=IntakeImportResponse)
async def import_work_items(
    data: IntakeImportRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    created: list[WorkItem] = []
    failed = []
    for index, item in enumerate(data.items):
        raw = item.raw_text.strip()
        if not raw:
            failed.append({"index": index, "raw_text": item.raw_text, "reason": "内容为空"})
            continue
        if len(raw) > 5000:
            failed.append({"index": index, "raw_text": item.raw_text[:120], "reason": "内容超过 5000 字"})
            continue
        work_item = WorkItem(
            title=raw.splitlines()[0][:120],
            description=raw,
            type="task",
            status="needs_triage",
            priority="medium",
            portfolio_id=data.portfolio_id,
            team_id=data.team_id,
            project_id=data.project_id,
            source_summary=item.source_reference,
            reporter_id=current_user.id,
        )
        db.add(work_item)
        await db.flush()
        intake = IntakeSource(
            work_item_id=work_item.id,
            source_type=data.source_type.value,
            raw_text=raw,
            source_reference=item.source_reference,
            created_by_id=current_user.id,
        )
        db.add(intake)
        created.append(work_item)
    await db.flush()
    for work_item in created:
        await db.refresh(work_item)
    return IntakeImportResponse(created=created, failed=failed)


@router.get("/{work_item_id}", response_model=WorkItemResponse)
async def get_work_item(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(WorkItem).where(WorkItem.id == work_item_id))
    work_item = result.scalar_one_or_none()
    if not work_item:
        raise HTTPException(status_code=404, detail="事项不存在")
    return work_item


@router.put("/{work_item_id}", response_model=WorkItemResponse)
async def update_work_item(
    work_item_id: uuid.UUID,
    data: WorkItemUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(WorkItem).where(WorkItem.id == work_item_id))
    work_item = result.scalar_one_or_none()
    if not work_item:
        raise HTTPException(status_code=404, detail="事项不存在")
    update_data = data.model_dump(exclude_unset=True)
    if "status" in update_data:
        ensure_status_transition(
            work_item.status,
            getattr(update_data["status"], "value", update_data["status"]),
        )
    for field, value in update_data.items():
        setattr(work_item, field, getattr(value, "value", value))
    await db.flush()
    await db.refresh(work_item)
    return work_item


@router.patch("/{work_item_id}/status", response_model=WorkItemResponse)
async def update_work_item_status(
    work_item_id: uuid.UUID,
    data: WorkItemStatusUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(WorkItem).where(WorkItem.id == work_item_id))
    work_item = result.scalar_one_or_none()
    if not work_item:
        raise HTTPException(status_code=404, detail="事项不存在")
    try:
        ensure_status_transition(work_item.status, data.status.value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    work_item.status = data.status.value
    await db.flush()
    await db.refresh(work_item)
    return work_item


# --- Bulk operations ---


@router.post("/bulk", response_model=BulkOperationResponse)
async def bulk_operations(
    data: BulkOperationRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = BulkOperationResponse()
    errors = []

    # Bulk create
    if data.create:
        for item in data.create:
            work_item = WorkItem(
                **item.model_dump(),
                portfolio_id=data.portfolio_id,
                team_id=data.team_id,
                project_id=data.project_id,
                reporter_id=current_user.id,
            )
            db.add(work_item)
            await db.flush()
            await db.refresh(work_item)
            result.created.append(work_item)

    # Bulk update
    if data.update:
        for item in data.update:
            update_result = await db.execute(
                select(WorkItem).where(WorkItem.id == item.id)
            )
            work_item = update_result.scalar_one_or_none()
            if not work_item:
                errors.append({"id": str(item.id), "error": "事项不存在"})
                continue
            update_data = item.model_dump(exclude_unset=True, exclude={"id"})
            for field, value in update_data.items():
                setattr(work_item, field, getattr(value, "value", value) if hasattr(value, "value") else value)
            await db.flush()
            await db.refresh(work_item)
            result.updated.append(work_item)

    # Bulk delete
    if data.delete:
        for item in data.delete:
            delete_result = await db.execute(
                select(WorkItem).where(WorkItem.id == item.id)
            )
            work_item = delete_result.scalar_one_or_none()
            if not work_item:
                errors.append({"id": str(item.id), "error": "事项不存在"})
                continue
            await db.delete(work_item)
            await db.flush()
            result.deleted.append(item.id)

    result.errors = errors
    return result


@router.put("/bulk/status", response_model=list[WorkItemResponse])
async def bulk_status_update(
    data: BulkStatusUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    updated = []
    for item_id in data.ids:
        result = await db.execute(select(WorkItem).where(WorkItem.id == item_id))
        work_item = result.scalar_one_or_none()
        if not work_item:
            continue
        try:
            ensure_status_transition(work_item.status, data.status.value)
        except ValueError:
            continue
        work_item.status = data.status.value
        await db.flush()
        await db.refresh(work_item)
        updated.append(work_item)
    return updated


# --- Sub-task / tree endpoints ---


@router.get("/{work_item_id}/children", response_model=list[WorkItemResponse])
async def get_child_work_items(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(WorkItem)
        .where(WorkItem.parent_id == work_item_id)
        .order_by(WorkItem.created_at.asc())
    )
    return result.scalars().all()


@router.get("/{work_item_id}/tree", response_model=list[WorkItemResponse])
async def get_work_item_tree(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get the full subtree rooted at the given work item (BFS)."""
    all_items: list[WorkItem] = []

    # Get root item
    root_result = await db.execute(
        select(WorkItem).where(WorkItem.id == work_item_id)
    )
    root = root_result.scalar_one_or_none()
    if not root:
        raise HTTPException(status_code=404, detail="事项不存在")
    all_items.append(root)

    # BFS through children
    queue = [work_item_id]
    visited = {work_item_id}
    while queue:
        parent_id = queue.pop(0)
        child_result = await db.execute(
            select(WorkItem).where(WorkItem.parent_id == parent_id)
        )
        children = child_result.scalars().all()
        for child in children:
            if child.id not in visited:
                visited.add(child.id)
                all_items.append(child)
                queue.append(child.id)

    return all_items
