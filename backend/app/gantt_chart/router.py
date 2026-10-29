"""Gantt Chart router: tasks CRUD, dependencies, timeline data."""

import uuid
from collections.abc import Sequence

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.audit_logs.service import AuditService
from app.models.gantt_chart import GanttDependency, GanttTask
from app.models.gantt_mapping import GanttDependencyMapping, GanttTaskMapping
from app.models.permission import PermissionAction, PermissionResource
from app.models.work_item import WorkItem, WorkItemLink, WorkItemLinkType
from app.models.user import User
from app.work_items.access import (
    WorkItemPrincipal,
    ensure_work_item_access,
    get_visible_work_item,
    visible_work_items_query,
)
from app.work_items.dependencies import (
    WorkItemLinkConflict,
    WorkItemLinkScopeError,
    create_work_item_link,
)
from app.workflows.statuses import status_category_for
from pydantic import BaseModel, Field

router = APIRouter(prefix="/gantt", tags=["甘特图"])


# ---- Schemas ----

class TaskCreate(BaseModel):
    project_id: uuid.UUID
    parent_id: uuid.UUID | None = None
    title: str
    description: str | None = None
    task_type: str = "task"
    status: str = "not_started"
    assignee_id: uuid.UUID | None = None
    start_date: str | None = None
    end_date: str | None = None
    progress: float = Field(default=0.0, ge=0.0, le=1.0)
    sort_order: int = 0
    color: str | None = None
    linked_entity_type: str | None = None
    linked_entity_id: uuid.UUID | None = None


class TaskUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    task_type: str | None = None
    status: str | None = None
    assignee_id: uuid.UUID | None = None
    start_date: str | None = None
    end_date: str | None = None
    progress: float | None = Field(default=None, ge=0.0, le=1.0)
    sort_order: int | None = None
    color: str | None = None
    parent_id: uuid.UUID | None = None


class DependencyCreate(BaseModel):
    predecessor_id: uuid.UUID
    successor_id: uuid.UUID
    dep_type: str = "finish_to_start"
    lag_days: int = 0


def _serialize_task(t: GanttTask) -> dict:
    return {
        "id": str(t.id), "project_id": str(t.project_id),
        "parent_id": str(t.parent_id) if t.parent_id else None,
        "title": t.title, "description": t.description,
        "task_type": t.task_type, "status": t.status,
        "assignee_id": str(t.assignee_id) if t.assignee_id else None,
        "start_date": t.start_date, "end_date": t.end_date,
        "progress": t.progress, "sort_order": t.sort_order,
        "color": t.color, "linked_entity_type": t.linked_entity_type,
        "linked_entity_id": str(t.linked_entity_id) if t.linked_entity_id else None,
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "updated_at": t.updated_at.isoformat() if t.updated_at else None,
    }


# ---- Task endpoints ----

@router.get("/projects/{project_id}/tasks")
async def list_tasks(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, _user, project_id, PermissionResource.projects, PermissionAction.view
    )
    result = await db.execute(
        select(GanttTask)
        .where(GanttTask.project_id == project_id)
        .order_by(GanttTask.sort_order, GanttTask.created_at)
    )
    return [_serialize_task(t) for t in result.scalars().all()]


@router.post("/tasks", status_code=status.HTTP_201_CREATED)
async def create_task(
    data: TaskCreate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, _user, data.project_id, PermissionResource.projects, PermissionAction.edit
    )
    if data.linked_entity_type != "work_item" or data.linked_entity_id is None:
        raise HTTPException(
            status_code=409,
            detail="甘特时间线读取事项；请先在事项池创建事项，再关联到兼容甘特视图",
        )
    principal = WorkItemPrincipal.from_request(_user)
    item = await get_visible_work_item(
        db, principal, data.linked_entity_id, PermissionAction.edit
    )
    if item.project_id != data.project_id:
        raise HTTPException(status_code=422, detail="关联事项必须属于同一项目")
    category = await status_category_for(db, item.project_id, item.status)
    legacy_status = {
        "todo": "not_started",
        "in_progress": "in_progress",
        "done": "completed",
    }.get(category, "not_started")
    task = GanttTask(
        project_id=item.project_id,
        title=item.title,
        description=item.description,
        task_type="task",
        status=legacy_status,
        assignee_id=item.owner_id,
        start_date=item.start_date.isoformat() if item.start_date else None,
        end_date=item.due_date.isoformat() if item.due_date else None,
        progress=max(0.0, min(1.0, (item.completion_percentage or 0.0) / 100)),
        sort_order=data.sort_order,
        color=data.color,
        linked_entity_type="work_item",
        linked_entity_id=item.id,
    )
    db.add(task)
    await db.flush()
    await db.refresh(task)
    return _serialize_task(task)


