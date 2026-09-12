"""Unified work item router."""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService, get_ai_service
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.models.coding_agent_run import CodingAgentRun
from app.models.work_item import WorkItem
from app.work_items.access import (
    WorkItemPrincipal,
    ensure_work_item_access,
    ensure_work_item_associations,
    ensure_work_item_owner,
    get_visible_work_item,
    visible_work_items_query,
)
from app.work_items.schemas import (
    BulkOperationRequest,
    BulkOperationResponse,
    BulkStatusUpdateRequest,
    IntakeCreate,
    IntakeImportFailure,
    IntakeImportRequest,
    IntakeImportResponse,
    IntakePreviewResponse,
    IntakeResponse,
    WorkItemCreate,
    WorkItemResponse,
    WorkItemStatusUpdate,
    WorkItemUpdate,
)
from app.work_items.service import clarify_raw_intake
from app.work_items.intake import (
    build_intake_draft,
    import_failure_dict,
    persist_import,
    persist_intake,
    validate_import_items,
)
from app.work_items.operations import (
    build_bulk_work_items,
    load_work_items_in_order,
    persist_bulk_work_items,
)
from app.work_items.status import (
    BatchStatusTransitionRejected,
    WorkItemStatusConflict,
    WorkItemStatusNotFound,
    WorkItemStatusRejected,
    change_work_item_status,
    change_work_items_status,
)
from app.work_items.queries import tree_work_items_query

router = APIRouter(prefix="/work-items", tags=["统一事项池"])


