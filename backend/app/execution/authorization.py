"""Resolve the current authority for a persisted run.

Run inputs are immutable, but permission is live: each worker attempt checks
the initiating user, the original API-key ceiling, the key's current state,
and project membership before it reads task context or performs a tool effect.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.agents.errors import AgentError
from app.core.actor import ActorType
from app.core.execution_context import ExecutionContext, ExecutionScopes
from app.core.permissions import ensure_project_permission, invalidate_permission_cache
from app.models.api_key import ApiKey
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User


def _snapshot_scopes(snapshot: dict[str, Any] | None) -> ExecutionScopes:
    snapshot = snapshot or {}
    projects = snapshot.get("scope_projects", [])
    entities = snapshot.get("scope_entities", [])
    if not isinstance(projects, list) or any(not isinstance(x, str) for x in projects):
        raise AgentError("permission_denied", "运行保存的项目 scope 无效。")
    if not isinstance(entities, list) or any(not isinstance(x, str) for x in entities):
        raise AgentError("permission_denied", "运行保存的动作 scope 无效。")
    return ExecutionScopes(
        projects=frozenset(projects),
        entities=frozenset(entities),
        projects_are_restricted=bool(
            snapshot.get("projects_are_restricted", projects)
        ),
        entities_are_restricted=bool(
            snapshot.get("entities_are_restricted", entities)
        ),
    )


async def reload_run_initiator(db: AsyncSession, user_id: uuid.UUID) -> User:
    user = await db.scalar(
        select(User).where(User.id == user_id).execution_options(populate_existing=True)
    )
    if user is None or not user.is_active:
        raise AgentError("initiator_missing", "运行发起人不存在或已被禁用。")
    return user


async def resolve_run_execution_context(
    db: AsyncSession,
    user: User,
    *,
    project_id: uuid.UUID | None,
    authorization_snapshot: dict[str, Any] | None,
) -> ExecutionContext:
    """Reload live identity and intersect its scopes with the run's ceiling."""
    user = await reload_run_initiator(db, user.id)
    snapshot = authorization_snapshot or {}
    if snapshot.get("initiator_user_id") not in (None, str(user.id)):
        raise AgentError("permission_denied", "运行发起身份与保存的授权不一致。")

    initiating_scopes = _snapshot_scopes(snapshot)
    key_id_value = snapshot.get("api_key_id")
    key_id: uuid.UUID | None = None
    current_scopes = ExecutionScopes.unrestricted()
    if key_id_value is not None:
        try:
            key_id = uuid.UUID(str(key_id_value))
        except (ValueError, TypeError, AttributeError):
            raise AgentError("permission_denied", "运行保存的凭据引用无效。") from None
        key = await db.scalar(
            select(ApiKey)
            .where(ApiKey.id == key_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if key is None or key.user_id != user.id or not key.is_active:
            raise AgentError("permission_denied", "运行使用的 API key 已撤销。")
        expires_at = key.expires_at
        if expires_at is not None:
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=UTC)
            if expires_at <= datetime.now(UTC):
                raise AgentError("permission_denied", "运行使用的 API key 已过期。")
        try:
            current_scopes = ExecutionScopes.from_columns(
                key.scope_projects, key.scope_entities,
            )
        except ValueError:
            raise AgentError("permission_denied", "运行使用的 API key scope 已损坏。") from None

    effective_scopes = initiating_scopes.intersect(current_scopes)
    if project_id is not None:
        project = str(project_id)
        if effective_scopes.restricts_projects() and project not in effective_scopes.projects:
            raise AgentError("permission_denied", "运行 scope 不再包含目标项目。")
        effective_scopes = ExecutionScopes(
            projects=frozenset({project}),
            entities=effective_scopes.entities,
            projects_are_restricted=True,
            entities_are_restricted=effective_scopes.restricts_entities(),
        )
    return ExecutionContext(
        user_id=user.id,
        actor_type=ActorType(user.actor_type),
        entrypoint="worker",
        scopes=effective_scopes,
        api_key_id=key_id,
    )


async def authorize_run_context_read(
    db: AsyncSession,
    user: User,
    *,
    project_id: uuid.UUID | None,
) -> None:
    if project_id is None:
        return
    user = await reload_run_initiator(db, user.id)
    invalidate_permission_cache(db)
    try:
        await ensure_project_permission(
            db, user, project_id, PermissionResource.work_items, PermissionAction.view,
        )
    except HTTPException as exc:
        raise AgentError("permission_denied", "运行发起人已无权查看此项目。") from exc


async def authorize_agent_tool(
    db: AsyncSession,
    user: User,
    *,
    project_id: uuid.UUID | None,
    bundle: dict[str, Any] | None,
    tool: Any,
    arguments: dict[str, Any],
) -> None:
    """Enforce saved tool policy, live key action scope, and current role."""
    user = await reload_run_initiator(db, user.id)
    if project_id is not None:
        declared_project = arguments.get("project_id")
        if declared_project is not None and str(declared_project) != str(project_id):
            raise AgentError("permission_denied", "工具不能切换到运行绑定以外的项目。")

    from app.core.execution_context import get_execution_context

    context = get_execution_context()
    scopes = context.scopes if context is not None else ExecutionScopes.unrestricted()
    if scopes.restricts_entities():
        names = scopes.entities
        capability = "tools:write" if tool.mutating else "tools:read"
        if tool.name not in names and capability not in names:
            raise AgentError("permission_denied", "当前 API key scope 不允许该工具。")

    if bundle is not None:
        saved_actions = bundle.get("allowed_actions", [])
        if not any(
            isinstance(action, dict) and action.get("tool") == tool.name
            for action in saved_actions
        ):
            raise AgentError("permission_denied", "该工具不在运行创建时保存的动作清单中。")

    if project_id is None:
        return
    if tool.name in {"create_work_item"}:
        resource, action = PermissionResource.work_items, PermissionAction.create
    elif tool.name in {"assign_work_item", "update_work_item_status"}:
        resource, action = PermissionResource.work_items, PermissionAction.edit
    elif tool.name == "create_test_case":
        resource, action = PermissionResource.testing, PermissionAction.create
    elif tool.name in {"drive_coding_agent", "open_pr"} or tool.name in {
        "read_file", "list_directory", "search_code", "git_log",
        "get_git_status", "get_diff", "get_file_content", "list_tree",
        "list_commits",
    }:
        resource = PermissionResource.code_agent
        action = PermissionAction.create if tool.mutating else PermissionAction.view
    elif tool.name == "plan_sprint":
        resource, action = PermissionResource.sprints, PermissionAction.view
    else:
        resource, action = PermissionResource.analytics, PermissionAction.view
    invalidate_permission_cache(db)
    try:
        await ensure_project_permission(db, user, project_id, resource, action)
    except HTTPException as exc:
        raise AgentError("permission_denied", "运行发起人当前无权执行此工具。") from exc


async def authorize_coding_run(db: AsyncSession, run: Any) -> tuple[User, ExecutionContext]:
    """Resolve current authority for a coding process before it reads or writes."""
    user = await reload_run_initiator(db, run.user_id)
    context = await resolve_run_execution_context(
        db, user, project_id=run.project_id,
        authorization_snapshot=run.authorization_snapshot,
    )
    if context.scopes.restricts_entities() and not (
        "tools:write" in context.scopes.entities
        or "drive_coding_agent" in context.scopes.entities
    ):
        raise AgentError("permission_denied", "当前 API key scope 不允许执行编码动作。")
    if run.project_id is not None:
        invalidate_permission_cache(db)
        try:
            await ensure_project_permission(
                db, user, run.project_id,
                PermissionResource.code_agent, PermissionAction.create,
            )
            if run.context_bundle_id is not None:
                await ensure_project_permission(
                    db, user, run.project_id,
                    PermissionResource.work_items, PermissionAction.view,
                )
        except HTTPException as exc:
            raise AgentError("permission_denied", "运行发起人已无权执行此项目编码任务。") from exc
    return user, context
