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
