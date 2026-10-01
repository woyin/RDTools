"""Lean Kanban router: HTTP mapping only (use cases live in service)."""

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.lean_kanban import service as svc
from app.models.permission import PermissionAction
from app.models.user import User
from pydantic import BaseModel

router = APIRouter(prefix="/kanban", tags=["精益看板"])


# ---- Schemas ----

class ColumnCreate(BaseModel):
    name: str
    status_key: str
    statuses: list[str] | None = None
    wip_limit: int | None = None
    color: str | None = None
    sort_order: int = 0
    is_done_column: bool = False
    is_blocked_column: bool = False


class SwimlaneCreate(BaseModel):
    name: str
    color: str | None = None
    sort_order: int = 0
    filter_priority: str | None = None
    filter_type: str | None = None
    filter_assignee_id: uuid.UUID | None = None


class BoardCreate(BaseModel):
    project_id: uuid.UUID | None = None
    name: str
    description: str | None = None
    board_type: str = "project"
    show_cycle_time: bool = True
    show_lead_time: bool = True
    show_throughput: bool = True
    show_cfd: bool = True
    columns: list[ColumnCreate] | None = None
    swimlanes: list[SwimlaneCreate] | None = None


class BoardUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    is_active: bool | None = None
    show_cycle_time: bool | None = None
    show_lead_time: bool | None = None
    show_throughput: bool | None = None
    show_cfd: bool | None = None


class ColumnUpdate(BaseModel):
    name: str | None = None
    statuses: list[str] | None = None
    wip_limit: int | None = None
    color: str | None = None
    sort_order: int | None = None
    is_done_column: bool | None = None
    is_blocked_column: bool | None = None


class MoveCardRequest(BaseModel):
    work_item_id: uuid.UUID
    to_column: str


# ---- Board CRUD ----

@router.get("/boards", response_model=list[dict])
async def list_boards(
    project_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await svc.authorize_project(db, current_user, project_id, PermissionAction.view)
    return await svc.list_boards(db, project_id)


@router.post("/boards", status_code=status.HTTP_201_CREATED)
async def create_board(
    data: BoardCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await svc.authorize_project(db, current_user, data.project_id, PermissionAction.edit)
    columns = [c.model_dump() for c in data.columns] if data.columns else None
    swimlanes = [s.model_dump() for s in data.swimlanes] if data.swimlanes else None
    return await svc.create_board(db, data.model_dump(), columns, swimlanes)


@router.get("/boards/{board_id}")
async def get_board(
    board_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    board = await svc.load_board(db, board_id)
    await svc.authorize_project(db, current_user, board.project_id, PermissionAction.view)
    return await svc.get_board(db, board_id)


@router.put("/boards/{board_id}")
async def update_board(
    board_id: uuid.UUID,
    data: BoardUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    board = await svc.load_board(db, board_id)
    await svc.authorize_project(db, current_user, board.project_id, PermissionAction.edit)
    return await svc.update_board(db, board_id, data.model_dump(exclude_unset=True))


@router.delete("/boards/{board_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_board(
    board_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    board = await svc.load_board(db, board_id)
    await svc.authorize_project(db, current_user, board.project_id, PermissionAction.delete)
    await svc.delete_board(db, board_id)


# ---- Column management ----

@router.post("/boards/{board_id}/columns", status_code=status.HTTP_201_CREATED)
async def add_column(
    board_id: uuid.UUID,
    data: ColumnCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    board = await svc.load_board(db, board_id)
    await svc.authorize_project(db, current_user, board.project_id, PermissionAction.edit)
    return await svc.add_column(db, board_id, data.model_dump())


@router.put("/boards/{board_id}/columns/{column_id}")
async def update_column(
    board_id: uuid.UUID,
    column_id: uuid.UUID,
    data: ColumnUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    board = await svc.load_board(db, board_id)
    await svc.authorize_project(db, current_user, board.project_id, PermissionAction.edit)
    return await svc.update_column(db, board_id, column_id, data.model_dump(exclude_unset=True))


@router.delete("/boards/{board_id}/columns/{column_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_column(
    board_id: uuid.UUID,
    column_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    board = await svc.load_board(db, board_id)
    await svc.authorize_project(db, current_user, board.project_id, PermissionAction.edit)
    await svc.delete_column(db, board_id, column_id)


# ---- Card movement ----

@router.post("/boards/{board_id}/move")
async def move_card(
    board_id: uuid.UUID,
    data: MoveCardRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Move a work item card to a new column and log the move."""
    board = await svc.load_board(db, board_id)
    await svc.authorize_project(db, current_user, board.project_id, PermissionAction.edit)
    return await svc.move_card(db, current_user, board_id, data.work_item_id, data.to_column)


# ---- Lean metrics ----

@router.get("/boards/{board_id}/metrics")
async def get_board_metrics(
    board_id: uuid.UUID,
    days: int = Query(30, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Calculate lean metrics: cycle time, lead time, throughput, CFD data."""
    board = await svc.load_board(db, board_id)
    await svc.authorize_project(db, current_user, board.project_id, PermissionAction.view)
    return await svc.board_metrics(db, board_id, days)
