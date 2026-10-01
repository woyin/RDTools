"""Sprint item assignment must accept agent executors with membership checks."""
import uuid

import httpx
import pytest

from app.models.team import ProjectMember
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


async def _add_item(
    c: httpx.AsyncClient,
    sid: str,
    project_id: str,
    title: str,
    **extra,
) -> httpx.Response:
    """JR-M09: memberships require a real work item."""
    wi = await c.post(
        "/api/v1/work-items/", json={"title": title, "project_id": project_id}
    )
    assert wi.status_code == 201, wi.text
    return await c.post(
        f"/api/v1/sprints/{sid}/items",
        json={"work_item_id": wi.json()["id"], **extra},
    )


async def _make_sprint(c: httpx.AsyncClient, project_id: str) -> str:
    r = await c.post(
        "/api/v1/sprints/", json={"project_id": project_id, "name": "Agent sprint"}
    )
    assert r.status_code == 201
    return r.json()["id"]


@pytest.mark.asyncio
async def test_agent_project_member_can_be_assigned(db_session, app_client, seed_project):
    agent = _agent_row()
    db_session.add(agent)
    await db_session.flush()
    db_session.add(ProjectMember(project_id=seed_project.id, user_id=agent.id))
    await db_session.flush()

    async with await _client(app_client) as c:
        sid = await _make_sprint(c, str(seed_project.id))
        r = await _add_item(
            c, sid, str(seed_project.id), "Agent task", assignee_id=str(agent.id)
        )
    assert r.status_code == 201, r.text
    assert r.json()["assignee_id"] == str(agent.id)


@pytest.mark.asyncio
async def test_non_member_agent_assignment_rejected(db_session, app_client, seed_project):
    agent = _agent_row()
    db_session.add(agent)
    await db_session.flush()

    async with await _client(app_client) as c:
        sid = await _make_sprint(c, str(seed_project.id))
        r = await _add_item(
            c, sid, str(seed_project.id), "Agent task", assignee_id=str(agent.id)
        )
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_assignee_update_validates_agent_membership(db_session, app_client, seed_project):
    agent = _agent_row()
    db_session.add(agent)
    await db_session.flush()

    async with await _client(app_client) as c:
        sid = await _make_sprint(c, str(seed_project.id))
        r = await _add_item(c, sid, str(seed_project.id), "T")
        assert r.status_code == 201, r.text
        item_id = r.json()["id"]
        r2 = await c.put(
            f"/api/v1/sprints/{sid}/items/{item_id}",
            json={"assignee_id": str(agent.id)},
        )
    assert r2.status_code == 422


@pytest.mark.asyncio
async def test_human_assignee_behaviour_unchanged(db_session, app_client, seed_project, seed_user):
    async with await _client(app_client) as c:
        sid = await _make_sprint(c, str(seed_project.id))
        r = await _add_item(
            c, sid, str(seed_project.id), "Human task", assignee_id=str(seed_user.id)
        )
    assert r.status_code == 201, r.text
