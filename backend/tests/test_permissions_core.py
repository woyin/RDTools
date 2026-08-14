"""Unit tests for app.core.permissions context and project checks."""

import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.core.permissions import (
    ContextAction,
    context_role_allows,
    ensure_context_permission,
    ensure_project_permission,
    get_context_role,
    get_project_role,
    invalidate_permission_cache,
)
from app.models.permission import PermissionAction, PermissionResource, RolePermission
from app.models.team import MemberRole, ProjectMember, Team, TeamMember, TeamRole
from app.models.user import User, UserRole


@pytest.mark.asyncio
async def test_get_context_role_admin_shortcut(db_session, seed_user):
    seed_user.role = UserRole.admin.value
    assert await get_context_role(db_session, seed_user) == TeamRole.owner.value


@pytest.mark.asyncio
async def test_get_context_role_team_membership(db_session, seed_user):
    team = Team(name="Core Team", key=f"T{uuid.uuid4().hex[:6].upper()}")
    db_session.add(team)
    await db_session.flush()
    db_session.add(
        TeamMember(team_id=team.id, user_id=seed_user.id, role=TeamRole.admin.value)
    )
    await db_session.flush()
    role = await get_context_role(db_session, seed_user, team_id=team.id)
    assert role == TeamRole.admin.value


@pytest.mark.asyncio
async def test_get_context_role_project_membership_fallback(
    db_session, seed_user, seed_project
):
    other = User(username="other-ctx", email="other-ctx@example.test")
    db_session.add(other)
    await db_session.flush()
    db_session.add(
        ProjectMember(project_id=seed_project.id, user_id=other.id, role="member")
    )
    await db_session.flush()
    role = await get_context_role(db_session, other, project_id=seed_project.id)
    assert role == "member"


@pytest.mark.asyncio
async def test_get_context_role_defaults_to_viewer(db_session, seed_user):
    assert await get_context_role(db_session, seed_user) == TeamRole.viewer.value


def test_context_role_allows_matrix():
    assert context_role_allows("owner", ContextAction.administer) is True
    assert context_role_allows("admin", ContextAction.delete) is True
    assert context_role_allows("admin", ContextAction.administer) is False
    assert context_role_allows("member", ContextAction.edit) is True
    assert context_role_allows("member", ContextAction.delete) is False
    assert context_role_allows("viewer", ContextAction.view) is True
    assert context_role_allows("viewer", ContextAction.create) is False


@pytest.mark.asyncio
async def test_ensure_context_permission_pass_and_deny(db_session, seed_user):
    # viewer (no membership) may view but not edit
    await ensure_context_permission(db_session, seed_user, ContextAction.view)
    with pytest.raises(HTTPException) as exc:
        await ensure_context_permission(db_session, seed_user, ContextAction.edit)
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_get_project_role_none_without_project(db_session, seed_user):
    assert await get_project_role(db_session, seed_user, None) is None


@pytest.mark.asyncio
async def test_get_project_role_admin_and_owner(db_session, seed_user, seed_project):
    assert await get_project_role(db_session, seed_user, seed_project.id) == "owner"
    seed_user.role = UserRole.admin.value
    assert await get_project_role(db_session, seed_user, None) == "owner"


@pytest.mark.asyncio
async def test_invalidate_permission_cache_clears_verdicts(
    db_session, seed_user, seed_project
):
    member = User(username="member-inval", email="member-inval@example.test")
    db_session.add(member)
    await db_session.flush()
    db_session.add(
        ProjectMember(project_id=seed_project.id, user_id=member.id, role="member")
    )
    # explicit deny overrides the member default
    db_session.add(
        RolePermission(
            project_id=seed_project.id,
            role="member",
            resource=PermissionResource.work_items.value,
            action=PermissionAction.edit.value,
            allowed=False,
        )
    )
    await db_session.flush()

    with pytest.raises(HTTPException):
        await ensure_project_permission(
            db_session, member, seed_project.id,
            PermissionResource.work_items, PermissionAction.edit,
        )

    # flip the verdict and invalidate — the stale cache must not win
    result = await db_session.execute(
        select(RolePermission).where(
            RolePermission.project_id == seed_project.id,
            RolePermission.role == "member",
        )
    )
    result.scalar_one().allowed = True
    invalidate_permission_cache(db_session)

    await ensure_project_permission(
        db_session, member, seed_project.id,
        PermissionResource.work_items, PermissionAction.edit,
    )


@pytest.mark.asyncio
async def test_ensure_project_permission_with_loaded_project(
    db_session, seed_user, seed_project
):
    # owner passes with the preloaded project
    await ensure_project_permission(
        db_session, seed_user, seed_project.id,
        PermissionResource.work_items, PermissionAction.delete,
        project=seed_project,
    )

    outsider = User(username="outsider-proj", email="outsider-proj@example.test")
    db_session.add(outsider)
    await db_session.flush()
    with pytest.raises(HTTPException) as exc:
        await ensure_project_permission(
            db_session, outsider, seed_project.id,
            PermissionResource.work_items, PermissionAction.view,
            project=seed_project,
        )
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_default_allowed_matrix(db_session, seed_user, seed_project):
    from app.core.permissions import _default_allowed

    assert _default_allowed("owner", "settings", "administer") is True
    assert _default_allowed("admin", "settings", "administer") is False
    assert _default_allowed("admin", "work_items", "administer") is True
    assert _default_allowed("member", "work_items", "edit") is True
    assert _default_allowed("member", "settings", "view") is False
    assert _default_allowed("member", "approvals", "edit") is False
    assert _default_allowed("member", "work_items", "delete") is False
    assert _default_allowed("viewer", "work_items", "view") is True
    assert _default_allowed("viewer", "settings", "view") is False
