"""Sprints router: Sprint CRUD, sprint items, kanban board view."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.work_items.access import WorkItemPrincipal
from app.models.permission import PermissionAction, PermissionResource
from app.models.sprint import (
    SPRINT_BOARD_BUCKETS,
    Sprint,
    SprintItem,
    SprintStatus,
)
from app.models.team import ProjectMember
from app.models.user import User, UserKind
from app.models.work_item import WorkItem
from app.sprints.lifecycle import SprintLifecycleError, complete_sprint, start_sprint
from app.sprints.schemas import (
    SprintCompleteRequest,
    SprintCompleteResponse,
    SprintCreate,
    SprintItemCreate,
    SprintItemResponse,
    SprintItemUpdate,
    SprintResponse,
    SprintUpdate,
)
from app.sprints.capacity_schemas import (
    ExecutorCapacityBase,
    ExecutorCapacityResponse,
)
from app.sprints.capacity import (
    list_executor_capacities,
    upsert_executor_capacity,
)

router = APIRouter(prefix="/sprints", tags=["迭代管理"])


# --- Sprint CRUD ---


@router.get("/", response_model=list[SprintResponse])
async def list_sprints(
    project_id: uuid.UUID | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if project_id is None:
        raise HTTPException(status_code=400, detail="project_id 必填")
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.sprints, PermissionAction.view,
    )
    query = select(Sprint)
    if project_id:
        query = query.where(Sprint.project_id == project_id)
    query = query.offset(skip).limit(limit)
    result = await db.execute(query)
    return result.scalars().all()


@router.get("/{sprint_id}", response_model=SprintResponse)
async def get_sprint(
    sprint_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Sprint).where(Sprint.id == sprint_id))
    sprint = result.scalar_one_or_none()
    if not sprint:
        raise HTTPException(status_code=404, detail="迭代不存在")
    await ensure_project_permission(
        db, current_user, sprint.project_id,
        PermissionResource.sprints, PermissionAction.view,
    )
    return sprint


@router.post("/", response_model=SprintResponse, status_code=status.HTTP_201_CREATED)
async def create_sprint(
    data: SprintCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, data.project_id,
        PermissionResource.sprints, PermissionAction.create,
    )
    sprint = Sprint(**data.model_dump())
    db.add(sprint)
    await db.flush()
    await db.refresh(sprint)
    return sprint


@router.put("/{sprint_id}", response_model=SprintResponse)
async def update_sprint(
    sprint_id: uuid.UUID,
    data: SprintUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Sprint).where(Sprint.id == sprint_id))
    sprint = result.scalar_one_or_none()
    if not sprint:
        raise HTTPException(status_code=404, detail="迭代不存在")

    await ensure_project_permission(
        db, current_user, sprint.project_id,
        PermissionResource.sprints, PermissionAction.edit,
    )

    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(sprint, field, value)

    await db.flush()
    await db.refresh(sprint)
    return sprint


@router.delete("/{sprint_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_sprint(
    sprint_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Sprint).where(Sprint.id == sprint_id))
    sprint = result.scalar_one_or_none()
    if not sprint:
        raise HTTPException(status_code=404, detail="迭代不存在")

    await ensure_project_permission(
        db, current_user, sprint.project_id,
        PermissionResource.sprints, PermissionAction.delete,
    )

    await db.delete(sprint)
    await db.flush()


@router.post("/{sprint_id}/start", response_model=SprintResponse)
async def start_sprint_endpoint(
    sprint_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """JR-U04: activate a planning sprint (one active per project)."""
    sprint = await _load_sprint(db, sprint_id)
    await ensure_project_permission(
        db, current_user, sprint.project_id,
        PermissionResource.sprints, PermissionAction.edit,
    )
    try:
        sprint = await start_sprint(db, sprint)
    except SprintLifecycleError as exc:
        # Lifecycle validation happens before any mutation, so no rollback needed.
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    # JR-U08: sprint members hear that the sprint started.
    await _notify_sprint_members(db, sprint, actor=current_user, event_type="sprint.started")
    return sprint


@router.post("/{sprint_id}/complete", response_model=SprintCompleteResponse)
async def complete_sprint_endpoint(
    sprint_id: uuid.UUID,
    data: SprintCompleteRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """JR-U04: finish an active sprint, settle unfinished items, snapshot."""
    sprint = await _load_sprint(db, sprint_id)
    await ensure_project_permission(
        db, current_user, sprint.project_id,
        PermissionResource.sprints, PermissionAction.edit,
    )
    # JR-U08: capture the member roster before complete_sprint settles the
    # items (move_unfinished removes SprintItem rows).
    ended_recipients = await _sprint_member_ids(db, sprint.id)
    try:
        outcome = await complete_sprint(
            db, sprint,
            move_unfinished=data.move_unfinished,
            next_sprint_id=data.next_sprint_id,
        )
    except SprintLifecycleError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    # JR-U08: sprint members hear that the sprint completed (roster captured
    # above, before the items were settled).
    await _notify_sprint_members(
        db, sprint, actor=current_user, event_type="sprint.ended",
        recipient_ids=ended_recipients,
    )
    return SprintCompleteResponse(
        completed_items=outcome["completed_items"],
        unfinished_items=outcome["unfinished_items"],
        moved_items=outcome["moved_items"],
        snapshot_date=outcome["snapshot_date"],
    )


async def _sprint_member_ids(db, sprint_id: uuid.UUID) -> set[uuid.UUID]:
    """JR-U08: assignee/reviewer ids of a sprint's items."""
    result = await db.execute(
        select(SprintItem.assignee_id, SprintItem.reviewer_id).where(
            SprintItem.sprint_id == sprint_id
        )
    )
    return {uid for row in result.all() for uid in row if uid is not None}


