"""Tests for Attachments MCP tools."""

import base64
import json
from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from mcp_server.session import set_current_user


@pytest.fixture(autouse=True)
def _patch_db_session(db_session, monkeypatch):
    @asynccontextmanager
    async def _fake_session() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    import mcp_server.tools.attachments as mod
    monkeypatch.setattr(mod, "get_db_session", _fake_session)


@pytest.mark.asyncio
async def test_list_attachments_empty(db_session, seed_user, seed_project):
    from mcp_server.tools.attachments import list_attachments

    result = await list_attachments(
        entity_type="requirement",
        entity_id=str(seed_project.id),
    )
    data = json.loads(result)
    assert data["total"] == 0


@pytest.mark.asyncio
async def test_upload_attachment(db_session, seed_user, seed_project):
    from mcp_server.tools.attachments import upload_attachment

    set_current_user(seed_user)
    content = base64.b64encode(b"file content here").decode()

    result = await upload_attachment(
        entity_type="requirement",
        entity_id=str(seed_project.id),
        filename="test.txt",
        content_base64=content,
    )
    assert "已创建" in result


@pytest.mark.asyncio
async def test_upload_attachment_invalid_base64(db_session, seed_user, seed_project):
    from mcp_server.tools.attachments import upload_attachment

    result = await upload_attachment(
        entity_type="requirement",
        entity_id=str(seed_project.id),
        filename="bad.txt",
        content_base64="not-valid-base64!!!",
    )
    assert "错误" in result
