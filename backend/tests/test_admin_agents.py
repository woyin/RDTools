"""Managed agent identity provisioning tests (T01)."""

import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin_users.agents import create_agent_identity, deactivate_agent_identity
from app.models.api_key import ApiKey
from app.models.project import Project
from app.models.team import ProjectMember
from app.models.user import User, UserRole


async def _admin(db: AsyncSession) -> User:
    admin = User(
        username=f"admin-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
        role=UserRole.admin.value,
    )
    db.add(admin)
    await db.flush()
    return admin


async def _member(db: AsyncSession) -> User:
    member = User(
        username=f"member-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db.add(member)
    await db.flush()
    return member


@pytest.mark.asyncio
async def test_provision_creates_agent_membership_and_scoped_key(db_session, seed_project):
    admin = await _admin(db_session)
    agent, raw_key = await create_agent_identity(
        db_session,
        admin=admin,
        username="ci-bot",
        agent_name="ci-bot-1",
        full_name=None,
        project_ids=[seed_project.id],
        tool_scopes=["tools:read"],
    )
    await db_session.commit()

    assert agent.user_kind == "agent"
    assert agent.agent_name == "ci-bot-1"
    assert agent.hashed_password is None  # no interactive credential
    member_row = (
        await db_session.execute(
            select(ProjectMember).where(ProjectMember.user_id == agent.id)
        )
    ).scalar_one()
    assert member_row.project_id == seed_project.id

    key = (
        await db_session.execute(select(ApiKey).where(ApiKey.user_id == agent.id))
    ).scalar_one()
    assert key.is_active is True
    import json as _json

    assert _json.loads(key.scope_projects) == [str(seed_project.id)]
    # The raw key is returned exactly once to the operator.
    assert raw_key.startswith("rdtools_sk_")


@pytest.mark.asyncio
async def test_regular_user_cannot_provision_privileged_agent(db_session, seed_user):
    member = await _member(db_session)

    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        await create_agent_identity(
            db_session,
            admin=member,
            username="rogue-bot",
            agent_name="rogue",
            full_name=None,
            project_ids=[],
            tool_scopes=[],
        )
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_duplicate_agent_name_rejected(db_session, seed_project):
    admin = await _admin(db_session)
    await create_agent_identity(
        db_session,
        admin=admin,
        username="dup-bot",
        agent_name="dup-name",
        full_name=None,
        project_ids=[seed_project.id],
        tool_scopes=[],
    )
    with pytest.raises(HTTPException) as exc:
        await create_agent_identity(
            db_session,
            admin=admin,
            username="dup-bot-2",
            agent_name="dup-name",
            full_name=None,
            project_ids=[],
            tool_scopes=[],
        )
    assert exc.value.status_code == 409


@pytest.mark.asyncio
async def test_unknown_project_in_scope_rejected(db_session):
    admin = await _admin(db_session)
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        await create_agent_identity(
            db_session,
            admin=admin,
            username="lost-bot",
            agent_name="lost",
            full_name=None,
            project_ids=[uuid.uuid4()],
            tool_scopes=[],
        )
    assert exc.value.status_code == 422


@pytest.mark.asyncio
async def test_deactivation_revokes_identity_and_keys(db_session, seed_project):
    admin = await _admin(db_session)
    agent, raw_key = await create_agent_identity(
        db_session,
        admin=admin,
        username="short-lived",
        agent_name="short-lived-1",
        full_name=None,
        project_ids=[seed_project.id],
        tool_scopes=["tools:read"],
    )
    await db_session.commit()

    retired = await deactivate_agent_identity(db_session, admin=admin, agent_id=agent.id)
    await db_session.commit()
    assert retired.is_active is False

    key = (
        await db_session.execute(select(ApiKey).where(ApiKey.user_id == agent.id))
    ).scalar_one()
    assert key.is_active is False

    # Revoked identity + key cannot authenticate for new operations.
    from mcp_server.auth import authenticate_request

    user, scopes = await authenticate_request(db_session, raw_key)
    assert user is None
    assert scopes is None


@pytest.mark.asyncio
async def test_audit_never_contains_the_raw_key(db_session, seed_project):
    from app.models.audit_log import AuditLog

    admin = await _admin(db_session)
    _, raw_key = await create_agent_identity(
        db_session,
        admin=admin,
        username="audited-bot",
        agent_name="audited-1",
        full_name=None,
        project_ids=[seed_project.id],
        tool_scopes=[],
    )
    await db_session.commit()

    entries = (
        await db_session.execute(
            select(AuditLog).where(AuditLog.action == "admin.agent.create")
        )
    ).scalars().all()
    assert len(entries) == 1
    assert raw_key not in (entries[0].changes or "")
    # The key prefix is recorded instead for correlation.
    import json as _json

    assert "key_prefix" in _json.loads(entries[0].changes)