async def _notify_sprint_members(
    db, sprint, *, actor, event_type: str, recipient_ids: set[uuid.UUID] | None = None
) -> None:
    """JR-U08: notify sprint item assignees/reviewers of a lifecycle change."""
    from app.notifications.work_item_events import notify_users

    if recipient_ids is None:
        member_ids = await _sprint_member_ids(db, sprint.id)
    else:
        member_ids = recipient_ids
    actor_name = actor.full_name or actor.username
    label = "开始" if event_type == "sprint.started" else "完成"
    await notify_users(
        db,
        project_id=sprint.project_id,
        event_type=event_type,
        actor=actor,
        recipient_ids=member_ids,
        title_for=lambda uid: f"迭代「{sprint.name}」已{label}",
        message_for=lambda uid: f"{actor_name} {label}了迭代「{sprint.name}」",
        related_entity_type="sprint",
        related_entity_id=sprint.id,
        email_prefix="迭代",
        email_link="/sprints",
    )


async def _validate_agent_assignee(
    db: AsyncSession, project_id: uuid.UUID, assignee_id: uuid.UUID | None
) -> None:
    """Agent assignees must be agent-kind users and project members.

    Human assignees keep the historical no-validation behaviour.
    """
    if assignee_id is None:
        return
    user = await db.get(User, assignee_id)
    if user is None or user.user_kind != UserKind.agent.value:
        return
    member = await db.execute(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == assignee_id,
        )
    )
    if member.scalar_one_or_none() is None:
        raise HTTPException(status_code=400, detail="Agent 指派对象必须是项目成员")


# --- Sprint Items ---


