"""Attachment API tests: upload, list, download, delete."""

import io
import uuid

import httpx
import pytest

from app.main import app
from app.models.user import UserRole


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_upload_attachment(db_session, app_client, seed_project):
    entity_id = str(seed_project.id)
    async with await _client(app_client) as c:
        files = {"file": ("test.txt", io.BytesIO(b"hello world"), "text/plain")}
        r = await c.post(
            "/api/v1/attachments/upload",
            files=files,
            data={"entity_type": "project", "entity_id": entity_id},
        )
        assert r.status_code == 201
        data = r.json()
        assert data["filename"] == "test.txt"
        assert data["entity_type"] == "project"
        assert data["content_type"] == "text/plain"
        assert data["file_size"] == 11


@pytest.mark.asyncio
async def test_list_attachments(db_session, app_client, seed_project):
    entity_id = str(seed_project.id)
    async with await _client(app_client) as c:
        # Upload two files
        for name in ["a.txt", "b.txt"]:
            files = {"file": (name, io.BytesIO(b"content"), "text/plain")}
            await c.post(
                "/api/v1/attachments/upload",
                files=files,
                data={"entity_type": "project", "entity_id": entity_id},
            )

        r = await c.get(
            f"/api/v1/attachments/?entity_type=project&entity_id={entity_id}"
        )
        assert r.status_code == 200
        assert len(r.json()) == 2


@pytest.mark.asyncio
async def test_download_attachment(db_session, app_client, seed_project):
    entity_id = str(seed_project.id)
    async with await _client(app_client) as c:
        files = {"file": ("dl.txt", io.BytesIO(b"download-me"), "text/plain")}
        r = await c.post(
            "/api/v1/attachments/upload",
            files=files,
            data={"entity_type": "project", "entity_id": entity_id},
        )
        att_id = r.json()["id"]

        r = await c.get(f"/api/v1/attachments/{att_id}/download")
        assert r.status_code == 200
        assert r.text == "download-me"


@pytest.mark.asyncio
async def test_delete_attachment(db_session, app_client, seed_project):
    entity_id = str(seed_project.id)
    async with await _client(app_client) as c:
        files = {"file": ("del.txt", io.BytesIO(b"to-delete"), "text/plain")}
        r = await c.post(
            "/api/v1/attachments/upload",
            files=files,
            data={"entity_type": "project", "entity_id": entity_id},
        )
        att_id = r.json()["id"]

        r = await c.delete(f"/api/v1/attachments/{att_id}")
        assert r.status_code == 204

        r = await c.get(f"/api/v1/attachments/{att_id}/download")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_upload_rejects_invalid_type(db_session, app_client, seed_project):
    entity_id = str(seed_project.id)
    async with await _client(app_client) as c:
        files = {"file": ("evil.exe", io.BytesIO(b"\x00"), "application/x-msdownload")}
        r = await c.post(
            "/api/v1/attachments/upload",
            files=files,
            data={"entity_type": "project", "entity_id": entity_id},
        )
        assert r.status_code == 400
        assert "不允许的文件类型" in r.json()["detail"]

@pytest.mark.asyncio
async def test_upload_sanitizes_filename_and_hides_storage_path(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/attachments/upload",
            files={"file": ("../../secret.txt", io.BytesIO(b"safe"), "text/plain")},
            data={"entity_type": "project", "entity_id": str(seed_project.id)},
        )
    assert r.status_code == 201, r.text
    assert r.json()["filename"] == "secret.txt"
    assert "storage_path" not in r.json()


@pytest.mark.asyncio
async def test_upload_rejects_path_like_entity_type(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/attachments/upload",
            files={"file": ("safe.txt", io.BytesIO(b"safe"), "text/plain")},
            data={"entity_type": "../../tmp", "entity_id": str(seed_project.id)},
        )
    assert r.status_code == 400
    assert r.json()["detail"] == "不支持的实体类型"

@pytest.mark.asyncio
async def test_non_member_cannot_list_project_attachments(db_session, app_client, seed_project):
    from app.core.deps import get_current_user
    from app.models.user import User

    outsider = User(username=f"outsider-{uuid.uuid4().hex[:8]}", email=f"{uuid.uuid4().hex[:8]}@test.invalid")
    db_session.add(outsider)
    await db_session.flush()
    app_client.dependency_overrides[get_current_user] = lambda: outsider
    async with await _client(app_client) as c:
        r = await c.get(
            "/api/v1/attachments/",
            params={"entity_type": "project", "entity_id": str(seed_project.id)},
        )
    assert r.status_code == 403
