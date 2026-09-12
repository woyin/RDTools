"""团队（Team）MCP 工具。

提供团队的增删改查以及成员管理能力。
"""

import json
import uuid
from typing import Any

from sqlalchemy import select

from mcp_server.server import mcp
from mcp_server.session import get_db_session
from mcp_server.tools._helpers import (
    create_and_respond,
    delete_and_respond,
    format_confirmation,
    format_error,
    format_item,
    get_entity_or_error,
    list_with_filters,
    parse_filters,
    update_and_respond,
)

from app.models.team import Team, TeamMember, TeamRole
from app.teams.schemas import (
    TeamCreate,
    TeamMemberResponse,
    TeamResponse,
    TeamUpdate,
)


@mcp.tool()
async def list_teams(
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出团队。可按状态筛选。

    Args:
        status: 团队状态（可选）
        page: 页码，默认 1
        page_size: 每页数量，默认 20
    """
    filters: dict[str, Any] = parse_filters({
        "status": status,
    })
    async with get_db_session() as db:
        return await list_with_filters(
            db, Team, TeamResponse, filters, page, page_size
        )


@mcp.tool()
async def get_team(team_id: str) -> str:
    """根据 ID 获取单个团队的详细信息。

    Args:
        team_id: 团队 UUID
    """
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, Team, uuid.UUID(team_id), readonly=True)
        if error:
            return error
        resp = TeamResponse.model_validate(item).model_dump()
        return format_item("Team", resp)


@mcp.tool()
async def create_team(
    name: str,
    key: str,
    description: str | None = None,
    status: str | None = None,
) -> str:
    """创建一个新的团队。

    Args:
        name: 团队名称（必填）
        key: 团队唯一标识键（必填）
        description: 详细描述（可选）
        status: 状态（可选，默认 active）
    """
    data: dict[str, Any] = {
        "name": name,
        "key": key,
    }
    if description is not None:
        data["description"] = description
    if status is not None:
        data["status"] = status

    async with get_db_session() as db:
        return await create_and_respond(
            db, Team, TeamResponse, data, identifier_field="key"
        )


@mcp.tool()
async def update_team(
    team_id: str,
    name: str | None = None,
    description: str | None = None,
    status: str | None = None,
) -> str:
    """更新团队的字段。

    Args:
        team_id: 团队 UUID（必填）
        name: 新名称（可选）
        description: 新描述（可选）
        status: 新状态（可选）
    """
    data: dict[str, Any] = {}
    if name is not None:
        data["name"] = name
    if description is not None:
        data["description"] = description
    if status is not None:
        data["status"] = status

    async with get_db_session() as db:
        return await update_and_respond(
            db, Team, TeamResponse, uuid.UUID(team_id), data
        )


@mcp.tool()
async def delete_team(team_id: str) -> str:
    """删除指定团队。

    Args:
        team_id: 团队 UUID
    """
    async with get_db_session() as db:
        return await delete_and_respond(db, Team, uuid.UUID(team_id))


@mcp.tool()
async def add_team_member(
    team_id: str,
    user_id: str,
    role: str = "member",
) -> str:
    """向团队添加成员。

    Args:
        team_id: 团队 UUID（必填）
        user_id: 用户 UUID（必填）
        role: 团队角色，默认 member（可选）
    """
    async with get_db_session() as db:
        team, error = await get_entity_or_error(db, Team, uuid.UUID(team_id), readonly=True)
        if error:
            return error

        member = TeamMember(
            team_id=uuid.UUID(team_id),
            user_id=uuid.UUID(user_id),
            role=role,
        )
        db.add(member)
        await db.flush()
        await db.refresh(member)
        resp = TeamMemberResponse.model_validate(member).model_dump()
        return (
            format_confirmation("TeamMember", str(member.id), "创建")
            + "\n"
            + json.dumps(resp, ensure_ascii=False, default=str)
        )


@mcp.tool()
async def remove_team_member(
    team_id: str,
    user_id: str,
) -> str:
    """从团队移除成员。

    Args:
        team_id: 团队 UUID（必填）
        user_id: 用户 UUID（必填）
    """
    async with get_db_session() as db:
        stmt = select(TeamMember).where(
            TeamMember.team_id == uuid.UUID(team_id),
            TeamMember.user_id == uuid.UUID(user_id),
        )
        result = await db.execute(stmt)
        member = result.scalar_one_or_none()
        if member is None:
            return format_error("未找到该团队成员记录")
        await db.delete(member)
        await db.flush()
        return format_confirmation(
            "TeamMember", f"team={team_id} user={user_id}", "删除"
        )


# --- A31: tool authorization registrations -----------------------------------

from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy

from app.models.team import Team as _Team

_register_policy("list_teams", _ToolPolicy(
    resource="projects", action="view", collection=True))
_register_policy("get_team", _ToolPolicy(
    resource="projects", action="view", project_source="object",
    model=_Team, object_id_argument="team_id"))
_register_policy("create_team", _ToolPolicy(
    resource="projects", action="create", project_source="none"))
_register_policy("update_team", _ToolPolicy(
    resource="projects", action="edit", project_source="object",
    model=_Team, object_id_argument="team_id"))
_register_policy("delete_team", _ToolPolicy(
    resource="projects", action="delete", project_source="object",
    model=_Team, object_id_argument="team_id"))
_register_policy("add_team_member", _ToolPolicy(
    resource="projects", action="edit", project_source="object",
    model=_Team, object_id_argument="team_id"))
_register_policy("remove_team_member", _ToolPolicy(
    resource="projects", action="edit", project_source="object",
    model=_Team, object_id_argument="team_id"))
