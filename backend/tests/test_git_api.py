"""Tests for Git (raw) API — repository CRUD only (no clone operations)."""

import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models.repository import Repository
from app.models.team import ProjectMember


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
async def seed_repo(db_session, admin_setup):
    repo = Repository(
        project_id=admin_setup.id,
        name="test-repo",
        url="https://github.com/test/repo.git",
        description="Test repository",
        default_branch="main",
    )
    db_session.add(repo)
    await db_session.flush()
    await db_session.refresh(repo)
    return repo


@pytest.mark.asyncio
class TestGitRepositoryCRUD:
    async def test_create_repository(self, client, admin_setup):
        res = await client.post("/api/v1/repos/", json={
            "project_id": str(admin_setup.id),
            "name": "my-repo",
            "url": "https://github.com/org/repo.git",
            "description": "My repository",
        })
        assert res.status_code == 201
        data = res.json()
        assert data["name"] == "my-repo"

    async def test_list_repositories(self, client, admin_setup, seed_repo):
        res = await client.get("/api/v1/repos/", params={"project_id": str(admin_setup.id)})
        assert res.status_code == 200
        data = res.json()
        assert len(data) >= 1

    async def test_get_repository(self, client, seed_repo):
        res = await client.get(f"/api/v1/repos/{seed_repo.id}")
        assert res.status_code == 200
        assert res.json()["name"] == "test-repo"

    async def test_get_repository_not_found(self, client):
        fake_id = str(uuid.uuid4())
        res = await client.get(f"/api/v1/repos/{fake_id}")
        assert res.status_code == 404

    async def test_update_repository(self, client, seed_repo):
        res = await client.put(f"/api/v1/repos/{seed_repo.id}", json={
            "name": "renamed-repo",
            "description": "Updated description",
        })
        assert res.status_code == 200
        assert res.json()["name"] == "renamed-repo"

    async def test_delete_repository(self, client, admin_setup, db_session):
        repo = Repository(
            project_id=admin_setup.id, name="to-delete",
            url="https://github.com/test/del.git",
        )
        db_session.add(repo)
        await db_session.flush()
        await db_session.refresh(repo)

        res = await client.delete(f"/api/v1/repos/{repo.id}")
        assert res.status_code == 204

    async def test_list_repos_empty(self, client, admin_setup):
        res = await client.get("/api/v1/repos/", params={"project_id": str(admin_setup.id)})
        assert res.status_code == 200
        assert isinstance(res.json(), list)

    async def test_create_repo_minimal(self, client, admin_setup):
        res = await client.post("/api/v1/repos/", json={
            "project_id": str(admin_setup.id),
            "name": "minimal-repo",
            "url": "https://git.example.com/repo.git",
        })
        assert res.status_code == 201
