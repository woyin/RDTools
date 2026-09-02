"""Actor foundation model tests: user kinds, run linkage, actor typing, ledger."""
import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User, UserKind


@pytest.mark.asyncio
async def test_user_kind_defaults_to_human(db_session: AsyncSession):
    user = User(
        username=f"u-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(user)
    await db_session.flush()

    assert user.user_kind == UserKind.human.value
    assert user.agent_name is None
    assert user.actor_type == "human"


@pytest.mark.asyncio
async def test_agent_user_row_has_agent_actor_type(db_session: AsyncSession):
    agent = User(
        username=f"agent-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@agents.rdtools.local",
        user_kind=UserKind.agent.value,
        agent_name="claude-code",
    )
    db_session.add(agent)
    await db_session.flush()

    assert agent.user_kind == UserKind.agent.value
    assert agent.agent_name == "claude-code"
    assert agent.actor_type == "agent"
