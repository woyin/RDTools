"""Watches and Votes router."""

import uuid
from typing import Any, cast

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy import delete, func, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.entity_scope import resolve_entity_project_id
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.models.watch import Vote, Watch
from app.watches.schemas import (
    VoteCreate,
    VoteResponse,
    VoteSummaryResponse,
    WatchCreate,
    WatchResponse,
)

router = APIRouter(tags=["watches"])


# ---------- Watches ----------


@router.get(
    "/watches/my",
    response_model=list[WatchResponse],
)
async def list_my_watches(
    entity_type: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all entities the current user is watching."""
    q = select(Watch).where(Watch.user_id == current_user.id)
    if entity_type:
        q = q.where(Watch.entity_type == entity_type)
    q = q.order_by(Watch.created_at.desc())
    result = await db.execute(q)
    watches = result.scalars().all()
    return [_to_watch_response(w) for w in watches]


@router.get(
    "/watches/check",
    response_model=dict,
)
async def check_watch(
    entity_type: str,
    entity_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Check if the current user is watching an entity."""
    project_id = await resolve_entity_project_id(db, entity_type, entity_id)
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.interactions, PermissionAction.view,
    )
    result = await db.execute(
        select(Watch).where(
            Watch.user_id == current_user.id,
            Watch.entity_type == entity_type,
            Watch.entity_id == entity_id,
        )
    )
    watch = result.scalar_one_or_none()
    return {"watching": watch is not None, "watch_id": watch.id if watch else None}


@router.get(
    "/watches/count",
    response_model=dict,
)
async def watch_count(
    entity_type: str,
    entity_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get the number of watchers for an entity."""
    project_id = await resolve_entity_project_id(db, entity_type, entity_id)
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.interactions, PermissionAction.view,
    )
    result = await db.execute(
        select(func.count(Watch.id)).where(
            Watch.entity_type == entity_type,
            Watch.entity_id == entity_id,
        )
    )
    count = result.scalar_one()
    return {"count": count}


@router.get(
    "/watches/{entity_type}/{entity_id}",
    response_model=list[WatchResponse],
)
async def list_watchers(
    entity_type: str,
    entity_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all users watching an entity."""
    project_id = await resolve_entity_project_id(db, entity_type, entity_id)
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.interactions, PermissionAction.view,
    )
    result = await db.execute(
        select(Watch)
        .where(Watch.entity_type == entity_type, Watch.entity_id == entity_id)
        .order_by(Watch.created_at)
    )
    return [_to_watch_response(w) for w in result.scalars().all()]


@router.post(
    "/watches/",
    response_model=WatchResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_watch(
    data: WatchCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Start watching an entity."""
    # Check if already watching
    project_id = await resolve_entity_project_id(db, data.entity_type, data.entity_id)
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.interactions, PermissionAction.edit,
    )
    existing = await db.execute(
        select(Watch).where(
            Watch.user_id == current_user.id,
            Watch.entity_type == data.entity_type,
            Watch.entity_id == data.entity_id,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="已经在关注此实体")

    watch = Watch(
        user_id=current_user.id,
        entity_type=data.entity_type,
        entity_id=data.entity_id,
    )
    db.add(watch)
    await db.flush()
    await db.refresh(watch)
    return _to_watch_response(watch)


@router.delete(
    "/watches/{entity_type}/{entity_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_watch(
    entity_type: str,
    entity_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Stop watching an entity."""
    project_id = await resolve_entity_project_id(db, entity_type, entity_id)
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.interactions, PermissionAction.edit,
    )
    result = cast(CursorResult[Any], await db.execute(
        delete(Watch).where(
            Watch.user_id == current_user.id,
            Watch.entity_type == entity_type,
            Watch.entity_id == entity_id,
        )
    ))
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="未关注此实体")


# ---------- Votes ----------


@router.get(
    "/votes/summary",
    response_model=VoteSummaryResponse,
)
async def vote_summary(
    entity_type: str,
    entity_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get vote count and whether current user has voted."""
    project_id = await resolve_entity_project_id(db, entity_type, entity_id)
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.interactions, PermissionAction.view,
    )
    count_result = await db.execute(
        select(func.count(Vote.id)).where(
            Vote.entity_type == entity_type,
            Vote.entity_id == entity_id,
        )
    )
    count = count_result.scalar_one()

    my_vote_result = await db.execute(
        select(Vote).where(
            Vote.user_id == current_user.id,
            Vote.entity_type == entity_type,
            Vote.entity_id == entity_id,
        )
    )
    voted_by_me = my_vote_result.scalar_one_or_none() is not None

    return VoteSummaryResponse(
        entity_type=entity_type,
        entity_id=entity_id,
        vote_count=count,
        voted_by_me=voted_by_me,
    )


@router.get(
    "/votes/{entity_type}/{entity_id}",
    response_model=list[VoteResponse],
)
async def list_voters(
    entity_type: str,
    entity_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all users who voted on an entity."""
    project_id = await resolve_entity_project_id(db, entity_type, entity_id)
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.interactions, PermissionAction.view,
    )
    result = await db.execute(
        select(Vote)
        .where(Vote.entity_type == entity_type, Vote.entity_id == entity_id)
        .order_by(Vote.created_at)
    )
    return [_to_vote_response(v) for v in result.scalars().all()]


@router.post(
    "/votes/",
    response_model=VoteResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_vote(
    data: VoteCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Vote on an entity."""
    project_id = await resolve_entity_project_id(db, data.entity_type, data.entity_id)
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.interactions, PermissionAction.edit,
    )
    existing = await db.execute(
        select(Vote).where(
            Vote.user_id == current_user.id,
            Vote.entity_type == data.entity_type,
            Vote.entity_id == data.entity_id,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="已经投过票")

    vote = Vote(
        user_id=current_user.id,
        entity_type=data.entity_type,
        entity_id=data.entity_id,
    )
    db.add(vote)
    await db.flush()
    await db.refresh(vote)
    return _to_vote_response(vote)


@router.delete(
    "/votes/{entity_type}/{entity_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_vote(
    entity_type: str,
    entity_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Remove vote from an entity."""
    project_id = await resolve_entity_project_id(db, entity_type, entity_id)
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.interactions, PermissionAction.edit,
    )
    result = cast(CursorResult[Any], await db.execute(
        delete(Vote).where(
            Vote.user_id == current_user.id,
            Vote.entity_type == entity_type,
            Vote.entity_id == entity_id,
        )
    ))
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="未对此实体投票")


# ---------- Helpers ----------


def _to_watch_response(w: Watch) -> WatchResponse:
    return WatchResponse(
        id=w.id,
        user_id=w.user_id,
        entity_type=w.entity_type,
        entity_id=w.entity_id,
        created_at=w.created_at,
        user_name=w.user.full_name or w.user.username if w.user else None,
    )


def _to_vote_response(v: Vote) -> VoteResponse:
    return VoteResponse(
        id=v.id,
        user_id=v.user_id,
        entity_type=v.entity_type,
        entity_id=v.entity_id,
        created_at=v.created_at,
        user_name=v.user.full_name or v.user.username if v.user else None,
    )
