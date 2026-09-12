"""Wiki（知识库）MCP 工具。

提供 Wiki 页面的查询能力。
"""

import json
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import noload

from mcp_server.server import mcp
from mcp_server.session import get_db_session
from mcp_server.tools._helpers import (
    format_item,
    get_entity_or_error,
)

from app.models.wiki import WikiPage
from app.wiki.schemas import WikiPageResponse


@mcp.tool()
async def list_wiki_pages(
    space_id: str,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出指定 Wiki 空间下的页面。

    Args:
        space_id: Wiki 空间 UUID（必填）
        page: 页码，默认 1
        page_size: 每页数量，默认 20
    """
    async with get_db_session() as db:
        sid = uuid.UUID(space_id)
        total = (await db.execute(
            select(func.count()).select_from(WikiPage).where(WikiPage.space_id == sid)
        )).scalar() or 0

        stmt = (
            select(WikiPage).options(noload("*"))
            .where(WikiPage.space_id == sid)
            .order_by(WikiPage.sort_order, WikiPage.created_at)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        result = await db.execute(stmt)
        items = result.scalars().all()
        data = [WikiPageResponse.model_validate(item).model_dump() for item in items]
        return json.dumps(
            {"items": data, "page": page, "page_size": len(data), "total": total},
            ensure_ascii=False,
            default=str,
        )


@mcp.tool()
async def get_wiki_page(page_id: str) -> str:
    """根据 ID 获取单个 Wiki 页面的详细信息。

    Args:
        page_id: Wiki 页面 UUID
    """
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, WikiPage, uuid.UUID(page_id), readonly=True)
        if error:
            return error
        resp = WikiPageResponse.model_validate(item).model_dump()
        return format_item("WikiPage", resp)


# --- A30: tool authorization registrations -----------------------------------

from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy

from app.models.wiki import WikiPage as _WikiPage
from app.models.wiki import WikiSpace as _WikiSpace

# The list tool takes a space_id: authorize against the space's project.
_register_policy("list_wiki_pages", _ToolPolicy(
    resource="work_items", action="view", project_source="object",
    model=_WikiSpace, object_id_argument="space_id", collection=True))
_register_policy("get_wiki_page", _ToolPolicy(
    resource="work_items", action="view", project_source="object",
    model=_WikiPage, object_id_argument="page_id",
    project_via=("space",)))
