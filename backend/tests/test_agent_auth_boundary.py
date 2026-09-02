"""Agent identity must never obtain an interactive session."""
import uuid

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.oauth_helpers import match_or_create_user
from app.models.audit_log import AuditLog
from app.models.user import User, UserKind


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


def _agent_row() -> User:
    return User(
        username=f"agent-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@agents.rdtools.local",
        user_kind=UserKind.agent.value,
        agent_name="claude-code",
    )


@pytest.mark.asyncio
async def test_agent_row_cannot_password_login_and_attempt_is_audited(
    db_session: AsyncSession, app_client
):
    agent = _agent_row()
    db_session.add(agent)
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/auth/login",
            json={"username": agent.username, "password": "whatever"},
        )
    assert r.status_code == 401

    entries = (
        (await db_session.execute(
            select(AuditLog).where(AuditLog.action == "auth.agent_login_blocked")
        ))
        .scalars()
        .all()
    )
    assert len(entries) == 1
    assert str(entries[0].user_id) == str(agent.id)


@pytest.mark.asyncio
async def test_oauth_match_rejects_agent_row(db_session: AsyncSession):
    agent = _agent_row()
    db_session.add(agent)
    await db_session.flush()

    with pytest.raises(Exception) as exc_info:  # noqa: B017 - HTTPException raised
        await match_or_create_user(
            db_session, email=agent.email, username="attacker", provider="github"
        )
    assert getattr(exc_info.value, "status_code", None) == 403


@pytest.mark.asyncio
async def test_oauth_match_still_creates_human_users(db_session: AsyncSession):
    email = f"{uuid.uuid4().hex[:8]}@example.test"
    user = await match_or_create_user(
        db_session, email=email, username="human_oauth", provider="github"
    )
    assert user.user_kind == UserKind.human.value
