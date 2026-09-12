"""Managed agent identity provisioning (T01).

Administrators create and retire agent identities: a User with
``user_kind=agent`` (no interactive password), project memberships, and a
scoped API key. The raw key is returned exactly once in the issuance
response and never appears in audit entries. Deactivation revokes the
identity and its keys so new requests fail immediately.
"""

from __future__ import annotations

import json
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit_logs.service import AuditService
from app.models.api_key import ApiKey
from app.models.project import Project
from app.models.team import ProjectMember, TeamRole
from app.models.user import User, UserKind
from mcp_server.auth import generate_api_key


async def _ensure_projects_exist(db: AsyncSession, project_ids: list[uuid.UUID]) -> None:
    for pid in project_ids:
        if await db.get(Project, pid) is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"项目 {pid} 不存在",
            )


async def create_agent_identity(
    db: AsyncSession,
    *,
    admin: User,
    username: str,
    agent_name: str,
    full_name: str | None,
    project_ids: list[uuid.UUID],
    tool_scopes: list[str],
) -> tuple[User, str]:
    """Provision one agent identity; returns (user, raw_key).

    ``raw_key`` is shown once — callers must return it in the issuance
    response and nothing else may persist it.
    """
    if admin.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="仅系统管理员可配置 Agent 身份")

    existing = await db.execute(
        select(User).where(
            (User.agent_name == agent_name) | (User.username == username)
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="agent_name 或用户名已存在",
        )

    await _ensure_projects_exist(db, project_ids)

    agent = User(
        username=username,
        email=f"{username}@agents.internal",
        full_name=full_name or agent_name,
        # Agents never sign in interactively: no password is issued.
        hashed_password=None,
        user_kind=UserKind.agent.value,
        agent_name=agent_name,
    )
    db.add(agent)
    await db.flush()

    for pid in project_ids:
        db.add(ProjectMember(project_id=pid, user_id=agent.id, role=TeamRole.member.value))

    raw_key, key_hash, key_prefix = generate_api_key()
    db.add(ApiKey(
        name=f"agent:{agent_name}",
        key_hash=key_hash,
        key_prefix=key_prefix,
        user_id=agent.id,
        # The key scope is bounded by the operator's selection; it grants no
        # rights beyond the projects the admin explicitly attached.
        scope_projects=json.dumps([str(pid) for pid in project_ids]),
        scope_entities=json.dumps(tool_scopes),
    ))

    await AuditService.log_action(
        db,
        user_id=admin.id,
        action="admin.agent.create",
        entity_type="user",
        entity_id=str(agent.id),
        changes={
            "agent_name": agent_name,
            "project_ids": [str(pid) for pid in project_ids],
            "tool_scopes": tool_scopes,
            # The raw key is intentionally absent from the audit record.
            "key_prefix": key_prefix,
        },
        actor_type="human",
    )
    await db.flush()
    return agent, raw_key


async def deactivate_agent_identity(
    db: AsyncSession,
    *,
    admin: User,
    agent_id: uuid.UUID,
) -> User:
    """Deactivate an agent identity and revoke its API keys."""
    if admin.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="仅系统管理员可停用 Agent 身份")

    agent = await db.get(User, agent_id)
    if agent is None or agent.user_kind != UserKind.agent.value:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent 身份不存在")

    agent.is_active = False
    keys = (
        await db.execute(select(ApiKey).where(ApiKey.user_id == agent.id))
    ).scalars().all()
    for key in keys:
        key.is_active = False

    await AuditService.log_action(
        db,
        user_id=admin.id,
        action="admin.agent.deactivate",
        entity_type="user",
        entity_id=str(agent.id),
        changes={"agent_name": agent.agent_name or "", "revoked_keys": len(keys)},
        actor_type="human",
    )
    await db.flush()
    return agent
