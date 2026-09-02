"""Work item ownership is a governance role: humans only."""
import uuid

import httpx
import pytest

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
async def test_create_with_agent_owner_rejected(db_session, app_client, seed_project):
    agent = _agent_row()
    db_session.add(agent)
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/work-items/",
            json={
                "title": "Owned by agent",
                "project_id": str(seed_project.id),
                "owner_id": str(agent.id),
            },
        )
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_create_with_human_owner_ok(db_session, app_client, seed_project, seed_user):
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/work-items/",
            json={
                "title": "Owned by human",
                "project_id": str(seed_project.id),
                "owner_id": str(seed_user.id),
            },
        )
    assert r.status_code == 201
    assert r.json()["owner_id"] == str(seed_user.id)


@pytest.mark.asyncio
async def test_update_owner_to_agent_rejected(db_session, app_client, seed_project, seed_user):
    agent = _agent_row()
    db_session.add(agent)
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/work-items/",
            json={"title": "T", "project_id": str(seed_project.id)},
        )
        item_id = r.json()["id"]
        r2 = await c.put(
            f"/api/v1/work-items/{item_id}", json={"owner_id": str(agent.id)}
        )
    assert r2.status_code == 400
