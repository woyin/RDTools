"""Tests for Events API."""

import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.main import app


@pytest_asyncio.fixture
async def client(app_client):
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.mark.asyncio
class TestEvents:
    async def test_recent_events(self, client, seed_project):
        res = await client.get(
            f"/api/v1/events/projects/{seed_project.id}/recent",
            params={"limit": 10},
        )
        assert res.status_code == 200
        data = res.json()
        assert isinstance(data, list)

    async def test_recent_events_empty(self, client, seed_project):
        res = await client.get(
            f"/api/v1/events/projects/{seed_project.id}/recent",
        )
        assert res.status_code == 200
        assert isinstance(res.json(), list)
