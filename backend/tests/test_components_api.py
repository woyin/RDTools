"""Tests for Components API."""

import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models.component import Component
from app.models.user import User


@pytest_asyncio.fixture
async def client(app_client):
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.mark.asyncio
class TestComponents:
    async def test_create_component(self, client, seed_project, db_session):
        # Set user as admin for this project
        from app.models.team import ProjectMember
        user = (await db_session.execute(
            __import__('sqlalchemy').select(User).limit(1)
        )).scalar_one()
        member = ProjectMember(project_id=seed_project.id, user_id=user.id, role="admin")
        db_session.add(member)
        await db_session.flush()

        res = await client.post(
            f"/api/v1/components/projects/{seed_project.id}",
            json={"name": "Auth Module", "description": "Authentication"},
        )
        assert res.status_code == 201
        data = res.json()
        assert data["name"] == "Auth Module"

    async def test_list_components(self, client, seed_project, db_session):
        c1 = Component(project_id=seed_project.id, name="Module A")
        c2 = Component(project_id=seed_project.id, name="Module B")
        db_session.add_all([c1, c2])
        await db_session.flush()

        res = await client.get(f"/api/v1/components/projects/{seed_project.id}")
        assert len(res.json()) >= 2
