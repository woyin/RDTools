"""Comments router: list, create, delete."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.comments.schemas import CommentCreate, CommentResponse, CommentUpdate
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.entity_scope import resolve_entity_project_id
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.comment import Comment
from app.models.user import User
from app.mentions.service import notify_new_mentions, resolve_project_mention_ids
from app.notifications.work_item_events import (
    ensure_watch,
    notify_users,
    watcher_ids as list_work_item_watcher_ids,
)

router = APIRouter(prefix="/comments", tags=["comments"])


def _to_response(comment: Comment) -> CommentResponse:
    return CommentResponse(
        id=comment.id,
        entity_type=comment.entity_type,
        entity_id=comment.entity_id,
        author_id=comment.author_id,
        content=comment.content,
        parent_id=comment.parent_id,
        created_at=comment.created_at,
        author_name=comment.author.full_name or comment.author.username
        if comment.author
        else None,
    )


@router.get("/", response_model=list[CommentResponse])
async def list_comments(
    entity_type: str,
    entity_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project_id = await resolve_entity_project_id(db, entity_type, entity_id)
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.comments, PermissionAction.view,
    )
    result = await db.execute(
        select(Comment)
        .where(Comment.entity_type == entity_type, Comment.entity_id == entity_id)
        .order_by(Comment.created_at)
    )
    return [_to_response(c) for c in result.scalars().all()]


@router.post("/", response_model=CommentResponse, status_code=status.HTTP_201_CREATED)
async def create_comment(
    data: CommentCreate,
    entity_type: str,
    entity_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project_id = await resolve_entity_project_id(db, entity_type, entity_id)
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.comments, PermissionAction.create,
    )
    if data.parent_id:
        parent = await db.get(Comment, data.parent_id)
        if not parent or parent.entity_type != entity_type or parent.entity_id != entity_id:
            raise HTTPException(status_code=400, detail="父评论不属于当前实体")
    comment = Comment(
        entity_type=entity_type,
        entity_id=entity_id,
        author_id=current_user.id,
        content=data.content,
        parent_id=data.parent_id,
    )
    db.add(comment)
    await db.flush()
    await db.refresh(comment)
    # JR-U02: mention notifications for newly mentioned project members.
    # JR-U08: the commenter auto-watches; watchers hear about the new
    # comment; each recipient gets exactly one notification — freshly
    # mentioned users keep the mention notification and are excluded from
    # the watcher one.
    mentioned = await resolve_project_mention_ids(db, data.content, project_id)
    for user_id in mentioned:
        await ensure_watch(db, user_id, entity_id)
    await ensure_watch(db, current_user.id, entity_id)
    watcher_ids = await list_work_item_watcher_ids(db, entity_id)
    actor_name = current_user.full_name or current_user.username
    # JR-U09: emails deep-link to the item permalink when the comment sits on
    # a work item; other entity types keep a plain link.
    comment_link = None
    if entity_type == "work_item":
        from app.models.work_item import WorkItem

        item = await db.get(WorkItem, entity_id)
        if item is not None and item.key:
            comment_link = f"/browse/{item.key}"
    await notify_users(
        db,
        project_id=project_id,
        event_type="comment.added",
        actor=current_user,
        recipient_ids=watcher_ids - mentioned,
        title_for=lambda uid: f"{actor_name} 评论了「{entity_type}」",
        message_for=lambda uid: f"{actor_name}：{data.content[:200]}",
        related_entity_type=entity_type,
        related_entity_id=entity_id,
        email_prefix="新评论",
        email_link=comment_link,
    )
    await notify_new_mentions(
        db,
        project_id=project_id,
        old_text="",
        new_text=data.content,
        actor=current_user,
        entity_label="评论",
        related_entity_type=entity_type,
        related_entity_id=entity_id,
    )

    # JR-U10: durable project-stream event for live detail updates.
    from app.events.project_stream import append_project_event

    await append_project_event(
        db,
        project_id=project_id,
        user_id=current_user.id,
        action="comment.added",
        entity_type=entity_type,
        entity_id=entity_id,
        entity_title=f"{entity_type} 评论",
    )
    return _to_response(comment)


@router.patch("/{comment_id}", response_model=CommentResponse)
async def update_comment(
    comment_id: uuid.UUID,
    data: CommentUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """JR-U02: edit comment content; only newly added mentions notify."""
    comment = await db.get(Comment, comment_id)
    if not comment:
        raise HTTPException(status_code=404, detail="评论不存在")
    if comment.author_id != current_user.id:
        raise HTTPException(status_code=403, detail="只能编辑自己的评论")
    project_id = await resolve_entity_project_id(
        db, comment.entity_type, comment.entity_id
    )
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.comments, PermissionAction.edit,
    )
    old_content = comment.content
    comment.content = data.content
    await db.flush()
    await db.refresh(comment)
    await notify_new_mentions(
        db,
        project_id=project_id,
        old_text=old_content,
        new_text=data.content,
        actor=current_user,
        entity_label="评论",
        related_entity_type=comment.entity_type,
        related_entity_id=comment.entity_id,
    )
    return _to_response(comment)


@router.delete("/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_comment(
    comment_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Comment).where(Comment.id == comment_id))
    comment = result.scalar_one_or_none()
    if not comment:
        raise HTTPException(status_code=404, detail="评论不存在")
    project_id = await resolve_entity_project_id(
        db, comment.entity_type, comment.entity_id
    )
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.comments, PermissionAction.edit,
    )
    if comment.author_id != current_user.id and current_user.role != "admin":
        raise HTTPException(status_code=403, detail="只能删除自己的评论")
    await db.delete(comment)
    await db.flush()