def project_sprint_item_response(item: SprintItem) -> SprintItemResponse:
    """JR-M09: all business fields project from the linked work item."""
    work_item = item.work_item
    return SprintItemResponse(
        id=item.id,
        sprint_id=item.sprint_id,
        work_item_id=item.work_item_id,
        item_type=work_item.type,
        title=work_item.title,
        description=work_item.description,
        status=work_item.status,
        assignee_id=item.assignee_id,
        reviewer_id=item.reviewer_id,
        story_points=work_item.story_points,
        work_item_number=work_item.number,
        work_item_key=f"{work_item.key}" if work_item.key else None,
        work_item_status=work_item.status,
        work_item_owner_id=work_item.owner_id,
        work_item_rank=work_item.rank,
        work_item_revision=work_item.revision,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


@router.post(
    "/{sprint_id}/items",
    response_model=SprintItemResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_sprint_item(
    sprint_id: uuid.UUID,
    data: SprintItemCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    sprint = await _load_sprint(db, sprint_id)
    await ensure_project_permission(
        db, current_user, sprint.project_id,
        PermissionResource.sprints, PermissionAction.edit,
    )
    await _validate_agent_assignee(db, sprint.project_id, data.assignee_id)
    from app.sprints.assignments import ensure_reviewer_eligible

    await ensure_reviewer_eligible(
        db, project_id=sprint.project_id, reviewer_id=data.reviewer_id
    )
    work_item = await db.get(WorkItem, data.work_item_id)
    if work_item is None:
        raise HTTPException(status_code=404, detail="工作事项不存在")
    if work_item.project_id != sprint.project_id:
        raise HTTPException(status_code=422, detail="工作事项不属于该迭代所在项目")

    same_sprint = await db.execute(
        select(SprintItem.id).where(
            SprintItem.sprint_id == sprint_id,
            SprintItem.work_item_id == data.work_item_id,
        )
    )
    if same_sprint.first() is not None:
        raise HTTPException(status_code=422, detail="该事项已在迭代中")

    # JR-M09: a work item sits in at most one planning/active sprint.
    if sprint.status in (SprintStatus.planning, SprintStatus.active):
        existing = await db.execute(
            select(SprintItem.id)
            .join(Sprint, Sprint.id == SprintItem.sprint_id)
            .where(
                SprintItem.work_item_id == data.work_item_id,
                Sprint.status.in_((SprintStatus.planning, SprintStatus.active)),
            )
        )
        if existing.first() is not None:
            raise HTTPException(
                status_code=409, detail="该事项已在进行中的迭代中"
            )

    item = SprintItem(sprint_id=sprint_id, **data.model_dump())
    db.add(item)
    await db.flush()
    await db.refresh(item)
    return project_sprint_item_response(item)


@router.get(
    "/{sprint_id}/schedule-suggestions/{suggestion_id}",
    response_model=dict,
)
async def get_schedule_suggestion_endpoint(
    sprint_id: uuid.UUID,
    suggestion_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取指定的 AI 排期建议详情（D13）。"""
    from app.ai.schedule_drafts import get_schedule_suggestion

    sprint = await _load_sprint(db, sprint_id)
    await ensure_project_permission(
        db, current_user, sprint.project_id,
        PermissionResource.sprints, PermissionAction.view,
    )
    row = await get_schedule_suggestion(
        db, WorkItemPrincipal.from_request(current_user), suggestion_id
    )
    if row.sprint_id is not None and row.sprint_id != sprint_id:
        raise HTTPException(status_code=404, detail="建议不属于该迭代")
    return {
        "id": str(row.id),
        "project_id": str(row.project_id),
        "sprint_id": str(row.sprint_id) if row.sprint_id else None,
        "suggestion": row.suggestion,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


@router.post(
    "/{sprint_id}/schedule-suggestions/{suggestion_id}/apply",
    response_model=dict,
)
async def apply_schedule_suggestion_endpoint(
    sprint_id: uuid.UUID,
    suggestion_id: uuid.UUID,
    request: dict,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """原子应用已审阅的排期建议（D12）：任一条目失败整份不生效。"""
    from app.sprints.assignments import apply_schedule_suggestion

    return await apply_schedule_suggestion(
        db,
        WorkItemPrincipal.from_request(current_user),
        suggestion_id,
        {**request, "sprint_id": str(sprint_id)},
    )


# --- Capacity endpoints (T04) ---


@router.get("/projects/{project_id}/capacities", response_model=list[ExecutorCapacityResponse])
async def list_capacities_endpoint(
    project_id: uuid.UUID,
    sprint_id: uuid.UUID | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.sprints, PermissionAction.view
    )
    return await list_executor_capacities(db, project_id, sprint_id=sprint_id)


@router.put("/projects/{project_id}/capacities", response_model=ExecutorCapacityResponse)
async def upsert_capacity_endpoint(
    project_id: uuid.UUID,
    data: ExecutorCapacityBase,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.sprints, PermissionAction.edit
    )
    return await upsert_executor_capacity(db, project_id, data)


@router.get("/{sprint_id}/items", response_model=list[SprintItemResponse])
async def list_sprint_items(
    sprint_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    sprint = await _load_sprint(db, sprint_id)
    await ensure_project_permission(
        db, current_user, sprint.project_id,
        PermissionResource.sprints, PermissionAction.view,
    )
    result = await db.execute(
        select(SprintItem).where(SprintItem.sprint_id == sprint_id)
    )
    items = result.scalars().all()
    return [project_sprint_item_response(item) for item in items]


@router.put("/{sprint_id}/items/{item_id}", response_model=SprintItemResponse)
async def update_sprint_item(
    sprint_id: uuid.UUID,
    item_id: uuid.UUID,
    data: SprintItemUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    sprint = await _load_sprint(db, sprint_id)
    await ensure_project_permission(
        db, current_user, sprint.project_id,
        PermissionResource.sprints, PermissionAction.edit,
    )
    result = await db.execute(
        select(SprintItem).where(
            SprintItem.id == item_id, SprintItem.sprint_id == sprint_id
        )
    )
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="迭代事项不存在")

    update_data = data.model_dump(exclude_unset=True)
    if "assignee_id" in update_data:
        await _validate_agent_assignee(db, sprint.project_id, update_data["assignee_id"])
    if "reviewer_id" in update_data:
        from app.sprints.assignments import ensure_reviewer_eligible
        from app.audit_logs.service import AuditService

        await ensure_reviewer_eligible(
            db, project_id=sprint.project_id, reviewer_id=update_data["reviewer_id"]
        )
        # Reviewer changes are audited (T02).
        previous = item.reviewer_id
        await AuditService.log_action(
            db,
            user_id=current_user.id,
            action="sprint_item.reviewer_change",
            entity_type="sprint_item",
            entity_id=str(item.id),
            changes={
                "from": str(previous) if previous else None,
                "to": str(update_data["reviewer_id"]) if update_data["reviewer_id"] else None,
            },
        )
    for field, value in update_data.items():
        setattr(item, field, value)

    await db.flush()
    await db.refresh(item)
    return project_sprint_item_response(item)


@router.delete("/{sprint_id}/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_sprint_item(
    sprint_id: uuid.UUID,
    item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    sprint = await _load_sprint(db, sprint_id)
    await ensure_project_permission(
        db, current_user, sprint.project_id,
        PermissionResource.sprints, PermissionAction.delete,
    )
    result = await db.execute(
        select(SprintItem).where(
            SprintItem.id == item_id, SprintItem.sprint_id == sprint_id
        )
    )
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="迭代事项不存在")

    await db.delete(item)
    await db.flush()


@router.get("/{sprint_id}/board")
async def get_board(
    sprint_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Kanban board view: items grouped by status."""
    sprint = await _load_sprint(db, sprint_id)
    await ensure_project_permission(
        db, current_user, sprint.project_id,
        PermissionResource.sprints, PermissionAction.view,
    )
    result = await db.execute(
        select(SprintItem).where(SprintItem.sprint_id == sprint_id)
    )
    items = result.scalars().all()

    # JR-M09: board state comes from the linked work item, bucketed into the
    # historical todo/in_progress/in_review/done columns.
    board: dict[str, list] = {
        bucket: [] for bucket in ("todo", "in_progress", "in_review", "done")
    }
    for item in items:
        bucket = SPRINT_BOARD_BUCKETS.get(item.work_item.status, "todo")
        board.setdefault(bucket, []).append(project_sprint_item_response(item))

    return {"sprint_id": sprint_id, "board": board}


async def _load_sprint(db: AsyncSession, sprint_id: uuid.UUID) -> Sprint:
    sprint = await db.get(Sprint, sprint_id)
    if not sprint:
        raise HTTPException(status_code=404, detail="迭代不存在")
    return sprint
