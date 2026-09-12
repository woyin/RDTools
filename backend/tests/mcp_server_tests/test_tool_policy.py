"""Tests for MCP tool authorization policies (A16)."""

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.project import Project
from app.models.team import ProjectMember
from app.models.user import User, UserRole
from app.models.work_item import WorkItem
from mcp_server.tool_policy import (
    ToolPolicy,
    authorize_tool_call,
    register_policy,
)


async def _world(db: AsyncSession, *, admin: bool = False):
    owner = User(
        username=f"pol-owner-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    caller = User(
        username=f"pol-caller-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
        role=UserRole.admin.value if admin else UserRole.developer.value,
    )
    db.add_all([owner, caller])
    await db.flush()
    project = Project(
        name=f"Pol-{uuid.uuid4().hex[:6]}",
        key=f"L{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
    )
    db.add(project)
    await db.flush()
    db.add(ProjectMember(project_id=project.id, user_id=caller.id))
    await db.flush()
    item = WorkItem(
        title="policy item", project_id=project.id, reporter_id=owner.id
    )
    db.add(item)
    await db.flush()
    return owner, caller, project, item


def _setup_policies() -> None:
    register_policy(
        "create_widget",
        ToolPolicy(
            resource="work_items",
            action="create",
            project_source="argument",
        ),
    )
    register_policy(
        "read_widget",
        ToolPolicy(
            resource="work_items",
            action="view",
            project_source="object",
            model=WorkItem,
            object_id_argument="item_id",
        ),
    )
    register_policy(
        "list_widgets",
        ToolPolicy(
            resource="work_items",
            action="view",
            collection=True,
        ),
    )


@pytest.mark.asyncio
async def test_unknown_policy_denied(db_session, seed_user):
    verdict = await authorize_tool_call(db_session, seed_user, "never_registered", {})
    assert verdict.allowed is False
    assert "未登记授权策略" in verdict.error


@pytest.mark.asyncio
async def test_argument_project_checked_against_membership_and_scope(
    db_session, seed_user
):
    _setup_policies()
    owner, caller, project, _ = await _world(db_session)

    allowed = await authorize_tool_call(
        db_session, caller, "create_widget", {"project_id": str(project.id)}
    )
    assert allowed.allowed is True

    # A non-member caller is denied by project permission.
    outsider = User(
        username=f"pol-out-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(outsider)
    await db_session.flush()
    denied = await authorize_tool_call(
        db_session, outsider, "create_widget", {"project_id": str(project.id)}
    )
    assert denied.allowed is False
    assert denied.error is not None


@pytest.mark.asyncio
async def test_object_project_resolved_from_stored_record(db_session, seed_user):
    _setup_policies()
    owner, caller, project, item = await _world(db_session)

    # The stored record's project wins: caller is a member, allowed.
    verdict = await authorize_tool_call(
        db_session, caller, "read_widget", {"item_id": str(item.id)}
    )
    assert verdict.allowed is True

    # Declared project contradicting the object's project is denied.
    other = Project(
        name=f"Other-{uuid.uuid4().hex[:6]}",
        key=f"O{uuid.uuid4().hex[:6].upper()}",
        owner_id=caller.id,
    )
    db_session.add(other)
    await db_session.flush()
    mismatch = await authorize_tool_call(
        db_session,
        caller,
        "read_widget",
        {"item_id": str(item.id), "project_id": str(other.id)},
    )
    assert mismatch.allowed is False
    assert "不一致" in mismatch.error

    # Missing object is denied without leaking project details.
    missing = await authorize_tool_call(
        db_session, caller, "read_widget", {"item_id": str(uuid.uuid4())}
    )
    assert missing.allowed is False
    assert "不存在" in missing.error


@pytest.mark.asyncio
async def test_collection_verdict_carries_scope_filter(db_session, seed_user):
    from app.core.execution_context import ExecutionContext
    from app.core.execution_context import set_execution_context

    _setup_policies()
    owner, caller, project, _ = await _world(db_session)

    # Unrestricted: no filter injected (membership still applies in query).
    verdict = await authorize_tool_call(db_session, caller, "list_widgets", {})
    assert verdict.allowed is True
    assert verdict.authorized_project_ids is None

    foreign_project = Project(
        name=f"Far-{uuid.uuid4().hex[:6]}",
        key=f"F{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
    )
    db_session.add(foreign_project)
    await db_session.flush()
    db_session.add(ProjectMember(project_id=foreign_project.id, user_id=caller.id))
    token = set_execution_context(
        ExecutionContext.from_authentication(
            caller,
            entrypoint="mcp",
            scopes={"projects": [str(project.id)], "entities": []},
        )
    )
    try:
        scoped = await authorize_tool_call(db_session, caller, "list_widgets", {})
    finally:
        from app.core.execution_context import reset_execution_context
        reset_execution_context(token)

    # The authorized set is the scope intersection, resolved BEFORE querying.
    assert scoped.allowed is True
    assert scoped.authorized_project_ids == frozenset({str(project.id)})


@pytest.mark.asyncio
async def test_object_outside_scope_denied_even_for_member(db_session, seed_user):
    from app.core.execution_context import ExecutionContext
    from app.core.execution_context import (
        reset_execution_context,
        set_execution_context,
    )

    _setup_policies()
    owner, caller, project, item = await _world(db_session)
    token = set_execution_context(
        ExecutionContext.from_authentication(
            caller,
            entrypoint="mcp",
            scopes={"projects": ["not-this-project"], "entities": []},
        )
    )
    try:
        verdict = await authorize_tool_call(
            db_session, caller, "read_widget", {"item_id": str(item.id)}
        )
    finally:
        reset_execution_context(token)
    assert verdict.allowed is False
    assert "scope" in verdict.error
