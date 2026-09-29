"""评论（Comment）MCP 工具。

提供通用评论的查询、创建、更新和删除能力。
"""

import json
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import noload

from mcp_server.server import mcp
from mcp_server.session import get_db_session, get_current_user
from mcp_server.tools._helpers import (
    create_and_respond,
    delete_and_respond,
    update_and_respond,
)

from app.models.comment import Comment
from app.comments.schemas import CommentResponse


@mcp.tool()
async def list_comments(
    entity_type: str,
    entity_id: str,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出指定实体的评论。

    Args:
        entity_type: 实体类型（如 requirement、issue、work_item 等）
        entity_id: 实体 UUID
        page: 页码，默认 1
        page_size: 每页数量，默认 20
    """
    async with get_db_session() as db:
        eid = uuid.UUID(entity_id)
        where = (Comment.entity_type == entity_type, Comment.entity_id == eid)
        total = (await db.execute(
            select(func.count()).select_from(Comment).where(*where)
        )).scalar() or 0

        stmt = (
            select(Comment).options(noload("*"))
            .where(*where)
            .order_by(Comment.created_at)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        result = await db.execute(stmt)
        items = result.scalars().all()
        data = [CommentResponse.model_validate(item).model_dump() for item in items]
        return json.dumps(
            {"items": data, "page": page, "page_size": len(data), "total": total},
            ensure_ascii=False,
            default=str,
        )


@mcp.tool()
async def create_comment(
    entity_type: str,
    entity_id: str,
    content: str,
    parent_id: str | None = None,
) -> str:
    """为指定实体创建评论。

    Args:
        entity_type: 实体类型（必填）
        entity_id: 实体 UUID（必填）
        content: 评论内容（必填）
        parent_id: 父评论 UUID（可选，用于回复）
    """
    data: dict[str, Any] = {
        "entity_type": entity_type,
        "entity_id": uuid.UUID(entity_id),
        "content": content,
    }
    if parent_id is not None:
        data["parent_id"] = uuid.UUID(parent_id)

    user = get_current_user()
    if user:
        data["author_id"] = user.id

    async with get_db_session() as db:
        return await create_and_respond(
            db, Comment, CommentResponse, data, identifier_field="content"
        )


@mcp.tool()
async def update_comment(
    comment_id: str,
    content: str,
) -> str:
    """更新评论内容。

    Args:
        comment_id: 评论 UUID（必填）
        content: 新评论内容（必填）
    """
    async with get_db_session() as db:
        return await update_and_respond(
            db, Comment, CommentResponse, uuid.UUID(comment_id), {"content": content}
        )


@mcp.tool()
async def delete_comment(comment_id: str) -> str:
    """删除指定评论。

    Args:
        comment_id: 评论 UUID
    """
    async with get_db_session() as db:
        return await delete_and_respond(db, Comment, uuid.UUID(comment_id))


# --- A18: tool authorization registrations -----------------------------------

from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy
from mcp_server.tool_policy import register_polymorphic_parent as _register_parent

from app.models.work_item import WorkItem as _WorkItem

# JR-M08: requirements merged into work items; a "requirement" parent id is
# a requirement-kind work item id (legacy ids resolve via legacy_id_map).
_register_parent("requirement", _WorkItem)
# JR-M06: issues merged into work items the same way — an "issue" parent id
# is a bug-type work item id (legacy ids resolve via legacy_id_map).
_register_parent("issue", _WorkItem)
_register_parent("work_item", _WorkItem)

_register_policy("list_comments", _ToolPolicy(
    resource="comments", action="view", project_source="parent", collection=True))
_register_policy("create_comment", _ToolPolicy(
    resource="comments", action="create", project_source="parent"))
_register_policy("update_comment", _ToolPolicy(
    resource="comments", action="edit", project_source="object",
    model=Comment, object_id_argument="comment_id"))
_register_policy("delete_comment", _ToolPolicy(
    resource="comments", action="delete", project_source="object",
    model=Comment, object_id_argument="comment_id"))
