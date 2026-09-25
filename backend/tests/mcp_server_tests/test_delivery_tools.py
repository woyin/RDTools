"""Tests for delivery evidence MCP tools (M05, R23)."""

import json
import uuid
from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.work_item import WorkItem, WorkItemStatus
from app.work_items.specs import ExecutableSpecCreate, replace_specs_for_work_item
from mcp_server.session import set_current_user


@pytest.fixture(autouse=True)
def _patch_db_session(db_session, monkeypatch, tmp_path):
    """Route tool sessions to the test database and artifacts to tmp storage."""

    @asynccontextmanager
    async def _fake_session() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    import mcp_server.tools.delivery_tools as mod
    from app.delivery import artifacts as artifacts_mod

    monkeypatch.setattr(mod, "get_db_session", _fake_session)
    monkeypatch.setattr(artifacts_mod, "STORAGE_ROOT", tmp_path / "evidence")


async def _make_item(db_session, seed_user, seed_project, *, with_specs=False) -> WorkItem:
    item = WorkItem(
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        owner_id=seed_user.id,
        title="MCP evidence carrier",
        status=WorkItemStatus.in_progress.value,
    )
    db_session.add(item)
    await db_session.flush()
    if with_specs:
        await replace_specs_for_work_item(
            db_session,
            item.id,
            [
                ExecutableSpecCreate(
                    given_clause="given user",
                    when_clause="when action",
                    then_clause="then result",
                    assertion_type="regex_output",
                    assertion_payload={"pattern": "ok"},
                )
            ],
        )
    await db_session.commit()
    await db_session.refresh(item)
    return item


@pytest.mark.asyncio
async def test_task_brief_includes_structured_dod(db_session, seed_user, seed_project):
    from mcp_server.tools.delivery_tools import get_executable_task_brief

    item = await _make_item(db_session, seed_user, seed_project, with_specs=True)
    set_current_user(seed_user)
    result = await get_executable_task_brief(work_item_id=str(item.id))
    payload = json.loads(result)
    assert payload["ok"] is True
    brief = payload["task_brief"]
    assert brief["work_item"]["id"] == str(item.id)
    assert len(brief["executable_specs"]) == 1
    assert brief["executable_specs"][0]["assertion_type"] == "regex_output"
    assert brief["dod_summary"]["total"] == 1


@pytest.mark.asyncio
async def test_emit_evidence_creates_pending_review_artifact(db_session, seed_user, seed_project):
    from mcp_server.tools.delivery_tools import emit_delivery_evidence

    item = await _make_item(db_session, seed_user, seed_project)
    set_current_user(seed_user)
    result = await emit_delivery_evidence(
        work_item_id=str(item.id),
        diff_content="diff --git a/x.py b/x.py\n+print('hi')\n",
        commit_hash="abc123def456",
        test_summary="3 passed",
    )
    payload = json.loads(result)
    assert payload["ok"] is True
    assert payload["artifact"]["head_revision"] == "abc123def456"
    assert payload["artifact"]["review_state"] == "pending_review"

    spec = await db_session.get(type(item), item.id)  # keep session warm
    assert spec is not None

    from sqlalchemy import select

    from app.models.delivery_artifact import DeliveryArtifact

    rows = (
        (await db_session.execute(select(DeliveryArtifact))).scalars().all()
    )
    assert len(rows) == 1
    assert rows[0].manifest["review_state"] == "pending_review"
    assert rows[0].manifest["source"] == "mcp"


@pytest.mark.asyncio
async def test_emit_evidence_requires_auth(db_session, seed_user, seed_project):
    from mcp_server.session import _current_user  # noqa: F401
    from mcp_server.tools.delivery_tools import emit_delivery_evidence

    item = await _make_item(db_session, seed_user, seed_project)
    set_current_user(None)
    result = await emit_delivery_evidence(
        work_item_id=str(item.id),
        diff_content="diff",
        commit_hash="deadbeef",
    )
    assert "未认证" in result


@pytest.mark.asyncio
async def test_task_brief_unknown_item_is_error(db_session, seed_user):
    from mcp_server.tools.delivery_tools import get_executable_task_brief

    set_current_user(seed_user)
    result = await get_executable_task_brief(work_item_id=str(uuid.uuid4()))
    assert "错误" in result
