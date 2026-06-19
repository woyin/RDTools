"""Tests for Version Management API."""

import uuid
from datetime import date

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models.team import ProjectMember
from app.models.version import ProjectVersion, VersionStatus, WorkItemVersion
from app.models.work_item import WorkItem, WorkItemStatus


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
async def seed_version(db_session, admin_setup):
    v = ProjectVersion(
        project_id=admin_setup.id,
        name="v1.0.0",
        description="First release",
        status=VersionStatus.unreleased.value,
    )
    db_session.add(v)
    await db_session.flush()
    await db_session.refresh(v)
    return v


@pytest_asyncio.fixture
async def seed_released_version(db_session, admin_setup):
    v = ProjectVersion(
        project_id=admin_setup.id,
        name="v0.9.0",
        description="Beta release",
        status=VersionStatus.released.value,
        release_date=date(2026, 1, 15),
    )
    db_session.add(v)
    await db_session.flush()
    await db_session.refresh(v)
    return v


@pytest_asyncio.fixture
async def seed_work_items(db_session, admin_setup):
    items = [
        WorkItem(id=uuid.uuid4(), project_id=admin_setup.id, title="Feature A",
                 type="requirement", status="done"),
        WorkItem(id=uuid.uuid4(), project_id=admin_setup.id, title="Bug fix B",
                 type="bug", status="needs_validation"),
    ]
    for item in items:
        db_session.add(item)
    await db_session.flush()
    return items


@pytest.mark.asyncio
class TestVersionCRUD:
    async def test_create_version(self, client, admin_setup):
        res = await client.post(
            f"/api/v1/versions/projects/{admin_setup.id}",
            json={"name": "v2.0.0", "description": "Next major release"},
        )
        assert res.status_code == 201
        data = res.json()
        assert data["name"] == "v2.0.0"
        assert data["status"] == "unreleased"

    async def test_create_version_with_date(self, client, admin_setup):
        res = await client.post(
            f"/api/v1/versions/projects/{admin_setup.id}",
            json={"name": "v3.0.0", "release_date": "2026-12-01"},
        )
        assert res.status_code == 201
        assert res.json()["release_date"] == "2026-12-01"

    async def test_list_versions(self, client, admin_setup, seed_version, seed_released_version):
        res = await client.get(f"/api/v1/versions/projects/{admin_setup.id}")
        assert res.status_code == 200
        data = res.json()
        assert len(data) >= 2

    async def test_list_versions_filter_by_status(self, client, admin_setup, seed_version, seed_released_version):
        res = await client.get(
            f"/api/v1/versions/projects/{admin_setup.id}",
            params={"status_filter": "released"},
        )
        assert res.status_code == 200
        data = res.json()
        assert all(v["status"] == "released" for v in data)

    async def test_list_versions_empty(self, client, admin_setup):
        res = await client.get(f"/api/v1/versions/projects/{admin_setup.id}")
        assert res.status_code == 200
        assert isinstance(res.json(), list)

    async def test_get_version(self, client, seed_version):
        res = await client.get(f"/api/v1/versions/{seed_version.id}")
        assert res.status_code == 200
        assert res.json()["name"] == "v1.0.0"

    async def test_get_version_not_found(self, client):
        fake_id = str(uuid.uuid4())
        res = await client.get(f"/api/v1/versions/{fake_id}")
        assert res.status_code == 404

    async def test_update_version(self, client, seed_version):
        res = await client.put(
            f"/api/v1/versions/{seed_version.id}",
            json={"name": "v1.0.1", "description": "Patch release"},
        )
        assert res.status_code == 200
        assert res.json()["name"] == "v1.0.1"
        assert res.json()["description"] == "Patch release"

    async def test_update_version_partial(self, client, seed_version):
        res = await client.put(
            f"/api/v1/versions/{seed_version.id}",
            json={"description": "Only desc updated"},
        )
        assert res.status_code == 200
        assert res.json()["description"] == "Only desc updated"
        assert res.json()["name"] == "v1.0.0"  # unchanged

    async def test_delete_version(self, client, admin_setup, db_session):
        v = ProjectVersion(project_id=admin_setup.id, name="v-delete")
        db_session.add(v)
        await db_session.flush()
        await db_session.refresh(v)

        res = await client.delete(f"/api/v1/versions/{v.id}")
        assert res.status_code == 204

    async def test_delete_nonexistent_version(self, client):
        fake_id = str(uuid.uuid4())
        res = await client.delete(f"/api/v1/versions/{fake_id}")
        assert res.status_code == 404

    async def test_duplicate_name_rejected(self, client, admin_setup, seed_version):
        res = await client.post(
            f"/api/v1/versions/projects/{admin_setup.id}",
            json={"name": "v1.0.0"},
        )
        assert res.status_code in (409, 500)


@pytest.mark.asyncio
class TestVersionRelease:
    async def test_release_version(self, client, seed_version):
        res = await client.post(
            f"/api/v1/versions/{seed_version.id}/release",
            json={"auto_close_work_items": False},
        )
        assert res.status_code == 200
        assert res.json()["status"] == "released"
        assert res.json()["release_date"] is not None

    async def test_release_version_auto_close(self, client, seed_version, seed_work_items, db_session):
        # Link work items as fix versions
        for wi in seed_work_items:
            link = WorkItemVersion(
                work_item_id=wi.id, version_id=seed_version.id, version_type="fix"
            )
            db_session.add(link)
        await db_session.flush()

        res = await client.post(
            f"/api/v1/versions/{seed_version.id}/release",
            json={"auto_close_work_items": True},
        )
        assert res.status_code == 200
        assert res.json()["status"] == "released"

    async def test_release_nonexistent_version(self, client):
        fake_id = str(uuid.uuid4())
        res = await client.post(f"/api/v1/versions/{fake_id}/release", json={})
        assert res.status_code == 404


