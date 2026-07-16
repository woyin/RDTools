"""Tests for Global Search API."""

import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models.work_item import WorkItem


@pytest_asyncio.fixture
async def client(app_client, seed_project):
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://test", params={"project_id": str(seed_project.id)}) as c:
        yield c


@pytest_asyncio.fixture
async def seed_work_items(db_session, seed_project):
    items = [
        WorkItem(id=uuid.uuid4(), project_id=seed_project.id, title="Login bug fix",
                 description="Fix the login timeout issue", type="bug", status="in_progress"),
        WorkItem(id=uuid.uuid4(), project_id=seed_project.id, title="Add search feature",
                 description="Implement full-text search across all entities", type="requirement"),
        WorkItem(id=uuid.uuid4(), project_id=seed_project.id, title="Performance optimization",
                 description="Optimize database queries for better performance", type="task"),
    ]
    for item in items:
        db_session.add(item)
    await db_session.flush()
    return items


@pytest.mark.asyncio
class TestGlobalSearch:
    async def test_search_by_title(self, client, seed_work_items):
        res = await client.get("/api/v1/search", params={"q": "Login"})
        assert res.status_code == 200
        data = res.json()
        assert data["total"] >= 1
        assert any("Login" in r["title"] for r in data["results"])

    async def test_search_by_description(self, client, seed_work_items):
        res = await client.get("/api/v1/search", params={"q": "full-text"})
        assert res.status_code == 200
        assert res.json()["total"] >= 1

    async def test_search_no_results(self, client, seed_work_items):
        res = await client.get("/api/v1/search", params={"q": "nonexistent12345"})
        assert res.status_code == 200
        assert res.json()["total"] == 0

    async def test_search_with_entity_filter(self, client, seed_work_items):
        res = await client.get("/api/v1/search", params={"q": "search", "entity_types": "work_item"})
        assert res.status_code == 200
        for r in res.json()["results"]:
            assert r["entity_type"] == "work_item"

    async def test_quick_search(self, client, seed_work_items):
        res = await client.get("/api/v1/search/quick", params={"q": "Login"})
        assert res.status_code == 200
        assert isinstance(res.json(), list)

    async def test_search_empty_query_rejected(self, client):
        res = await client.get("/api/v1/search", params={"q": ""})
        assert res.status_code == 422

    async def test_search_case_insensitive(self, client, seed_work_items):
        res1 = await client.get("/api/v1/search", params={"q": "login"})
        res2 = await client.get("/api/v1/search", params={"q": "LOGIN"})
        assert res1.json()["total"] == res2.json()["total"]
