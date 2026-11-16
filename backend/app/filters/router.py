"""Advanced search and saved filters router."""

import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.filters.schemas import (
    FilterCondition,
    SavedFilterCreate,
    SavedFilterResponse,
    SavedFilterUpdate,
    SearchRequest,
    SearchResult,
)
from app.filters.rql_convert import collect_project_keys, conditions_to_rql
from app.filters.service import SearchService
from app.models.saved_filter import SavedFilter
from app.models.user import User
from app.search.rql.errors import RqlError
from app.search.rql.parser import parse as parse_rql

router = APIRouter(prefix="/filters", tags=["高级搜索"])


def _filter_to_response(saved: SavedFilter) -> dict:
    """Convert ORM object to response dict, deserializing JSON text columns."""
    conditions = saved.conditions
    if isinstance(conditions, str):
        try:
            conditions = json.loads(conditions)
        except (json.JSONDecodeError, TypeError):
            conditions = []
    sort_data = saved.sort
    if isinstance(sort_data, str):
        try:
            sort_data = json.loads(sort_data)
        except (json.JSONDecodeError, TypeError):
            sort_data = None
    return {
        "id": saved.id,
        "name": saved.name,
        "owner_id": saved.owner_id,
        "project_id": saved.project_id,
        "is_shared": saved.is_shared,
        "favorite": bool(saved.favorite),
        "rql": getattr(saved, "rql", None),
        "conditions": conditions if isinstance(conditions, list) else [],
        "sort": sort_data,
        "created_at": saved.created_at,
        "updated_at": saved.updated_at,
    }


async def _resolve_rql(
    db: AsyncSession,
    *,
    rql: str | None,
    conditions: list | None,
    sort: dict | None,
) -> tuple[str | None, list | None]:
    """Validate an explicit RQL or convert legacy conditions (JR-U06).

    Returns ``(rql, conditions)``; raises 400 when explicit RQL does not parse.
    """
    if rql:
        try:
            parse_rql(rql)
        except RqlError as exc:
            raise HTTPException(
                status_code=400,
                detail={"message": exc.message, "position": exc.position},
            ) from exc
        return rql, conditions
    if conditions:
        project_keys = await collect_project_keys(db, conditions)
        converted, _report = conditions_to_rql(conditions, sort, project_keys)
        return converted, conditions
    return None, conditions


@router.post("/search", response_model=SearchResult)
async def search_work_items(
    data: SearchRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if data.project_id:
        await ensure_project_permission(
            db, current_user, data.project_id,
            PermissionResource.projects, PermissionAction.view,
        )
    svc = SearchService(db)
    items = await svc.search(
        conditions=data.conditions,
        project_id=data.project_id,
        sort=data.sort,
        limit=data.limit,
    )
    rows = []
    for item in items:
        rows.append({
            "id": str(item.id),
            "title": item.title,
            "type": item.type,
            "status": item.status,
            "priority": item.priority,
            "project_id": str(item.project_id) if item.project_id else None,
            "owner_id": str(item.owner_id) if item.owner_id else None,
            "created_at": item.created_at.isoformat() if item.created_at else None,
        })
    return SearchResult(total=len(rows), items=rows)


@router.post("/", response_model=SavedFilterResponse, status_code=status.HTTP_201_CREATED)
async def save_filter(
    data: SavedFilterCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if data.project_id:
        await ensure_project_permission(
            db, current_user, data.project_id,
            PermissionResource.projects, PermissionAction.view,
        )
    rql, conditions = await _resolve_rql(
        db, rql=data.rql, conditions=data.conditions, sort=data.sort
    )
    conditions_json = json.dumps(
        [c.model_dump() for c in (conditions or [])], ensure_ascii=False
    )
    sort_json = json.dumps(data.sort, ensure_ascii=False) if data.sort else None
    saved = SavedFilter(
        name=data.name,
        owner_id=current_user.id,
        project_id=data.project_id,
        is_shared=data.is_shared,
        favorite=data.favorite,
        rql=rql,
        conditions=conditions_json,
        sort=sort_json,
    )
    db.add(saved)
    await db.flush()
    await db.refresh(saved)
    return _filter_to_response(saved)


@router.get("/", response_model=list[SavedFilterResponse])
async def list_saved_filters(
    project_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = select(SavedFilter).where(
        (SavedFilter.owner_id == current_user.id) | (SavedFilter.is_shared == True)
    )
    if project_id:
        query = query.where(SavedFilter.project_id == project_id)
    query = query.order_by(SavedFilter.created_at.desc())
    result = await db.execute(query)
    return [_filter_to_response(f) for f in result.scalars().all()]


@router.put("/{filter_id}", response_model=SavedFilterResponse)
async def update_saved_filter(
    filter_id: uuid.UUID,
    data: SavedFilterUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(SavedFilter).where(SavedFilter.id == filter_id))
    saved = result.scalar_one_or_none()
    if not saved:
        raise HTTPException(status_code=404, detail="筛选器不存在")
    if saved.owner_id != current_user.id:
        raise HTTPException(status_code=403, detail="只能修改自己创建的筛选器")
    update_data = data.model_dump(exclude_unset=True)
    if "rql" in update_data or "conditions" in update_data:
        raw_conditions = update_data.get("conditions")
        if isinstance(raw_conditions, list) and raw_conditions and isinstance(raw_conditions[0], dict):
            raw_conditions = [FilterCondition(**c) for c in raw_conditions]
        new_rql, new_conditions = await _resolve_rql(
            db,
            rql=update_data.get("rql"),
            conditions=raw_conditions,
            sort=update_data.get("sort"),
        )
        update_data["rql"] = new_rql
        # ``conditions`` is NOT NULL and is the legacy mirror of the RQL. A
        # partial update that sends only ``rql`` leaves no legacy conditions
        # to store, so keep the same shape a create produces (an empty list)
        # instead of writing None.
        update_data["conditions"] = json.dumps(
            [
                c.model_dump() if hasattr(c, "model_dump") else c
                for c in (new_conditions or [])
            ],
            ensure_ascii=False,
        )
    if "sort" in update_data and update_data["sort"] is not None:
        update_data["sort"] = json.dumps(update_data["sort"], ensure_ascii=False)
    for attr, value in update_data.items():
        setattr(saved, attr, value)
    await db.flush()
    await db.refresh(saved)
    return _filter_to_response(saved)


@router.delete("/{filter_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_saved_filter(
    filter_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(SavedFilter).where(SavedFilter.id == filter_id))
    saved = result.scalar_one_or_none()
    if not saved:
        raise HTTPException(status_code=404, detail="筛选器不存在")
    if saved.owner_id != current_user.id:
        raise HTTPException(status_code=403, detail="只能删除自己创建的筛选器")
    await db.delete(saved)
    await db.flush()
    return None
