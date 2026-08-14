"""Lean Kanban router: boards, columns, swimlanes, WIP metrics, card moves."""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.lean_kanban import (
    BoardType,
    KanbanBoard,
    KanbanCardMove,
    KanbanColumn,
    KanbanSwimlane,
)
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.models.work_item import WorkItem, WorkItemStatus
from pydantic import BaseModel

router = APIRouter(prefix="/kanban", tags=["精益看板"])


# ---- Schemas ----

class ColumnCreate(BaseModel):
    name: str
    status_key: str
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
    wip_limit: int | None = None
    color: str | None = None
    sort_order: int | None = None
    is_done_column: bool | None = None
    is_blocked_column: bool | None = None


class MoveCardRequest(BaseModel):
    work_item_id: uuid.UUID
    to_column: str


# ---- Board CRUD ----

DEFAULT_COLUMNS = [
    {"name": "待办", "status_key": "needs_triage", "wip_limit": None, "sort_order": 0},
    {"name": "进行中", "status_key": "in_progress", "wip_limit": 5, "sort_order": 1},
    {"name": "待验证", "status_key": "needs_validation", "wip_limit": 3, "sort_order": 2},
    {"name": "已完成", "status_key": "done", "wip_limit": None, "sort_order": 3, "is_done_column": True},
]


