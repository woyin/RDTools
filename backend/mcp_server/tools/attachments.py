"""附件（Attachment）MCP 工具。

提供附件的查询和上传能力。
"""

import base64
import json
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import noload

from mcp_server.server import mcp
from mcp_server.session import get_db_session, get_current_user
from mcp_server.tools._helpers import (
    create_and_respond,
    format_error,
)

from app.models.attachment import Attachment
from app.attachments.schemas import AttachmentResponse


@mcp.tool()
async def list_attachments(
    entity_type: str,
    entity_id: str,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出指定实体的附件。

    Args:
        entity_type: 实体类型（如 requirement、issue、work_item 等）
        entity_id: 实体 UUID
        page: 页码，默认 1
        page_size: 每页数量，默认 20
    """
    async with get_db_session() as db:
        eid = uuid.UUID(entity_id)
        where = (Attachment.entity_type == entity_type, Attachment.entity_id == eid)
        total = (await db.execute(
            select(func.count()).select_from(Attachment).where(*where)
        )).scalar() or 0

        stmt = (
            select(Attachment).options(noload("*"))
            .where(*where)
            .order_by(Attachment.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        result = await db.execute(stmt)
        items = result.scalars().all()
        data = [AttachmentResponse.model_validate(item).model_dump() for item in items]
        return json.dumps(
            {"items": data, "page": page, "page_size": len(data), "total": total},
            ensure_ascii=False,
            default=str,
        )


@mcp.tool()
async def upload_attachment(
    entity_type: str,
    entity_id: str,
    filename: str,
    content_base64: str,
) -> str:
    """为指定实体上传附件。内容需以 Base64 编码传入。

    Args:
        entity_type: 实体类型（必填）
        entity_id: 实体 UUID（必填）
        filename: 文件名（必填）
        content_base64: Base64 编码的文件内容（必填）
    """
    try:
        file_bytes = base64.b64decode(content_base64)
    except Exception:
        return format_error("无效的 Base64 编码内容")

    import mimetypes
    content_type, _ = mimetypes.guess_type(filename) or "application/octet-stream"

    storage_path = f"uploads/{uuid.uuid4().hex}/{filename}"

    data: dict[str, Any] = {
        "entity_type": entity_type,
        "entity_id": uuid.UUID(entity_id),
        "filename": filename,
        "content_type": content_type or "application/octet-stream",
        "file_size": len(file_bytes),
        "storage_path": storage_path,
    }

    user = get_current_user()
    if user:
        data["uploaded_by"] = user.id

    async with get_db_session() as db:
        return await create_and_respond(
            db, Attachment, AttachmentResponse, data, identifier_field="filename"
        )


# --- A18: tool authorization registrations -----------------------------------

from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy

from app.models.attachment import Attachment as _Attachment

_register_policy("list_attachments", _ToolPolicy(
    resource="attachments", action="view", project_source="parent", collection=True))
_register_policy("upload_attachment", _ToolPolicy(
    resource="attachments", action="create", project_source="parent"))
