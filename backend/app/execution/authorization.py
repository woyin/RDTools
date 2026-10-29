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


def _ensure_key_not_expired(expires_at: datetime | None) -> None:
    """Reject a saved API key whose expiry time has already passed."""
    if expires_at is None:
        return
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at <= datetime.now(UTC):
        raise AgentError("permission_denied", "运行使用的 API key 已过期。")


async def _reload_key_scopes(
    db: AsyncSession, user: User, key_id_value: Any
) -> tuple[uuid.UUID | None, ExecutionScopes]:
    """Reload the saved API-key reference and return its current action scopes."""
    if key_id_value is None:
        return None, ExecutionScopes.unrestricted()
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
    _ensure_key_not_expired(key.expires_at)
    try:
        current_scopes = ExecutionScopes.from_columns(
            key.scope_projects, key.scope_entities,
        )
    except ValueError:
        raise AgentError("permission_denied", "运行使用的 API key scope 已损坏。") from None
    return key_id, current_scopes


def _narrow_scopes_to_project(
    scopes: ExecutionScopes, project_id: uuid.UUID
) -> ExecutionScopes:
    """Restrict effective scopes to the single project bound by the run."""
    project = str(project_id)
    if scopes.restricts_projects() and project not in scopes.projects:
        raise AgentError("permission_denied", "运行 scope 不再包含目标项目。")
    return ExecutionScopes(
        projects=frozenset({project}),
        entities=scopes.entities,
        projects_are_restricted=True,
        entities_are_restricted=scopes.restricts_entities(),
    )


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
    key_id, current_scopes = await _reload_key_scopes(db, user, snapshot.get("api_key_id"))
    effective_scopes = initiating_scopes.intersect(current_scopes)
    if project_id is not None:
        effective_scopes = _narrow_scopes_to_project(effective_scopes, project_id)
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


_WORK_ITEM_CREATE_TOOLS = frozenset({"create_work_item"})
_WORK_ITEM_EDIT_TOOLS = frozenset({"assign_work_item", "update_work_item_status"})
_CODE_AGENT_TOOLS = frozenset({
    "drive_coding_agent", "open_pr", "read_file", "list_directory", "search_code",
    "git_log", "get_git_status", "get_diff", "get_file_content", "list_tree",
    "list_commits",
})


def _ensure_run_bound_project(project_id: uuid.UUID | None, arguments: dict[str, Any]) -> None:
    """Reject a tool call that targets a project other than the bound one."""
    if project_id is None:
        return
    declared_project = arguments.get("project_id")
    if declared_project is not None and str(declared_project) != str(project_id):
        raise AgentError("permission_denied", "工具不能切换到运行绑定以外的项目。")


def _ensure_key_scope_allows_tool(tool: Any) -> None:
    """Reject a tool that the live API-key action scope does not cover."""
    from app.core.execution_context import get_execution_context

    context = get_execution_context()
    scopes = context.scopes if context is not None else ExecutionScopes.unrestricted()
    if not scopes.restricts_entities():
        return
    names = scopes.entities
    capability = "tools:write" if tool.mutating else "tools:read"
    if tool.name not in names and capability not in names:
        raise AgentError("permission_denied", "当前 API key scope 不允许该工具。")


def _ensure_tool_in_saved_bundle(bundle: dict[str, Any] | None, tool: Any) -> None:
    """Reject a tool that is absent from the run's saved action list."""
    if bundle is None:
        return
    saved_actions = bundle.get("allowed_actions", [])
    if not any(
        isinstance(action, dict) and action.get("tool") == tool.name
        for action in saved_actions
    ):
        raise AgentError("permission_denied", "该工具不在运行创建时保存的动作清单中。")


def _required_permission(tool: Any) -> tuple[PermissionResource, PermissionAction]:
    """Map a tool name to the project permission its effect needs."""
    if tool.name in _WORK_ITEM_CREATE_TOOLS:
        return PermissionResource.work_items, PermissionAction.create
    if tool.name in _WORK_ITEM_EDIT_TOOLS:
        return PermissionResource.work_items, PermissionAction.edit
    if tool.name == "create_test_case":
        return PermissionResource.testing, PermissionAction.create
    if tool.name in _CODE_AGENT_TOOLS:
        action = PermissionAction.create if tool.mutating else PermissionAction.view
        return PermissionResource.code_agent, action
    if tool.name == "plan_sprint":
        return PermissionResource.sprints, PermissionAction.view
    return PermissionResource.analytics, PermissionAction.view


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
    _ensure_run_bound_project(project_id, arguments)
    _ensure_key_scope_allows_tool(tool)
    _ensure_tool_in_saved_bundle(bundle, tool)
    if project_id is None:
        return
    resource, action = _required_permission(tool)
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
