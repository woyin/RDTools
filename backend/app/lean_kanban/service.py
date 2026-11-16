"""Lean Kanban use-case module: boards, columns, swimlanes, WIP, card moves.

Encapsulates authorization, workflow rules, persistence, and metric
computation so the router only maps HTTP. Per ADR 0004.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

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
from app.models.work_item import WorkItem
from app.work_items.categories import statuses_in_category
from app.work_items.status import (
    WorkItemStatusConflict,
    WorkItemStatusNotFound,
    WorkItemStatusRejected,
    change_work_item_status,
)
from app.work_items.transitions import allowed_transitions


# JR-W01: default board columns; every built-in status is covered by exactly
# one column via ``statuses`` (status_key stays the canonical single status
# for readers that predate multi-status columns).
def _default_columns() -> list[dict]:
    return [
        {
            "name": "待处理",
            "status_key": "needs_triage",
            "statuses": sorted(statuses_in_category("todo")),
            "wip_limit": None,
            "sort_order": 0,
        },
        {
            "name": "进行中",
            "status_key": "in_progress",
            "statuses": ["in_progress"],
            "wip_limit": 5,
            "sort_order": 1,
        },
        {
            "name": "待验证",
            "status_key": "needs_validation",
            "statuses": sorted(statuses_in_category("in_progress") & {"needs_validation"}),
            "wip_limit": 3,
            "sort_order": 2,
        },
        {
            "name": "完成",
            "status_key": "done",
            "statuses": sorted(statuses_in_category("done")),
            "wip_limit": None,
            "sort_order": 3,
            "is_done_column": True,
        },
    ]


DEFAULT_COLUMNS = _default_columns()


# ---------------------------------------------------------------------------
# Authorization + loading
# ---------------------------------------------------------------------------

async def authorize_project(
    db: AsyncSession,
    user: User,
    project_id: uuid.UUID | None,
    action: PermissionAction,
) -> None:
    if project_id is not None:
        await ensure_project_permission(
            db, user, project_id, PermissionResource.projects, action
        )


async def load_board(db: AsyncSession, board_id: uuid.UUID) -> KanbanBoard:
    result = await db.execute(
        select(KanbanBoard)
        .options(
            selectinload(KanbanBoard.columns),
            selectinload(KanbanBoard.swimlanes),
        )
        .where(KanbanBoard.id == board_id)
    )
    board = result.scalar_one_or_none()
    if not board:
        raise HTTPException(status_code=404, detail="看板不存在")
    return board


async def _load_column(
    db: AsyncSession, board_id: uuid.UUID, column_id: uuid.UUID
) -> KanbanColumn:
    result = await db.execute(
        select(KanbanColumn).where(
            KanbanColumn.id == column_id, KanbanColumn.board_id == board_id
        )
    )
    col = result.scalar_one_or_none()
    if not col:
        raise HTTPException(status_code=404, detail="列不存在")
    return col


# ---------------------------------------------------------------------------
# Serialization
# ---------------------------------------------------------------------------

def column_status_keys(col: KanbanColumn) -> tuple[str, ...]:
    """All statuses a column counts (JR-W01: statuses list or status_key)."""

    if col.statuses:
        return tuple(col.statuses)
    return (col.status_key,)


def serialize_board_column(col: KanbanColumn, current_wip: dict[str, int]) -> dict:
    wip = current_wip.get(col.status_key, 0)
    return {
        "id": str(col.id), "name": col.name, "status_key": col.status_key,
        "statuses": list(column_status_keys(col)),
        "wip_limit": col.wip_limit, "color": col.color,
        "sort_order": col.sort_order, "is_done_column": col.is_done_column,
        "is_blocked_column": col.is_blocked_column,
        "current_wip": wip,
        "wip_exceeded": col.wip_limit is not None and wip > col.wip_limit,
    }


def serialize_swimlane(swimlane: KanbanSwimlane) -> dict:
    return {
        "id": str(swimlane.id), "name": swimlane.name, "color": swimlane.color,
        "sort_order": swimlane.sort_order, "filter_priority": swimlane.filter_priority,
        "filter_type": swimlane.filter_type,
        "filter_assignee_id": str(swimlane.filter_assignee_id) if swimlane.filter_assignee_id else None,
    }


def serialize_board_item(item: WorkItem) -> dict:
    return {
        "id": str(item.id), "title": item.title, "status": item.status,
        "priority": item.priority, "type": item.type,
        "owner_id": str(item.owner_id) if item.owner_id else None,
        "created_at": item.created_at.isoformat() if item.created_at else None,
        "updated_at": item.updated_at.isoformat() if item.updated_at else None,
    }


def column_wip(board: KanbanBoard, items: list[WorkItem]) -> dict[str, int]:
    """WIP count per column status key (multi-status aware, JR-W01)."""
    return {
        col.status_key: sum(
            1 for it in items if it.status in column_status_keys(col)
        )
        for col in board.columns
    }


def serialize_board_summary(board: KanbanBoard) -> dict:
    return {
        "id": str(board.id), "name": board.name, "description": board.description,
        "board_type": board.board_type, "is_active": board.is_active,
        "project_id": str(board.project_id) if board.project_id else None,
        "column_count": len(board.columns), "swimlane_count": len(board.swimlanes),
        "show_cycle_time": board.show_cycle_time, "show_lead_time": board.show_lead_time,
        "show_throughput": board.show_throughput, "show_cfd": board.show_cfd,
    }


def serialize_board_detail(board: KanbanBoard, items: list[WorkItem]) -> dict:
    column_wip_map = column_wip(board, items)
    return {
        **serialize_board_summary(board),
        "columns": [
            serialize_board_column(c, column_wip_map)
            for c in sorted(board.columns, key=lambda x: x.sort_order)
        ],
        "swimlanes": [
            serialize_swimlane(s)
            for s in sorted(board.swimlanes, key=lambda x: x.sort_order)
        ],
        "items": [serialize_board_item(it) for it in items],
    }


# ---------------------------------------------------------------------------
# Boards
# ---------------------------------------------------------------------------

async def list_boards(db: AsyncSession, project_id: uuid.UUID | None) -> list[dict]:
    query = select(KanbanBoard)
    if project_id:
        query = query.where(KanbanBoard.project_id == project_id)
    result = await db.execute(query.order_by(KanbanBoard.created_at.desc()))
    return [serialize_board_summary(b) for b in result.scalars().all()]


async def create_board(db: AsyncSession, data: dict, columns: list[dict] | None, swimlanes: list[dict] | None) -> dict:
    board = KanbanBoard(
        project_id=data.get("project_id"),
        name=data["name"],
        description=data.get("description"),
        board_type=data.get("board_type", "project"),
        show_cycle_time=data.get("show_cycle_time", True),
        show_lead_time=data.get("show_lead_time", True),
        show_throughput=data.get("show_throughput", True),
        show_cfd=data.get("show_cfd", True),
    )
    db.add(board)
    await db.flush()

    cols_data = columns or [dict(c) for c in DEFAULT_COLUMNS]
    for i, col_data in enumerate(cols_data):
        sort_order = col_data.pop("sort_order", None) or i
        db.add(KanbanColumn(
            board_id=board.id, sort_order=sort_order, **col_data,
        ))

    for i, sl_data in enumerate(swimlanes or []):
        sort_order = sl_data.pop("sort_order", None) or i
        db.add(KanbanSwimlane(
            board_id=board.id, sort_order=sort_order, **sl_data,
        ))

    await db.flush()
    await db.refresh(board)
    return {"id": str(board.id), "name": board.name}


async def get_board(db: AsyncSession, board_id: uuid.UUID) -> dict:
    board = await load_board(db, board_id)

    items: list[WorkItem] = []
    if board.project_id:
        result = await db.execute(
            select(WorkItem).where(WorkItem.project_id == board.project_id)
        )
        items = list(result.scalars().all())

    return serialize_board_detail(board, items)


async def update_board(db: AsyncSession, board_id: uuid.UUID, update_data: dict) -> dict:
    board = await load_board(db, board_id)
    for field, value in update_data.items():
        setattr(board, field, value)
    await db.flush()
    return {"id": str(board.id), "name": board.name}


async def delete_board(db: AsyncSession, board_id: uuid.UUID) -> None:
    board = await load_board(db, board_id)
    # Card-move history belongs to the board (like its columns and swimlanes),
    # so it is removed with it instead of blocking the delete on the foreign
    # key (T16).
    await db.execute(
        delete(KanbanCardMove).where(KanbanCardMove.board_id == board.id)
    )
    await db.delete(board)
    await db.flush()


async def ensure_default_board(db: AsyncSession, project_id: uuid.UUID) -> KanbanBoard | None:
    """Create the default board for a project if it has none (JR-W01).

    Idempotent: projects that already own a board are left untouched.
    Returns the created board, or None when one already exists.
    """

    result = await db.execute(
        select(KanbanBoard).where(KanbanBoard.project_id == project_id).limit(1)
    )
    if result.scalar_one_or_none() is not None:
        return None
    board = KanbanBoard(
        project_id=project_id,
        name="默认看板",
        description="项目创建时自动生成的默认看板",
        board_type=BoardType.project.value,
    )
    db.add(board)
    await db.flush()
    for col_data in _default_columns():
        db.add(KanbanColumn(board_id=board.id, **col_data))
    await db.flush()
    await db.refresh(board)
    return board


# ---------------------------------------------------------------------------
# Columns
# ---------------------------------------------------------------------------

async def add_column(db: AsyncSession, board_id: uuid.UUID, data: dict) -> dict:
    board = await load_board(db, board_id)
    await _ensure_column_statuses(db, board, data)
    col = KanbanColumn(board_id=board_id, **data)
    db.add(col)
    await db.flush()
    await db.refresh(col)
    return {"id": str(col.id), "name": col.name}


async def update_column(
    db: AsyncSession, board_id: uuid.UUID, column_id: uuid.UUID, update_data: dict
) -> dict:
    board = await load_board(db, board_id)
    col = await _load_column(db, board_id, column_id)
    await _ensure_column_statuses(db, board, update_data, fallback=col)
    for field, value in update_data.items():
        setattr(col, field, value)
    await db.flush()
    return {"id": str(col.id)}


async def _ensure_column_statuses(
    db: AsyncSession,
    board: KanbanBoard,
    values: dict,
    *,
    fallback: KanbanColumn | None = None,
) -> None:
    if board.project_id is None:
        return
    from app.workflows.statuses import ensure_status_is_active

    statuses = values.get("statuses")
    if statuses is None:
        statuses = [values.get("status_key", fallback.status_key if fallback else None)]
    for key in statuses:
        if key is not None:
            await ensure_status_is_active(db, board.project_id, key)


async def delete_column(
    db: AsyncSession, board_id: uuid.UUID, column_id: uuid.UUID
) -> None:
    await load_board(db, board_id)
    col = await _load_column(db, board_id, column_id)
    await db.delete(col)
    await db.flush()


# ---------------------------------------------------------------------------
# Card movement
# ---------------------------------------------------------------------------

async def move_card(
    db: AsyncSession, user: User, board_id: uuid.UUID, work_item_id: uuid.UUID, to_column: str
) -> dict:
    """Move a work item card to a new column and log the move."""
    board = await load_board(db, board_id)

    wi = await db.get(WorkItem, work_item_id)
    if not wi:
        raise HTTPException(status_code=404, detail="工作项不存在")
    if wi.project_id != board.project_id:
        raise HTTPException(status_code=404, detail="工作项不属于此看板项目")

    old_status = wi.status
    target_column = next(
        (
            column
            for column in board.columns
            if str(column.id) == to_column
            or column.status_key == to_column
            or to_column in column_status_keys(column)
        ),
        None,
    )
    candidates = (
        set(column_status_keys(target_column))
        if target_column is not None
        else {to_column}
    )
    targets = {
        item["to_status"]
        for item in await allowed_transitions(db, user, wi)
        if item["to_status"] in candidates
    }
    if len(targets) != 1:
        if not targets:
            raise HTTPException(status_code=422, detail="当前状态不能流转到目标看板列")
        raise HTTPException(status_code=422, detail="目标看板列包含多个可选状态，请直接传入状态 key")
    target_status = next(iter(targets))
    try:
        await change_work_item_status(
            db,
            user,
            work_item_id,
            target_status,
            work_item=wi,
            entrypoint="kanban",
        )
    except WorkItemStatusRejected as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except WorkItemStatusConflict as exc:
        raise HTTPException(status_code=409, detail="事项已被其他人更新，请刷新后重试") from exc
    except WorkItemStatusNotFound as exc:
        raise HTTPException(status_code=404, detail="工作项不存在") from exc

    db.add(KanbanCardMove(
        board_id=board_id,
        work_item_id=work_item_id,
        from_column=old_status,
        to_column=target_column.status_key if target_column is not None else target_status,
        moved_by_id=user.id,
        actor_type=user.actor_type,
    ))
    await db.flush()
    return {"work_item_id": str(wi.id), "from": old_status, "to": target_status}


# ---------------------------------------------------------------------------
# Lean metrics
# ---------------------------------------------------------------------------

def first_move_ts_by_item(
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


def durations_days(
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


def avg(values: list[float]) -> float:
    return round(sum(values) / len(values), 1) if values else 0


def build_cfd_data(moves: Sequence[KanbanCardMove]) -> dict[str, dict[str, int]]:
    """Cumulative move counts per day and destination column."""
    cfd_data: dict[str, dict[str, int]] = {}
    for move in moves:
        date_key = move.created_at.strftime("%Y-%m-%d") if move.created_at else None
        if not date_key:
            continue
        day = cfd_data.setdefault(date_key, {})
        day[move.to_column] = day.get(move.to_column, 0) + 1
    return cfd_data


async def board_metrics(db: AsyncSession, board_id: uuid.UUID, days: int) -> dict:
    """Calculate lean metrics: cycle time, lead time, throughput, CFD data."""
    board = await load_board(db, board_id)

    moves_result = await db.execute(
        select(KanbanCardMove).where(KanbanCardMove.board_id == board_id)
        .order_by(KanbanCardMove.created_at)
    )
    moves = moves_result.scalars().all()

    done_cols = {c.status_key for c in board.columns if c.is_done_column}
    done_moves = [m for m in moves if m.to_column in done_cols]

    first_done = first_move_ts_by_item(moves, done_cols)
    first_progress = first_move_ts_by_item(moves, {"in_progress"})
    first_move = first_move_ts_by_item(moves)

    cycle_times = durations_days(first_done, first_progress)
    lead_times = durations_days(first_done, first_move)

    return {
        "board_id": str(board_id),
        "avg_cycle_time_days": avg(cycle_times),
        "avg_lead_time_days": avg(lead_times),
        "throughput_items": len(done_moves),
        "cycle_time_distribution": sorted(cycle_times) if cycle_times else [],
        "lead_time_distribution": sorted(lead_times) if lead_times else [],
        "cfd_data": build_cfd_data(moves),
        "total_moves": len(moves),
    }