@router.get("/tasks/{task_id}")
async def get_task(
    task_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    task = await db.get(GanttTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    await ensure_project_permission(
        db, _user, task.project_id, PermissionResource.projects, PermissionAction.view
    )
    return _serialize_task(task)


@router.put("/tasks/{task_id}")
async def update_task(
    task_id: uuid.UUID,
    data: TaskUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    task = await db.get(GanttTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    await ensure_project_permission(
        db, _user, task.project_id, PermissionResource.projects, PermissionAction.edit
    )
    raise HTTPException(
        status_code=409,
        detail="甘特行是只读兼容引用；请在事项详情或项目时间线编辑事项",
    )


@router.delete("/tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(
    task_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    task = await db.get(GanttTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    await ensure_project_permission(
        db, _user, task.project_id, PermissionResource.projects, PermissionAction.delete
    )
    raise HTTPException(
        status_code=409,
        detail="甘特行保留为兼容引用；请在事项池管理对应事项",
    )


async def _task_work_item_id(
    db: AsyncSession, task: GanttTask
) -> uuid.UUID | None:
    if task.linked_entity_type == "work_item" and task.linked_entity_id is not None:
        return task.linked_entity_id
    mapping = await db.scalar(
        select(GanttTaskMapping).where(
            GanttTaskMapping.legacy_task_id == task.id,
            GanttTaskMapping.mapping_status.in_(
                ("mapped", "mapped_with_notes")
            ),
            GanttTaskMapping.target_entity_type == "work_item",
        )
    )
    return mapping.target_entity_id if mapping is not None else None


# ---- Dependency endpoints ----

@router.get("/projects/{project_id}/dependencies")
async def list_dependencies(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, _user, project_id, PermissionResource.projects, PermissionAction.view
    )
    result = await db.execute(
        select(GanttDependency).where(
            GanttDependency.predecessor_id.in_(
                select(GanttTask.id).where(GanttTask.project_id == project_id)
            ),
            GanttDependency.successor_id.in_(
                select(GanttTask.id).where(GanttTask.project_id == project_id)
            ),
            GanttDependency.id.not_in(
                select(GanttDependencyMapping.legacy_dependency_id).where(
                    GanttDependencyMapping.project_id == project_id,
                    GanttDependencyMapping.mapping_status == "projected",
                )
            ),
        )
    )
    deps = result.scalars().all()
    tasks_result = await db.execute(
        select(GanttTask).where(GanttTask.project_id == project_id)
    )
    tasks = tasks_result.scalars().all()
    projected = await _project_work_item_dependencies(db, project_id, _user, tasks)
    return [
        {
            "id": str(d.id), "predecessor_id": str(d.predecessor_id),
            "successor_id": str(d.successor_id), "dep_type": d.dep_type,
            "lag_days": d.lag_days, "origin": "gantt",
        }
        for d in deps
    ] + projected


async def _dependency_tasks(
    db: AsyncSession, user: User, data: DependencyCreate
) -> tuple[GanttTask, GanttTask]:
    """Load and validate the predecessor/successor tasks of a new dependency."""
    if data.predecessor_id == data.successor_id:
        raise HTTPException(status_code=400, detail="不能创建自依赖")
    pred = await db.get(GanttTask, data.predecessor_id)
    if not pred:
        raise HTTPException(status_code=404, detail="前置任务不存在")
    successor = await db.get(GanttTask, data.successor_id)
    if not successor:
        raise HTTPException(status_code=404, detail="后置任务不存在")
    if successor.project_id != pred.project_id:
        raise HTTPException(status_code=422, detail="甘特依赖仅支持同一项目")
    await ensure_project_permission(
        db, user, pred.project_id, PermissionResource.projects, PermissionAction.edit
    )
    return pred, successor


async def _create_or_reuse_blocks_link(
    db: AsyncSession,
    user: User,
    pred_item_id: uuid.UUID,
    successor_item_id: uuid.UUID,
) -> tuple[WorkItemLink, bool]:
    """Create the canonical blocks link, or reuse the identical existing edge.

    A Gantt view created over an existing canonical edge reuses that relation
    and reports created=False. A different conflict (such as an inverse path
    cycle) remains a 409.
    """
    principal = WorkItemPrincipal.from_request(user)
    source_item = await get_visible_work_item(
        db, principal, pred_item_id, PermissionAction.edit
    )
    target_item = await get_visible_work_item(
        db, principal, successor_item_id, PermissionAction.edit
    )
    try:
        link = await create_work_item_link(
            db,
            source_item,
            target_item,
            WorkItemLinkType.blocks.value,
        )
    except WorkItemLinkScopeError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except WorkItemLinkConflict as exc:
        existing = await db.scalar(
            select(WorkItemLink).where(
                WorkItemLink.source_id == source_item.id,
                WorkItemLink.target_id == target_item.id,
                WorkItemLink.link_type == WorkItemLinkType.blocks.value,
            )
        )
        if existing is None:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return existing, False
    return link, True


@router.post("/dependencies", status_code=status.HTTP_201_CREATED)
async def create_dependency(

    data: DependencyCreate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    pred, successor = await _dependency_tasks(db, _user, data)

    pred_item_id = await _task_work_item_id(db, pred)
    successor_item_id = await _task_work_item_id(db, successor)
    if pred_item_id is None or successor_item_id is None:
        raise HTTPException(
            status_code=409,
            detail="历史甘特行仅兼容读取；新依赖必须连接已映射的项目事项",
        )
    if pred_item_id is not None and successor_item_id is not None:
        if data.dep_type != "finish_to_start" or data.lag_days != 0:
            raise HTTPException(
                status_code=422,
                detail="事项阻塞投影目前只支持 finish_to_start 且 lag_days 为 0",
            )
        link, created_link = await _create_or_reuse_blocks_link(
            db, _user, pred_item_id, successor_item_id
        )
        if created_link:
            await AuditService.log_action(
                db,
                user_id=_user.id,
                action="work_item.link_add",
                entity_type="work_item",
                entity_id=str(link.source_id),
                changes={
                    "link_type": link.link_type,
                    "target_id": str(link.target_id),
                    "entrypoint": "gantt",
                },
                actor_type=_user.actor_type,
            )
        return {
            "id": str(link.id),
            "predecessor_id": str(pred.id),
            "successor_id": str(successor.id),
            "dep_type": "finish_to_start",
            "lag_days": 0,
            "origin": "work_item_link",
        }

    raise HTTPException(status_code=409, detail="新依赖必须写入项目事项关系")


@router.delete("/dependencies/{dep_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_dependency(
    dep_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    dep = await db.get(GanttDependency, dep_id)
    mapping = await db.scalar(
        select(GanttDependencyMapping).where(
            GanttDependencyMapping.legacy_dependency_id == dep_id,
        )
    )
    if mapping is not None and mapping.mapping_status != "projected":
        raise HTTPException(
            status_code=409, detail="历史甘特依赖仅兼容读取，不能在旧视图中删除"
        )
    if dep is not None and mapping is None:
        raise HTTPException(
            status_code=409, detail="历史甘特依赖仅兼容读取，不能在旧视图中删除"
        )
    mapped_link_id = mapping.work_item_link_id if mapping else None
    if mapping is not None and mapped_link_id is None:
        raise HTTPException(status_code=409, detail="该历史依赖已解除核心事项关联")
    work_item_link = await db.get(
        WorkItemLink, mapped_link_id if mapped_link_id is not None else dep_id
    )
    if work_item_link is not None and work_item_link.link_type in {
        WorkItemLinkType.blocks.value,
        WorkItemLinkType.blocked_by.value,
    }:
        source = await db.get(WorkItem, work_item_link.source_id)
        target = await db.get(WorkItem, work_item_link.target_id)
        if source is None or target is None:
            raise HTTPException(status_code=404, detail="依赖关系不存在")
        principal = WorkItemPrincipal.from_request(_user)
        await ensure_work_item_access(db, principal, source, PermissionAction.edit)
        await ensure_work_item_access(db, principal, target, PermissionAction.edit)
        await db.delete(work_item_link)
        await AuditService.log_action(
            db,
            user_id=_user.id,
            action="work_item.link_remove",
            entity_type="work_item",
            entity_id=str(source.id),
            changes={
                "link_type": work_item_link.link_type,
                "other_id": str(target.id),
                "entrypoint": "gantt",
            },
            actor_type=_user.actor_type,
        )
        await db.flush()
        return
    if dep is None:
        raise HTTPException(status_code=404, detail="依赖关系不存在")
    raise HTTPException(status_code=409, detail="历史甘特依赖仅兼容读取")


# ---- Bulk reorder ----

class ReorderItem(BaseModel):
    id: uuid.UUID
    sort_order: int

class ReorderRequest(BaseModel):
    items: list[ReorderItem]

@router.put("/projects/reorder-tasks")
async def reorder_tasks(
    data: ReorderRequest,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    raise HTTPException(
        status_code=409,
        detail="事项排序由项目计划维护；旧甘特行只读",
    )


# ---- Timeline view data ----

@router.get("/projects/{project_id}/timeline")
async def get_timeline(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, _user, project_id, PermissionResource.projects, PermissionAction.view
    )
    tasks_result = await db.execute(
        select(GanttTask).where(GanttTask.project_id == project_id)
        .order_by(GanttTask.sort_order, GanttTask.start_date)
    )
    tasks = tasks_result.scalars().all()

    task_ids = [t.id for t in tasks]
    deps = []
    if task_ids:
        deps_result = await db.execute(
            select(GanttDependency).where(
                GanttDependency.predecessor_id.in_(task_ids),
                GanttDependency.successor_id.in_(task_ids),
                GanttDependency.id.not_in(
                    select(GanttDependencyMapping.legacy_dependency_id).where(
                        GanttDependencyMapping.project_id == project_id,
                        GanttDependencyMapping.mapping_status == "projected",
                    )
                ),
            )
        )
        deps = deps_result.scalars().all()

    projected = await _project_work_item_dependencies(db, project_id, _user, tasks)

    return {
        "tasks": [_serialize_task(t) for t in tasks],
        "dependencies": [
            {
                "id": str(d.id), "predecessor_id": str(d.predecessor_id),
                "successor_id": str(d.successor_id), "dep_type": d.dep_type,
                "lag_days": d.lag_days, "origin": "gantt",
            }
            for d in deps
        ] + projected,
    }


async def _project_work_item_dependencies(
    db: AsyncSession,
    project_id: uuid.UUID,
    user: User,
    gantt_tasks: Sequence[GanttTask],
) -> list[dict[str, str | int]]:
    """Project canonical WorkItemLink blocks edges onto linked Gantt tasks."""
    linked_tasks = {
        task.linked_entity_id: task.id
        for task in gantt_tasks
        if task.linked_entity_type == "work_item" and task.linked_entity_id is not None
    }
    # Migration mappings can represent legacy rows without direct entity
    # links, so resolve them before deciding the projection is empty.
    mapped_rows = (
        await db.scalars(
            select(GanttTaskMapping).where(
                GanttTaskMapping.project_id == project_id,
                GanttTaskMapping.target_entity_type == "work_item",
                GanttTaskMapping.mapping_status.in_(("mapped", "mapped_with_notes")),
            )
        )
    ).all()
    for row in mapped_rows:
        if row.target_entity_id is not None:
            linked_tasks.setdefault(row.target_entity_id, row.legacy_task_id)
    if len(linked_tasks) < 2:
        return []
    try:
        await ensure_project_permission(
            db, user, project_id, PermissionResource.work_items, PermissionAction.view
        )
    except HTTPException:
        return []
    visible_items = (
        await db.scalars(
            visible_work_items_query(
                WorkItemPrincipal.from_request(user),
                project_id=project_id,
                limit=None,
            )
        )
    ).all()
    visible_ids = {item.id for item in visible_items}
    mapped_ids = visible_ids.intersection(linked_tasks)
    if len(mapped_ids) < 2:
        return []
    result = await db.execute(
        select(WorkItemLink).where(
            WorkItemLink.link_type.in_(
                (WorkItemLinkType.blocks.value, WorkItemLinkType.blocked_by.value)
            ),
            WorkItemLink.source_id.in_(mapped_ids),
            WorkItemLink.target_id.in_(mapped_ids),
        )
    )
    projected = []
    item_by_id = {item.id: item for item in visible_items}
    for link in result.scalars().all():
        blocker_id, dependent_id = (
            (link.source_id, link.target_id)
            if link.link_type == WorkItemLinkType.blocks.value
            else (link.target_id, link.source_id)
        )
        blocker = item_by_id.get(blocker_id)
        if blocker is None:
            continue
        # The graph only carries finish-to-start semantics. Keep the status
        # visible with the projection for reporting; richer date constraints
        # belong to a later timeline model.
        category = await status_category_for(db, blocker.project_id, blocker.status)
        projected.append(
            {
                "id": str(link.id),
                "predecessor_id": str(linked_tasks[blocker_id]),
                "successor_id": str(linked_tasks[dependent_id]),
                "dep_type": "finish_to_start",
                "lag_days": 0,
                "origin": "work_item_link",
                "blocker_done": 1 if category == "done" else 0,
            }
        )
    return projected


@router.get("/projects/{project_id}/migration-report")
async def gantt_migration_report(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Explain which legacy Gantt rows mapped and which stay compatibility-only."""
    await ensure_project_permission(
        db, _user, project_id, PermissionResource.projects, PermissionAction.view
    )
    task_rows = (
        await db.execute(
            select(GanttTaskMapping, GanttTask.title, GanttTask.task_type)
            .join(GanttTask, GanttTask.id == GanttTaskMapping.legacy_task_id)
            .where(GanttTaskMapping.project_id == project_id)
            .order_by(GanttTask.created_at, GanttTask.id)
        )
    ).all()
    dependency_rows = (
        await db.execute(
            select(GanttDependencyMapping, GanttDependency.dep_type, GanttDependency.lag_days)
            .join(
                GanttDependency,
                GanttDependency.id == GanttDependencyMapping.legacy_dependency_id,
            )
            .where(GanttDependencyMapping.project_id == project_id)
            .order_by(GanttDependency.created_at, GanttDependency.id)
        )
    ).all()
    return {
        "project_id": str(project_id),
        "tasks": {
            "total": len(task_rows),
            "mapped": sum(mapping.mapping_status == "mapped" for mapping, _, _ in task_rows),
            "mapped_with_notes": sum(mapping.mapping_status == "mapped_with_notes" for mapping, _, _ in task_rows),
            "unmapped": sum(mapping.mapping_status == "unmapped" for mapping, _, _ in task_rows),
            "items": [
                {
                    "legacy_id": str(mapping.legacy_task_id),
                    "title": title,
                    "task_type": task_type,
                    "target_entity_type": mapping.target_entity_type,
                    "target_entity_id": str(mapping.target_entity_id) if mapping.target_entity_id else None,
                    "mapping_status": mapping.mapping_status,
                    "notes": mapping.notes,
                }
                for mapping, title, task_type in task_rows
            ],
        },
        "dependencies": {
            "total": len(dependency_rows),
            "projected": sum(mapping.mapping_status == "projected" for mapping, _, _ in dependency_rows),
            "compatibility_only": sum(mapping.mapping_status == "compatibility_only" for mapping, _, _ in dependency_rows),
            "items": [
                {
                    "legacy_id": str(mapping.legacy_dependency_id),
                    "dep_type": dep_type,
                    "lag_days": lag_days,
                    "work_item_link_id": str(mapping.work_item_link_id) if mapping.work_item_link_id else None,
                    "mapping_status": mapping.mapping_status,
                    "notes": mapping.notes,
                }
                for mapping, dep_type, lag_days in dependency_rows
            ],
        },
    }