@router.get("/boards", response_model=list[dict])
async def list_boards(
    project_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    if project_id:
        await ensure_project_permission(
            db, _user, project_id, PermissionResource.projects, PermissionAction.view
        )
    query = select(KanbanBoard)
    if project_id:
        query = query.where(KanbanBoard.project_id == project_id)
    result = await db.execute(query.order_by(KanbanBoard.created_at.desc()))
    boards = result.scalars().all()
    return [
        {
            "id": str(b.id), "name": b.name, "description": b.description,
            "board_type": b.board_type, "is_active": b.is_active,
            "project_id": str(b.project_id) if b.project_id else None,
            "column_count": len(b.columns), "swimlane_count": len(b.swimlanes),
            "show_cycle_time": b.show_cycle_time, "show_lead_time": b.show_lead_time,
            "show_throughput": b.show_throughput, "show_cfd": b.show_cfd,
        }
        for b in boards
    ]


@router.post("/boards", status_code=status.HTTP_201_CREATED)
async def create_board(
    data: BoardCreate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    if data.project_id:
        await ensure_project_permission(
            db, _user, data.project_id, PermissionResource.projects, PermissionAction.edit
        )
    board = KanbanBoard(
        project_id=data.project_id,
        name=data.name,
        description=data.description,
        board_type=data.board_type,
        show_cycle_time=data.show_cycle_time,
        show_lead_time=data.show_lead_time,
        show_throughput=data.show_throughput,
        show_cfd=data.show_cfd,
    )
    db.add(board)
    await db.flush()

    # Create columns
    cols_data = data.columns if data.columns else [ColumnCreate(**c) for c in DEFAULT_COLUMNS]
    for i, col_data in enumerate(cols_data):
        col = KanbanColumn(
            board_id=board.id,
            sort_order=col_data.sort_order or i,
            **col_data.model_dump(exclude={"sort_order"}),
        )
        db.add(col)

    # Create swimlanes
    if data.swimlanes:
        for i, sl_data in enumerate(data.swimlanes):
            sl = KanbanSwimlane(
                board_id=board.id,
                sort_order=sl_data.sort_order or i,
                **sl_data.model_dump(exclude={"sort_order"}),
            )
            db.add(sl)

    await db.flush()
    await db.refresh(board)
    return {"id": str(board.id), "name": board.name}


def _serialize_board_column(col: KanbanColumn, current_wip: dict[str, int]) -> dict:
    wip = current_wip.get(col.status_key, 0)
    return {
        "id": str(col.id), "name": col.name, "status_key": col.status_key,
        "wip_limit": col.wip_limit, "color": col.color,
        "sort_order": col.sort_order, "is_done_column": col.is_done_column,
        "is_blocked_column": col.is_blocked_column,
        "current_wip": wip,
        "wip_exceeded": col.wip_limit is not None and wip > col.wip_limit,
    }


def _serialize_swimlane(swimlane: KanbanSwimlane) -> dict:
    return {
        "id": str(swimlane.id), "name": swimlane.name, "color": swimlane.color,
        "sort_order": swimlane.sort_order, "filter_priority": swimlane.filter_priority,
        "filter_type": swimlane.filter_type,
        "filter_assignee_id": str(swimlane.filter_assignee_id) if swimlane.filter_assignee_id else None,
    }


def _serialize_board_item(item: WorkItem) -> dict:
    return {
        "id": str(item.id), "title": item.title, "status": item.status,
        "priority": item.priority, "type": item.type,
        "owner_id": str(item.owner_id) if item.owner_id else None,
        "created_at": item.created_at.isoformat() if item.created_at else None,
        "updated_at": item.updated_at.isoformat() if item.updated_at else None,
    }


def _column_wip(board: KanbanBoard, items: list[WorkItem]) -> dict[str, int]:
    """WIP count per column status key."""
    return {
        col.status_key: sum(1 for it in items if it.status == col.status_key)
        for col in board.columns
    }


@router.get("/boards/{board_id}")
async def get_board(
    board_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    board = await db.get(KanbanBoard, board_id)
    if not board:
        raise HTTPException(status_code=404, detail="看板不存在")
    if board.project_id:
        await ensure_project_permission(
            db, _user, board.project_id, PermissionResource.projects, PermissionAction.view
        )

    items = []
    if board.project_id:
        result = await db.execute(
            select(WorkItem).where(WorkItem.project_id == board.project_id)
        )
        items = list(result.scalars().all())

    column_wip = _column_wip(board, items)
    return {
        "id": str(board.id), "name": board.name, "description": board.description,
        "board_type": board.board_type, "is_active": board.is_active,
        "project_id": str(board.project_id) if board.project_id else None,
        "show_cycle_time": board.show_cycle_time,
        "show_lead_time": board.show_lead_time,
        "show_throughput": board.show_throughput,
        "show_cfd": board.show_cfd,
        "columns": [
            _serialize_board_column(c, column_wip)
            for c in sorted(board.columns, key=lambda x: x.sort_order)
        ],
        "swimlanes": [
            _serialize_swimlane(s)
            for s in sorted(board.swimlanes, key=lambda x: x.sort_order)
        ],
        "items": [_serialize_board_item(it) for it in items],
    }


@router.put("/boards/{board_id}")
async def update_board(
    board_id: uuid.UUID,
    data: BoardUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    board = await db.get(KanbanBoard, board_id)
    if not board:
        raise HTTPException(status_code=404, detail="看板不存在")
    await ensure_project_permission(
        db, _user, board.project_id, PermissionResource.projects, PermissionAction.edit
    )
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(board, field, value)
    await db.flush()
    return {"id": str(board.id), "name": board.name}


@router.delete("/boards/{board_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_board(
    board_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    board = await db.get(KanbanBoard, board_id)
    if not board:
        raise HTTPException(status_code=404, detail="看板不存在")
    await ensure_project_permission(
        db, _user, board.project_id, PermissionResource.projects, PermissionAction.delete
    )
    await db.delete(board)
    await db.flush()


# ---- Column management ----

@router.post("/boards/{board_id}/columns", status_code=status.HTTP_201_CREATED)
async def add_column(
    board_id: uuid.UUID,
    data: ColumnCreate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    board = await db.get(KanbanBoard, board_id)
    if not board:
        raise HTTPException(status_code=404, detail="看板不存在")
    await ensure_project_permission(
        db, _user, board.project_id, PermissionResource.projects, PermissionAction.edit
    )
    col = KanbanColumn(board_id=board_id, **data.model_dump())
    db.add(col)
    await db.flush()
    await db.refresh(col)
    return {"id": str(col.id), "name": col.name}


@router.put("/boards/{board_id}/columns/{column_id}")
async def update_column(
    board_id: uuid.UUID,
    column_id: uuid.UUID,
    data: ColumnUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    board = await db.get(KanbanBoard, board_id)
    if not board:
        raise HTTPException(status_code=404, detail="看板不存在")
    await ensure_project_permission(
        db, _user, board.project_id, PermissionResource.projects, PermissionAction.edit
    )
    result = await db.execute(
        select(KanbanColumn).where(
            KanbanColumn.id == column_id, KanbanColumn.board_id == board_id
        )
    )
    col = result.scalar_one_or_none()
    if not col:
        raise HTTPException(status_code=404, detail="列不存在")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(col, field, value)
    await db.flush()
    return {"id": str(col.id)}


@router.delete("/boards/{board_id}/columns/{column_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_column(
    board_id: uuid.UUID,
    column_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    board = await db.get(KanbanBoard, board_id)
    if not board:
        raise HTTPException(status_code=404, detail="看板不存在")
    await ensure_project_permission(
        db, _user, board.project_id, PermissionResource.projects, PermissionAction.edit
    )
    result = await db.execute(
        select(KanbanColumn).where(
            KanbanColumn.id == column_id, KanbanColumn.board_id == board_id
        )
    )
    col = result.scalar_one_or_none()
    if not col:
        raise HTTPException(status_code=404, detail="列不存在")
    await db.delete(col)
    await db.flush()


# ---- Card movement ----

@router.post("/boards/{board_id}/move")
async def move_card(
    board_id: uuid.UUID,
    data: MoveCardRequest,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Move a work item card to a new column and log the move."""
    board = await db.get(KanbanBoard, board_id)
    if not board:
        raise HTTPException(status_code=404, detail="看板不存在")
    await ensure_project_permission(
        db, _user, board.project_id, PermissionResource.projects, PermissionAction.edit
    )

    # Find the work item
    wi = await db.get(WorkItem, data.work_item_id)
    if not wi:
        raise HTTPException(status_code=404, detail="工作项不存在")

    old_status = wi.status
    wi.status = data.to_column

    # Log the move
    move = KanbanCardMove(
        board_id=board_id,
        work_item_id=data.work_item_id,
        from_column=old_status,
        to_column=data.to_column,
        moved_by_id=_user.id,
    )
    db.add(move)
    await db.flush()
    return {"work_item_id": str(wi.id), "from": old_status, "to": data.to_column}


# ---- Lean metrics ----


def _first_move_ts_by_item(
    moves: Sequence[KanbanCardMove], target_columns: set[str] | None = None
) -> dict[uuid.UUID, datetime]:
    """First recorded move timestamp per work item.

    When ``target_columns`` is given, only moves into those columns count.
    """
    first: dict[uuid.UUID, datetime] = {}
    for move in moves:
        if move.work_item_id in first:
            continue
        if target_columns is not None and move.to_column not in target_columns:
            continue
        first[move.work_item_id] = move.created_at
    return first


def _durations_days(
    end_by_item: dict[uuid.UUID, datetime], start_by_item: dict[uuid.UUID, datetime]
) -> list[float]:
    """Rounded day durations for items present in both maps."""
    durations: list[float] = []
    for work_item_id, end in end_by_item.items():
        start = start_by_item.get(work_item_id)
        if not (start and end):
            continue
        try:
            durations.append(round((end - start).total_seconds() / 86400, 1))
        except Exception:
            pass
    return durations


def _avg(values: list[float]) -> float:
    return round(sum(values) / len(values), 1) if values else 0


def _build_cfd_data(moves: Sequence[KanbanCardMove]) -> dict[str, dict[str, int]]:
    """Cumulative move counts per day and destination column."""
    cfd_data: dict[str, dict[str, int]] = {}
    for move in moves:
        date_key = move.created_at.strftime("%Y-%m-%d") if move.created_at else None
        if not date_key:
            continue
        day = cfd_data.setdefault(date_key, {})
        day[move.to_column] = day.get(move.to_column, 0) + 1
    return cfd_data


@router.get("/boards/{board_id}/metrics")
async def get_board_metrics(
    board_id: uuid.UUID,
    days: int = Query(30, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Calculate lean metrics: cycle time, lead time, throughput, CFD data."""
    board = await db.get(KanbanBoard, board_id)
    if not board:
        raise HTTPException(status_code=404, detail="看板不存在")
    await ensure_project_permission(
        db, _user, board.project_id, PermissionResource.projects, PermissionAction.view
    )

    moves_result = await db.execute(
        select(KanbanCardMove).where(KanbanCardMove.board_id == board_id)
        .order_by(KanbanCardMove.created_at)
    )
    moves = moves_result.scalars().all()

    done_cols = {c.status_key for c in board.columns if c.is_done_column}
    done_moves = [m for m in moves if m.to_column in done_cols]

    first_done = _first_move_ts_by_item(moves, done_cols)
    first_progress = _first_move_ts_by_item(moves, {"in_progress"})
    first_move = _first_move_ts_by_item(moves)

    cycle_times = _durations_days(first_done, first_progress)
    lead_times = _durations_days(first_done, first_move)

    return {
        "board_id": str(board_id),
        "avg_cycle_time_days": _avg(cycle_times),
        "avg_lead_time_days": _avg(lead_times),
        "throughput_items": len(done_moves),
        "cycle_time_distribution": sorted(cycle_times) if cycle_times else [],
        "lead_time_distribution": sorted(lead_times) if lead_times else [],
        "cfd_data": _build_cfd_data(moves),
        "total_moves": len(moves),
    }
