"""Tests for Traceability API."""

import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models.requirement import Requirement
from app.models.team import ProjectMember
from app.models.test_case import TestCase


@pytest_asyncio.fixture
async def client(app_client):
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
async def admin_setup(db_session, seed_user, seed_project):
    member = ProjectMember(project_id=seed_project.id, user_id=seed_user.id, role="admin")
    db_session.add(member)
    await db_session.flush()
    return seed_project


@pytest_asyncio.fixture
async def seed_requirements(db_session, admin_setup, seed_user):
    reqs = [
        Requirement(
            id=uuid.uuid4(), project_id=admin_setup.id,
            title="User login", description="Users can log in with email",
            status="approved", priority="high", reporter_id=seed_user.id,
        ),
        Requirement(
            id=uuid.uuid4(), project_id=admin_setup.id,
            title="Data export", description="Export data as CSV",
            status="draft", priority="medium", reporter_id=seed_user.id,
        ),
    ]
    for r in reqs:
        db_session.add(r)
    await db_session.flush()
    return reqs


@pytest_asyncio.fixture
async def seed_test_cases(db_session, seed_requirements, admin_setup):
    req = seed_requirements[0]
    tc = TestCase(
        id=uuid.uuid4(), project_id=admin_setup.id,
        requirement_id=req.id, title="Test login flow",
        description="Verify login works", status="draft",
        
    )
    db_session.add(tc)
    await db_session.flush()
    return [tc]


@pytest.mark.asyncio
class TestTraceability:
    async def test_requirements_traceability(self, client, admin_setup, seed_requirements):
        res = await client.get(
            f"/api/v1/traceability/projects/{admin_setup.id}/requirements",
        )
        assert res.status_code == 200
        data = res.json()
        assert "requirements" in data
        assert len(data["requirements"]) >= 1

    async def test_requirements_traceability_with_test_coverage(
        self, client, admin_setup, seed_requirements, seed_test_cases
    ):
        res = await client.get(
            f"/api/v1/traceability/projects/{admin_setup.id}/requirements",
        )
        assert res.status_code == 200
        data = res.json()
        assert len(data) >= 1

    async def test_requirements_traceability_empty(self, client, admin_setup):
        res = await client.get(
            f"/api/v1/traceability/projects/{admin_setup.id}/requirements",
        )
        assert res.status_code == 200
        data = res.json()
        assert "requirements" in data
