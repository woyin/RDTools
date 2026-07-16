"""Authorization tests for comments, watches, votes, and search."""

import uuid

import httpx
import pytest

from app.core.deps import get_current_user
from app.models.user import User
from app.models.work_item import WorkItem


@pytest.mark.asyncio
async def test_non_member_cannot_access_project_comments_or_interactions(
    db_session, app_client, seed_project, seed_user
):
    item = WorkItem(
        project_id=seed_project.id,
        title="Private collaboration target",
        reporter_id=seed_user.id,
    )
    outsider = User(
        username=f"outsider-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@test.invalid",
    )
    db_session.add_all([item, outsider])
    await db_session.flush()
    app_client.dependency_overrides[get_current_user] = lambda: outsider

    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        responses = [
            await c.get(
                "/api/v1/comments/",
                params={"entity_type": "work_item", "entity_id": str(item.id)},
            ),
            await c.post(
                "/api/v1/comments/",
                params={"entity_type": "work_item", "entity_id": str(item.id)},
                json={"content": "unauthorized"},
            ),
            await c.post(
                "/api/v1/watches",
                json={"entity_type": "work_item", "entity_id": str(item.id)},
            ),
            await c.get(
                "/api/v1/votes/summary",
                params={"entity_type": "work_item", "entity_id": str(item.id)},
            ),
            await c.get(
                "/api/v1/search",
                params={"q": "Private", "project_id": str(seed_project.id)},
            ),
        ]

    assert {response.status_code for response in responses} == {403}


@pytest.mark.asyncio
async def test_search_requires_explicit_project_scope(db_session, app_client):
    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        full = await c.get("/api/v1/search", params={"q": "anything"})
        quick = await c.get("/api/v1/search/quick", params={"q": "anything"})
    assert full.status_code == 422
    assert quick.status_code == 422
