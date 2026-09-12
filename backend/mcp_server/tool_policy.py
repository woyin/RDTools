"""MCP tool authorization policies (A16).

Every registered tool declares which resource/action it exercises, where the
operation's real project comes from (a parameter or the referenced object),
and whether its result is a collection that must be pre-filtered by the
caller's authorized scope. ``authorize_tool_call`` is the single entry point
combining identity, API-key scope, and project business permission. Tools
without a registered policy are denied, never silently allowed.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.work_items.access import WorkItemPrincipal


#: Explicit allow-list of polymorphic parent types. A comment/attachment
#: naming a type outside this table is denied — never resolved loosely.
POLYMORPHIC_PARENTS: dict[str, Any] = {}


def register_polymorphic_parent(entity_type: str, model: Any) -> None:
    POLYMORPHIC_PARENTS[entity_type] = model


@dataclass(frozen=True)
class ToolPolicy:
    """Authorization declaration for one registered MCP tool.

    ``project_source``:
        - ``"argument"``: the operation's project comes from a project_id
          argument (create-style tools).
        - ``"object"``: the project is resolved from the referenced object;
          when the arguments also carry a project_id it must match.
        - ``"parent"``: polymorphic parent via (entity_type, entity_id)
          arguments, resolved through :data:`POLYMORPHIC_PARENTS`.
        - ``"none"``: no single project applies.
    ``collection``: the tool returns a list, so the verdict carries the
    caller's authorized project scope to inject into the query BEFORE it runs.
    """

    resource: str
    action: str = PermissionAction.view.value
    project_source: str = "none"
    model: Any = None
    object_id_argument: str = "id"
    collection: bool = False
    parent_type_argument: str = "entity_type"
    parent_id_argument: str = "entity_id"
    # Relationship chain from the resolved object to its project, e.g.
    # ("space",) for wiki pages (page.space.project_id).
    project_via: tuple[str, ...] = ()


_REGISTRY: dict[str, ToolPolicy] = {}


def register_policy(tool_name: str, policy: ToolPolicy) -> None:
    _REGISTRY[tool_name] = policy


def get_policy(tool_name: str) -> ToolPolicy | None:
    return _REGISTRY.get(tool_name)


def registered_policies() -> dict[str, ToolPolicy]:
    return dict(_REGISTRY)


@dataclass(frozen=True)
class PolicyVerdict:
    allowed: bool
    error: str | None = None
    principal: WorkItemPrincipal | None = None
    # Collection tools: project ids the caller is authorized to see. None
    # means no scope restriction (membership still applies in the query).
    authorized_project_ids: frozenset[str] | None = None


def _as_uuid(value: Any) -> uuid.UUID | None:
    if value is None:
        return None
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


async def authorize_tool_call(
    db: AsyncSession,
    user: User,
    tool_name: str,
    arguments: dict[str, Any],
) -> PolicyVerdict:
    """Authorize one tool call: identity + scope + business permission."""
    policy = get_policy(tool_name)
    if policy is None:
        return PolicyVerdict(
            allowed=False,
            error=f"工具 {tool_name} 未登记授权策略，拒绝执行",
        )
    principal = WorkItemPrincipal.from_request(user)
    resource = PermissionResource(policy.resource)
    action = PermissionAction(policy.action)

    project_id: uuid.UUID | None = None
    if policy.project_source == "parent":
        parent_type = arguments.get(policy.parent_type_argument)
        parent_model = POLYMORPHIC_PARENTS.get(str(parent_type))
        if parent_model is None:
            return PolicyVerdict(
                allowed=False,
                error=f"未知的实体类型 {parent_type}",
                principal=principal,
            )
        parent_id = _as_uuid(arguments.get(policy.parent_id_argument))
        if parent_id is None:
            return PolicyVerdict(
                allowed=False,
                error=f"缺少父对象参数 {policy.parent_id_argument}",
                principal=principal,
            )
        parent = await db.get(parent_model, parent_id)
        if parent is None:
            return PolicyVerdict(
                allowed=False, error="父对象不存在", principal=principal
            )
        project_id = getattr(parent, "project_id", None)
        if project_id is None:
            return PolicyVerdict(
                allowed=False, error="父对象不属于任何项目", principal=principal
            )
    elif policy.project_source == "argument":
        project_id = _as_uuid(arguments.get("project_id"))
    elif policy.project_source == "object":
        object_id = _as_uuid(arguments.get(policy.object_id_argument))
        if object_id is None:
            return PolicyVerdict(
                allowed=False,
                error=f"缺少对象参数 {policy.object_id_argument}",
                principal=principal,
            )
        obj = await db.get(policy.model, object_id)
        if obj is None:
            return PolicyVerdict(
                allowed=False, error="对象不存在", principal=principal
            )
        project_id = getattr(obj, "project_id", None)
        if project_id is None and policy.project_via:
            target = obj
            for relation in policy.project_via:
                target = getattr(target, relation, None)
                if target is None:
                    break
            if target is not None:
                project_id = getattr(target, "project_id", None)
        declared = _as_uuid(arguments.get("project_id"))
        if declared is not None and project_id is not None and declared != project_id:
            return PolicyVerdict(
                allowed=False,
                error="参数项目与对象所属项目不一致",
                principal=principal,
            )

    if project_id is not None:
        if principal.scopes.restricts_projects() and str(project_id) not in (
            principal.scopes.projects
        ):
            return PolicyVerdict(
                allowed=False,
                error="凭据 scope 不包含该项目",
                principal=principal,
            )
        try:
            await ensure_project_permission(db, user, project_id, resource, action)
        except HTTPException as exc:
            return PolicyVerdict(
                allowed=False, error=str(exc.detail), principal=principal
            )

    authorized_projects: frozenset[str] | None = None
    if policy.collection and principal.scopes.restricts_projects():
        authorized_projects = principal.scopes.projects

    return PolicyVerdict(
        allowed=True,
        principal=principal,
        authorized_project_ids=authorized_projects,
    )
