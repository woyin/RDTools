"""Tests for Watch and Vote functionality."""

import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.core.database import get_db
from app.core.deps import get_current_user
from app.main import app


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
class TestWatches:
    async def test_add_watch(self, client):
        entity_id = str(uuid.uuid4())
        res = await client.post("/api/v1/watches", json={"entity_type": "work_item", "entity_id": entity_id})
        assert res.status_code == 201
        assert res.json()["entity_type"] == "work_item"

    async def test_add_watch_duplicate(self, client):
        entity_id = str(uuid.uuid4())
        await client.post("/api/v1/watches", json={"entity_type": "work_item", "entity_id": entity_id})
        res = await client.post("/api/v1/watches", json={"entity_type": "work_item", "entity_id": entity_id})
        assert res.status_code == 409

    async def test_check_watch(self, client):
        entity_id = str(uuid.uuid4())
        res = await client.get("/api/v1/watches/check", params={"entity_type": "work_item", "entity_id": entity_id})
        assert res.json()["watching"] is False

        await client.post("/api/v1/watches", json={"entity_type": "work_item", "entity_id": entity_id})
        res = await client.get("/api/v1/watches/check", params={"entity_type": "work_item", "entity_id": entity_id})
        assert res.json()["watching"] is True

    async def test_watch_count(self, client):
        entity_id = str(uuid.uuid4())
        res = await client.get("/api/v1/watches/count", params={"entity_type": "work_item", "entity_id": entity_id})
        assert res.json()["count"] == 0

        await client.post("/api/v1/watches", json={"entity_type": "work_item", "entity_id": entity_id})
        res = await client.get("/api/v1/watches/count", params={"entity_type": "work_item", "entity_id": entity_id})
        assert res.json()["count"] == 1

    async def test_remove_watch(self, client):
        entity_id = str(uuid.uuid4())
        await client.post("/api/v1/watches", json={"entity_type": "work_item", "entity_id": entity_id})
        res = await client.delete(f"/api/v1/watches/work_item/{entity_id}")
        assert res.status_code == 204

    async def test_remove_watch_not_watching(self, client):
        entity_id = str(uuid.uuid4())
        res = await client.delete(f"/api/v1/watches/work_item/{entity_id}")
        assert res.status_code == 404

    async def test_list_my_watches(self, client):
        e1, e2 = str(uuid.uuid4()), str(uuid.uuid4())
        await client.post("/api/v1/watches", json={"entity_type": "work_item", "entity_id": e1})
        await client.post("/api/v1/watches", json={"entity_type": "issue", "entity_id": e2})
        res = await client.get("/api/v1/watches/my")
        assert len(res.json()) == 2


@pytest.mark.asyncio
class TestVotes:
    async def test_add_vote(self, client):
        entity_id = str(uuid.uuid4())
        res = await client.post("/api/v1/votes", json={"entity_type": "work_item", "entity_id": entity_id})
        assert res.status_code == 201

    async def test_vote_duplicate(self, client):
        entity_id = str(uuid.uuid4())
        await client.post("/api/v1/votes", json={"entity_type": "work_item", "entity_id": entity_id})
        res = await client.post("/api/v1/votes", json={"entity_type": "work_item", "entity_id": entity_id})
        assert res.status_code == 409

    async def test_vote_summary(self, client):
        entity_id = str(uuid.uuid4())
        res = await client.get("/api/v1/votes/summary", params={"entity_type": "work_item", "entity_id": entity_id})
        assert res.json()["vote_count"] == 0
        assert res.json()["voted_by_me"] is False

        await client.post("/api/v1/votes", json={"entity_type": "work_item", "entity_id": entity_id})
        res = await client.get("/api/v1/votes/summary", params={"entity_type": "work_item", "entity_id": entity_id})
        assert res.json()["vote_count"] == 1
        assert res.json()["voted_by_me"] is True

    async def test_remove_vote(self, client):
        entity_id = str(uuid.uuid4())
        await client.post("/api/v1/votes", json={"entity_type": "work_item", "entity_id": entity_id})
        res = await client.delete(f"/api/v1/votes/work_item/{entity_id}")
        assert res.status_code == 204