@pytest.mark.asyncio
class TestWorkItemVersionLinkage:
    async def test_add_fix_version(self, client, seed_work_items, seed_version):
        wi = seed_work_items[0]
        res = await client.post(
            f"/api/v1/versions/work-items/{wi.id}",
            json={"version_id": str(seed_version.id), "version_type": "fix"},
        )
        assert res.status_code == 201
        assert res.json()["version_name"] == "v1.0.0"
        assert res.json()["version_type"] == "fix"

    async def test_add_affects_version(self, client, seed_work_items, seed_version):
        wi = seed_work_items[0]
        res = await client.post(
            f"/api/v1/versions/work-items/{wi.id}",
            json={"version_id": str(seed_version.id), "version_type": "affects"},
        )
        assert res.status_code == 201
        assert res.json()["version_type"] == "affects"

    async def test_add_both_affects_and_fix(self, client, seed_work_items, seed_version):
        wi = seed_work_items[0]
        r1 = await client.post(
            f"/api/v1/versions/work-items/{wi.id}",
            json={"version_id": str(seed_version.id), "version_type": "fix"},
        )
        r2 = await client.post(
            f"/api/v1/versions/work-items/{wi.id}",
            json={"version_id": str(seed_version.id), "version_type": "affects"},
        )
        assert r1.status_code == 201
        assert r2.status_code == 201

    async def test_duplicate_linkage_rejected(self, client, seed_work_items, seed_version):
        wi = seed_work_items[0]
        await client.post(
            f"/api/v1/versions/work-items/{wi.id}",
            json={"version_id": str(seed_version.id), "version_type": "fix"},
        )
        res = await client.post(
            f"/api/v1/versions/work-items/{wi.id}",
            json={"version_id": str(seed_version.id), "version_type": "fix"},
        )
        assert res.status_code == 409

    async def test_invalid_version_type(self, client, seed_work_items, seed_version):
        wi = seed_work_items[0]
        res = await client.post(
            f"/api/v1/versions/work-items/{wi.id}",
            json={"version_id": str(seed_version.id), "version_type": "invalid"},
        )
        assert res.status_code == 400

    async def test_list_work_item_versions(self, client, seed_work_items, seed_version, db_session):
        wi = seed_work_items[0]
        link = WorkItemVersion(
            work_item_id=wi.id, version_id=seed_version.id, version_type="fix"
        )
        db_session.add(link)
        await db_session.flush()

        res = await client.get(f"/api/v1/versions/work-items/{wi.id}")
        assert res.status_code == 200
        data = res.json()
        assert len(data) >= 1
        assert data[0]["version_name"] == "v1.0.0"

    async def test_remove_work_item_version(self, client, seed_work_items, seed_version, db_session):
        wi = seed_work_items[0]
        link = WorkItemVersion(
            work_item_id=wi.id, version_id=seed_version.id, version_type="fix"
        )
        db_session.add(link)
        await db_session.flush()
        await db_session.refresh(link)

        res = await client.delete(f"/api/v1/versions/work-items/{wi.id}/{link.id}")
        assert res.status_code == 204

    async def test_remove_nonexistent_link(self, client, seed_work_items):
        wi = seed_work_items[0]
        fake_id = str(uuid.uuid4())
        res = await client.delete(f"/api/v1/versions/work-items/{wi.id}/{fake_id}")
        assert res.status_code == 404

    async def test_add_nonexistent_version(self, client, seed_work_items):
        wi = seed_work_items[0]
        fake_id = str(uuid.uuid4())
        res = await client.post(
            f"/api/v1/versions/work-items/{wi.id}",
            json={"version_id": fake_id, "version_type": "fix"},
        )
        assert res.status_code == 404


@pytest.mark.asyncio
class TestVersionReport:
    async def test_version_report(self, client, admin_setup, seed_version, seed_work_items, db_session):
        wi = seed_work_items[0]
        link = WorkItemVersion(
            work_item_id=wi.id, version_id=seed_version.id, version_type="fix"
        )
        db_session.add(link)
        await db_session.flush()

        res = await client.get(f"/api/v1/versions/projects/{admin_setup.id}/report")
        assert res.status_code == 200
        data = res.json()
        assert len(data) >= 1
        v_report = data[0]
        assert "version_name" in v_report
        assert "total_fix_items" in v_report
        assert "completion_pct" in v_report

    async def test_version_report_empty(self, client, admin_setup):
        res = await client.get(f"/api/v1/versions/projects/{admin_setup.id}/report")
        assert res.status_code == 200
        assert isinstance(res.json(), list)

    async def test_version_counts_in_listing(self, client, admin_setup, seed_version, seed_work_items, db_session):
        wi = seed_work_items[0]
        link = WorkItemVersion(
            work_item_id=wi.id, version_id=seed_version.id, version_type="fix"
        )
        db_session.add(link)
        await db_session.flush()

        res = await client.get(f"/api/v1/versions/projects/{admin_setup.id}")
        data = res.json()
        v1 = next(v for v in data if v["name"] == "v1.0.0")
        assert v1["fix_count"] >= 1