@router.get("/", response_model=list[WorkItemResponse])
async def list_work_items(
    portfolio_id: uuid.UUID | None = None,
    team_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    status_filter: str | None = Query(None, alias="status"),
    type_filter: str | None = Query(None, alias="type"),
    owner_id: uuid.UUID | None = None,
    limit: int = Query(100, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if project_id:
        await ensure_project_permission(
            db, current_user, project_id,
            PermissionResource.work_items, PermissionAction.view,
        )
    result = await db.execute(
        visible_work_items_query(
            WorkItemPrincipal.from_request(current_user),
            portfolio_id=portfolio_id,
            team_id=team_id,
            project_id=project_id,
            status_filter=status_filter,
            type_filter=type_filter,
            owner_id=owner_id,
            limit=limit,
        )
    )
    return result.scalars().all()


@router.post("/", response_model=WorkItemResponse, status_code=status.HTTP_201_CREATED)
async def create_work_item(
    data: WorkItemCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if data.project_id:
        await ensure_project_permission(
            db, current_user, data.project_id,
            PermissionResource.work_items, PermissionAction.create,
        )
    await ensure_work_item_owner(db, data.owner_id, data.project_id)
    await ensure_work_item_associations(
        db,
        project_id=data.project_id,
        portfolio_id=data.portfolio_id,
        team_id=data.team_id,
        parent_id=data.parent_id,
    )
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
    if data.project_id:
        await ensure_project_permission(
            db, current_user, data.project_id,
            PermissionResource.work_items, PermissionAction.create,
        )
    suggestion, degraded = await clarify_raw_intake(ai_service, data.raw_text)
    work_item, intake = await persist_intake(
        db,
        draft=build_intake_draft(data.raw_text, suggestion),
        suggestion=suggestion,
        source_type=data.source_type.value,
        source_url=data.source_url,
        source_reference=data.source_reference,
        created_by_id=current_user.id,
        portfolio_id=data.portfolio_id,
        team_id=data.team_id,
        project_id=data.project_id,
    )
    return IntakeResponse(
        intake_id=intake.id,
        work_item=WorkItemResponse.model_validate(work_item),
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
    if data.project_id:
        await ensure_project_permission(
            db, current_user, data.project_id,
            PermissionResource.work_items, PermissionAction.create,
        )
    drafts, failures = validate_import_items(
        [(item.raw_text, item.source_reference) for item in data.items]
    )
    created = await persist_import(
        db,
        drafts=drafts,
        source_type=data.source_type.value,
        created_by_id=current_user.id,
        portfolio_id=data.portfolio_id,
        team_id=data.team_id,
        project_id=data.project_id,
    )
    return IntakeImportResponse(
        created=[WorkItemResponse.model_validate(work_item) for work_item in created],
        failed=[IntakeImportFailure(**import_failure_dict(failure)) for failure in failures],
    )


@router.get("/{work_item_id}", response_model=WorkItemResponse)
async def get_work_item(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await get_visible_work_item(
        db, WorkItemPrincipal.from_request(current_user), work_item_id
    )


@router.put("/{work_item_id}", response_model=WorkItemResponse)
async def update_work_item(
    work_item_id: uuid.UUID,
    data: WorkItemUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    principal = WorkItemPrincipal.from_request(current_user)
    work_item = await get_visible_work_item(
        db, principal, work_item_id, PermissionAction.edit
    )
    update_data = data.model_dump(exclude_unset=True)
    if "owner_id" in update_data:
        await ensure_work_item_owner(db, update_data["owner_id"], work_item.project_id)
    if any(k in update_data for k in ("parent_id", "team_id", "portfolio_id")):
        await ensure_work_item_associations(
            db,
            project_id=work_item.project_id,
            portfolio_id=update_data.get("portfolio_id", work_item.portfolio_id),
            team_id=update_data.get("team_id", work_item.team_id),
            parent_id=update_data.get("parent_id", work_item.parent_id),
            work_item_id=work_item.id,
        )
    expected_revision = update_data.pop("expected_revision", None)
    if "status" in update_data:
        try:
            work_item = await change_work_item_status(
                db,
                current_user,
                work_item_id,
                getattr(update_data["status"], "value", update_data["status"]),
                expected_revision=expected_revision,
                work_item=work_item,
                check_permission=False,
            )
        except WorkItemStatusRejected as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except WorkItemStatusConflict as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="事项已被其他人更新，请刷新后重试",
            ) from exc
        update_data.pop("status")
    for field, value in update_data.items():
        setattr(work_item, field, getattr(value, "value", value))
    await db.flush()
    await db.refresh(work_item)
    return work_item


@router.get("/{work_item_id}/coding-agent-runs", response_model=list[dict])
async def list_work_item_code_agent_runs(
    work_item_id: uuid.UUID,
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """工作项关联的 coding agent 运行（交付证据链）。"""
    result = await db.execute(select(WorkItem).where(WorkItem.id == work_item_id))
    work_item = result.scalar_one_or_none()
    if not work_item:
        raise HTTPException(status_code=404, detail="事项不存在")
    if work_item.project_id:
        await ensure_project_permission(
            db, current_user, work_item.project_id,
            PermissionResource.work_items, PermissionAction.view,
        )
    runs = await db.execute(
        select(CodingAgentRun)
        .where(CodingAgentRun.work_item_id == work_item_id)
        .order_by(CodingAgentRun.created_at.desc())
        .limit(limit)
    )
    return [
        {
            "id": str(r.id), "agent_name": r.agent_name, "status": r.status,
            "work_item_id": str(r.work_item_id) if r.work_item_id else None,
            "summary": r.summary,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "finished_at": r.finished_at.isoformat() if r.finished_at else None,
        }
        for r in runs.scalars().all()
    ]


@router.patch("/{work_item_id}/status", response_model=WorkItemResponse)
async def update_work_item_status(
    work_item_id: uuid.UUID,
    data: WorkItemStatusUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return await change_work_item_status(
            db,
            current_user,
            work_item_id,
            data.status.value,
            expected_revision=data.expected_revision,
        )
    except WorkItemStatusRejected as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except WorkItemStatusConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="事项已被其他人更新，请刷新后重试",
        ) from exc
    except WorkItemStatusNotFound as exc:
        raise HTTPException(status_code=404, detail="事项不存在") from exc


# --- Bulk operations ---


async def _bulk_create_items(
    db: AsyncSession,
    current_user: User,
    data: BulkOperationRequest,
) -> list[WorkItem]:
    """Create the requested items, enforcing project create permission."""
    if not data.create:
        return []
    if data.project_id:
        await ensure_project_permission(
            db, current_user, data.project_id,
            PermissionResource.work_items, PermissionAction.create,
        )
    return await persist_bulk_work_items(
        db,
        build_bulk_work_items(
            [item.model_dump() for item in data.create],
            portfolio_id=data.portfolio_id,
            team_id=data.team_id,
            project_id=data.project_id,
            reporter_id=current_user.id,
        ),
    )


async def _apply_status_change_for_bulk(
    db: AsyncSession,
    current_user: User,
    item_id: uuid.UUID,
    work_item: WorkItem,
    requested_status: Any,
    expected_revision: int | None,
) -> tuple[WorkItem, None] | tuple[None, dict]:
    """Run the governed status use case; map rejections to bulk errors.

    Returns ``(updated_item, None)`` or ``(None, error_entry)``.
    """
    try:
        return await change_work_item_status(
            db,
            current_user,
            item_id,
            getattr(requested_status, "value", requested_status),
            expected_revision=expected_revision,
            work_item=work_item,
            check_permission=False,
        ), None
    except WorkItemStatusRejected as exc:
        return None, {"id": str(item_id), "code": "invalid_transition", "error": str(exc)}
    except WorkItemStatusConflict:
        return None, {
            "id": str(item_id),
            "code": "revision_conflict",
            "error": "事项已被其他人更新，请刷新后重试",
        }
    except WorkItemStatusNotFound:
        return None, {"id": str(item_id), "code": "not_found", "error": "事项不存在"}


async def _bulk_update_items(
    db: AsyncSession,
    current_user: User,
    data: BulkOperationRequest,
    errors: list[dict],
) -> list[uuid.UUID]:
    """Apply mixed-field updates; status writes go through the status use case."""
    if not data.update:
        return []
    update_ids = [item.id for item in data.update]
    existing = {
        wi.id: wi
        for wi in (
            await db.execute(select(WorkItem).where(WorkItem.id.in_(update_ids)))
        ).scalars().all()
    }
    updated_ids: list[uuid.UUID] = []
    for item in data.update:
        work_item = existing.get(item.id)
        if not work_item:
            errors.append({"id": str(item.id), "error": "事项不存在"})
            continue
        await _ensure_work_item_permission(db, current_user, work_item, PermissionAction.edit)
        update_data = item.model_dump(exclude_unset=True, exclude={"id"})
        status_was_requested = "status" in update_data
        requested_status = update_data.pop("status", None)
        expected_revision = update_data.pop("expected_revision", None)
        if status_was_requested:
            # Keep the legacy mixed-field endpoint compatible while making
            # the dedicated status use case the only status write boundary.
            outcome = await _apply_status_change_for_bulk(
                db, current_user, item.id, work_item, requested_status, expected_revision
            )
            if outcome[0] is None:
                errors.append(outcome[1])
                continue
            work_item = outcome[0]
        for field, value in update_data.items():
            setattr(work_item, field, getattr(value, "value", value) if hasattr(value, "value") else value)
        updated_ids.append(work_item.id)
    await db.flush()
    return updated_ids


async def _bulk_delete_items(
    db: AsyncSession,
    current_user: User,
    data: BulkOperationRequest,
    errors: list[dict],
) -> list[uuid.UUID]:
    """Delete the requested items after per-item permission checks."""
    if not data.delete:
        return []
    delete_ids = [item.id for item in data.delete]
    to_delete = {
        wi.id: wi
        for wi in (
            await db.execute(select(WorkItem).where(WorkItem.id.in_(delete_ids)))
        ).scalars().all()
    }
    deleted_ids: list[uuid.UUID] = []
    for item in data.delete:
        work_item = to_delete.get(item.id)
        if not work_item:
            errors.append({"id": str(item.id), "error": "事项不存在"})
            continue
        await _ensure_work_item_permission(db, current_user, work_item, PermissionAction.delete)
        await db.delete(work_item)
        deleted_ids.append(item.id)
    await db.flush()
    return deleted_ids


@router.post("/bulk", response_model=BulkOperationResponse)
async def bulk_operations(
    data: BulkOperationRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = BulkOperationResponse()
    errors: list[dict] = []

    created_items = await _bulk_create_items(db, current_user, data)
    result.created.extend(WorkItemResponse.model_validate(wi) for wi in created_items)

    updated_ids = await _bulk_update_items(db, current_user, data, errors)
    updated_items = await load_work_items_in_order(db, updated_ids)
    result.updated.extend(WorkItemResponse.model_validate(item) for item in updated_items)

    deleted_ids = await _bulk_delete_items(db, current_user, data, errors)
    result.deleted.extend(deleted_ids)

    result.errors = errors
    return result


@router.put("/bulk/status", response_model=list[WorkItemResponse])
async def bulk_status_update(
    data: BulkStatusUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return await change_work_items_status(
            db,
            current_user,
            data.ids,
            data.status.value,
            expected_revisions=data.expected_revisions,
        )
    except BatchStatusTransitionRejected as exc:
        error_details = [
            {
                "id": str(failure.work_item_id),
                "code": failure.code,
                "reason": failure.reason,
            }
            for failure in exc.failures
        ]
        response_status = (
            status.HTTP_409_CONFLICT
            if exc.has_revision_conflict
            else status.HTTP_422_UNPROCESSABLE_CONTENT
        )
        raise HTTPException(
            status_code=response_status,
            detail={"errors": error_details},
        ) from exc


# --- Sub-task / tree endpoints ---


@router.get("/{work_item_id}/children", response_model=list[WorkItemResponse])
async def get_child_work_items(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    parent = await db.get(WorkItem, work_item_id)
    if not parent:
        raise HTTPException(status_code=404, detail="事项不存在")
    await _ensure_work_item_permission(db, current_user, parent, PermissionAction.view)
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
    """Get the full subtree rooted at the given Work Item."""
    result = await db.execute(tree_work_items_query(work_item_id))
    all_items = list(result.scalars().all())
    if not all_items:
        raise HTTPException(status_code=404, detail="事项不存在")
    root = all_items[0]
    await _ensure_work_item_permission(db, current_user, root, PermissionAction.view)
    return all_items


async def _ensure_work_item_permission(
    db: AsyncSession, user: User, work_item: WorkItem, action: PermissionAction
) -> None:
    """Back-compat wrapper; new callers should use access.use cases directly."""
    await ensure_work_item_access(db, WorkItemPrincipal.from_request(user), work_item, action)
