"""Extra attachment tests: empty filename, missing file download, delete guards, storage service."""

import io
import uuid

import httpx
import pytest

import app.attachments.service as storage_module
from app.attachments.service import MAX_FILE_SIZE, StorageService
from app.core.deps import get_current_user
from app.models.team import MemberRole, ProjectMember
from app.models.user import User


def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_upload_empty_filename_rejected(db_session, app_client, seed_project, monkeypatch, tmp_path):
    monkeypatch.setattr(storage_module, "UPLOAD_DIR", tmp_path)
    boundary = "----extra-test-boundary"
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename=""\r\n'
        "Content-Type: text/plain\r\n\r\n"
        "data\r\n"
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="entity_type"\r\n\r\n'
        "project\r\n"
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="entity_id"\r\n\r\n'
        f"{seed_project.id}\r\n"
        f"--{boundary}--\r\n"
    ).encode()
    async with _client(app_client) as c:
        r = await c.post(
            "/api/v1/attachments/upload",
            content=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        assert r.status_code == 400, r.text
        assert r.json()["detail"] == "文件名不能为空"


@pytest.mark.asyncio
async def test_download_missing_file_on_disk_returns_404(db_session, app_client, seed_project, monkeypatch, tmp_path):
    monkeypatch.setattr(storage_module, "UPLOAD_DIR", tmp_path)
    async with _client(app_client) as c:
        r = await c.post(
            "/api/v1/attachments/upload",
            files={"file": ("gone.txt", io.BytesIO(b"bye"), "text/plain")},
            data={"entity_type": "project", "entity_id": str(seed_project.id)},
        )
        assert r.status_code == 201, r.text
        att_id = r.json()["id"]

        # Remove the stored file behind the API's back
        stored = list(tmp_path.rglob("*"))
        files = [p for p in stored if p.is_file()]
        assert files
        files[0].unlink()

        r = await c.get(f"/api/v1/attachments/{att_id}/download")
        assert r.status_code == 404
        assert r.json()["detail"] == "文件不存在"


@pytest.mark.asyncio
async def test_delete_attachment_404(db_session, app_client, seed_project, monkeypatch, tmp_path):
    monkeypatch.setattr(storage_module, "UPLOAD_DIR", tmp_path)
    async with _client(app_client) as c:
        r = await c.delete(f"/api/v1/attachments/{uuid.uuid4()}")
        assert r.status_code == 404
        assert r.json()["detail"] == "附件不存在"


@pytest.mark.asyncio
async def test_delete_attachment_of_other_user_forbidden(db_session, app_client, seed_project, monkeypatch, tmp_path):
    monkeypatch.setattr(storage_module, "UPLOAD_DIR", tmp_path)
    async with _client(app_client) as c:
        r = await c.post(
            "/api/v1/attachments/upload",
            files={"file": ("mine.txt", io.BytesIO(b"mine"), "text/plain")},
            data={"entity_type": "project", "entity_id": str(seed_project.id)},
        )
        assert r.status_code == 201, r.text
        att_id = r.json()["id"]

    # Second user is a project admin (may delete per role matrix) but not the uploader
    other = User(
        username=f"other-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(other)
    await db_session.flush()
    db_session.add(
        ProjectMember(
            project_id=seed_project.id,
            user_id=other.id,
            role=MemberRole.admin.value,
        )
    )
    await db_session.flush()

    app_client.dependency_overrides[get_current_user] = lambda: other
    async with _client(app_client) as c:
        r = await c.delete(f"/api/v1/attachments/{att_id}")
        assert r.status_code == 403
        assert r.json()["detail"] == "只能删除自己上传的附件"


def test_entity_dir_rejects_invalid_entity_type():
    with pytest.raises(ValueError, match="无效的实体类型"):
        StorageService._entity_dir("bad type", uuid.uuid4())
    with pytest.raises(ValueError, match="无效的实体类型"):
        StorageService._entity_dir("", uuid.uuid4())


def test_validate_file_size_limit():
    StorageService.validate_file_size(MAX_FILE_SIZE)  # boundary ok
    with pytest.raises(ValueError, match="文件大小超过限制"):
        StorageService.validate_file_size(MAX_FILE_SIZE + 1)


@pytest.mark.asyncio
async def test_save_file_cleans_up_on_error(db_session, monkeypatch, tmp_path):
    monkeypatch.setattr(storage_module, "UPLOAD_DIR", tmp_path)

    def boom(size: int) -> None:
        raise ValueError("simulated failure")

    monkeypatch.setattr(StorageService, "validate_file_size", boom)

    from fastapi import UploadFile
    from starlette.datastructures import Headers

    file = UploadFile(
        io.BytesIO(b"some bytes"),
        filename="boom.txt",
        headers=Headers({"content-type": "text/plain"}),
    )
    with pytest.raises(ValueError, match="simulated failure"):
        await StorageService.save_file(file, "project", uuid.uuid4())

    # Partial file must have been removed
    leftovers = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert leftovers == []
