"""Extra coverage for app.watches.router: entity-type filter on /watches/my,
watcher listing, voter listing, and vote-removal 404."""

import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient


@pytest_asyncio.fixture(autouse=True)
async def entity_scope(monkeypatch, seed_project):
    async def resolve(*args, **kwargs):
        return seed_project.id

    monkeypatch.setattr("app.watches.router.resolve_entity_project_id", resolve)


@pytest_asyncio.fixture
async def client(app_client):
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.mark.asyncio
async def test_list_my_watches_filters_by_entity_type(client):
    work_item_id, issue_id = str(uuid.uuid4()), str(uuid.uuid4())
    await client.post(
        "/api/v1/watches", json={"entity_type": "work_item", "entity_id": work_item_id}
    )
    await client.post(
        "/api/v1/watches", json={"entity_type": "issue", "entity_id": issue_id}
    )

    filtered = await client.get("/api/v1/watches/my", params={"entity_type": "work_item"})
    assert filtered.status_code == 200
    watched = {item["entity_id"] for item in filtered.json()}
    assert watched == {work_item_id}


@pytest.mark.asyncio
async def test_list_watchers_returns_all_users(client):
    entity_id = str(uuid.uuid4())
    created = await client.post(
        "/api/v1/watches", json={"entity_type": "work_item", "entity_id": entity_id}
    )
    assert created.status_code == 201

    watchers = await client.get(f"/api/v1/watches/work_item/{entity_id}")
    assert watchers.status_code == 200
    body = watchers.json()
    assert len(body) == 1
    assert body[0]["entity_id"] == entity_id
    assert body[0]["user_name"] is not None


@pytest.mark.asyncio
async def test_list_voters_returns_all_users(client):
    entity_id = str(uuid.uuid4())
    created = await client.post(
        "/api/v1/votes", json={"entity_type": "work_item", "entity_id": entity_id}
    )
    assert created.status_code == 201

    voters = await client.get(f"/api/v1/votes/work_item/{entity_id}")
    assert voters.status_code == 200
    body = voters.json()
    assert len(body) == 1
    assert body[0]["entity_id"] == entity_id
    assert body[0]["user_name"] is not None


@pytest.mark.asyncio
async def test_remove_vote_without_vote_is_404(client):
    entity_id = str(uuid.uuid4())
    r = await client.delete(f"/api/v1/votes/work_item/{entity_id}")
    assert r.status_code == 404
    assert r.json()["detail"] == "未对此实体投票"
