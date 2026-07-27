"""Gantt Chart router: tasks CRUD, dependencies, timeline data."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.gantt_chart import GanttDependency, GanttTask
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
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
    task = GanttTask(**data.model_dump())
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
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(task, field, value)
    await db.flush()
    await db.refresh(task)
    return _serialize_task(task)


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
    await db.delete(task)
    await db.flush()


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
            )
        )
    )
    deps = result.scalars().all()
    return [
        {
            "id": str(d.id), "predecessor_id": str(d.predecessor_id),
            "successor_id": str(d.successor_id), "dep_type": d.dep_type,
            "lag_days": d.lag_days,
        }
        for d in deps
    ]


@router.post("/dependencies", status_code=status.HTTP_201_CREATED)
async def create_dependency(
    data: DependencyCreate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    if data.predecessor_id == data.successor_id:
        raise HTTPException(status_code=400, detail="不能创建自依赖")
    pred = await db.get(GanttTask, data.predecessor_id)
    if not pred:
        raise HTTPException(status_code=404, detail="前置任务不存在")
    await ensure_project_permission(
        db, _user, pred.project_id, PermissionResource.projects, PermissionAction.edit
    )
    dep = GanttDependency(**data.model_dump())
    db.add(dep)
    await db.flush()
    await db.refresh(dep)
    return {
        "id": str(dep.id), "predecessor_id": str(dep.predecessor_id),
        "successor_id": str(dep.successor_id), "dep_type": dep.dep_type,
        "lag_days": dep.lag_days,
    }


@router.delete("/dependencies/{dep_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_dependency(
    dep_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    dep = await db.get(GanttDependency, dep_id)
    if not dep:
        raise HTTPException(status_code=404, detail="依赖关系不存在")
    pred = await db.get(GanttTask, dep.predecessor_id)
    if pred:
        await ensure_project_permission(
            db, _user, pred.project_id, PermissionResource.projects, PermissionAction.edit
        )
    await db.delete(dep)
    await db.flush()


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
    """Batch-update sort_order for many tasks in a single query round-trip.

    Loads all referenced tasks with one ``SELECT ... WHERE id IN (...)`` instead
    of issuing one ``get`` per item (avoids an N+1 on bulk reorder).
    """
    item_ids = [item.id for item in data.items]
    if item_ids:
        result = await db.execute(select(GanttTask).where(GanttTask.id.in_(item_ids)))
        tasks_by_id = {t.id: t for t in result.scalars().all()}
        for item in data.items:
            task = tasks_by_id.get(item.id)
            if task:
                task.sort_order = item.sort_order
    await db.flush()
    return {"updated": len(data.items)}


# ---- Timeline view data ----

@router.get("/projects/{project_id}/timeline")
async def get_timeline(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    tasks_result = await db.execute(
        select(GanttTask).where(GanttTask.project_id == project_id)
        .order_by(GanttTask.sort_order, GanttTask.start_date)
    )
    tasks = tasks_result.scalars().all()

    task_ids = [t.id for t in tasks]
    deps = []
    if task_ids:
        deps_result = await db.execute(
            select(GanttDependency).where(GanttDependency.predecessor_id.in_(task_ids))
        )
        deps = deps_result.scalars().all()

    return {
        "tasks": [_serialize_task(t) for t in tasks],
        "dependencies": [
            {
                "id": str(d.id), "predecessor_id": str(d.predecessor_id),
                "successor_id": str(d.successor_id), "dep_type": d.dep_type,
                "lag_days": d.lag_days,
            }
            for d in deps
        ],
    }
