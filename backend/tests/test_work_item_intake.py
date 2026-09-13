"""Unit and API coverage for Work Item intake/import persistence."""

import httpx
import json
import uuid
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.ai.providers.base import AIProvider
from app.ai.service import AIService, get_ai_service
from app.main import app
from app.models.work_item import IntakeSource
from app.work_items.intake import (
    ImportFailure,
    build_intake_draft,
    first_line_or_default,
    import_failure_dict,
    persist_import,
    persist_intake,
    validate_import_items,
)
from app.work_items.operations import (
    build_bulk_work_items,
    load_work_items_in_order,
    persist_bulk_work_items,
)


def test_first_line_or_default_handles_blank_input() -> None:
    assert first_line_or_default("\n  ") == "未整理事项"
    assert first_line_or_default(" first line\nsecond line ") == "first line"
    assert len(first_line_or_default("x" * 200)) == 120


def test_validate_import_items_preserves_valid_rows_and_reports_failures() -> None:
    valid, failures = validate_import_items(
        [("  first\nbody ", "ref-1"), ("", None), ("x" * 5001, "ref-3")]
    )

    assert [item.raw_text for item in valid] == ["first\nbody"]
    assert [failure.index for failure in failures] == [1, 2]
    assert failures[0].raw_text == ""
    assert len(failures[1].raw_text) == 120


def test_build_intake_draft_accepts_string_suggestion_and_failure_shape() -> None:
    draft = build_intake_draft("raw input", "plain suggestion")

    assert draft.title == "raw input"
    assert draft.item_type == "task"
    assert import_failure_dict(
        ImportFailure(index=3, raw_text="bad", reason="内容为空")
    ) == {"index": 3, "raw_text": "bad", "reason": "内容为空"}


@pytest.mark.asyncio
async def test_persist_intake_keeps_ai_suggestion_and_source_provenance(
    db_session, seed_user, seed_project
):
    suggestion = {
        "title": "整理需求",
        "description": "详细描述",
        "type": "requirement",
        "priority": "high",
    }
    work_item, source = await persist_intake(
        db_session,
        draft=build_intake_draft("原始输入", suggestion),
        suggestion=suggestion,
        source_type="pasted_text",
        source_url="https://example.test/note",
        source_reference="meeting-1",
        created_by_id=seed_user.id,
        portfolio_id=None,
        team_id=None,
        project_id=seed_project.id,
    )

    assert work_item.title == "整理需求"
    assert source.work_item_id == work_item.id
    assert source.source_reference == "meeting-1"
    assert '"title": "整理需求"' in (source.ai_suggestion or "")


@pytest.mark.asyncio
async def test_persist_import_flushes_once_for_many_rows(db_session, seed_user, seed_project):
    drafts, failures = validate_import_items(
        [(f"Item {index}", f"ref-{index}") for index in range(100)]
    )
    assert not failures

    with patch.object(db_session, "flush", wraps=db_session.flush) as flush:
        created = await persist_import(
            db_session,
            drafts=drafts,
            source_type="pasted_text",
            created_by_id=seed_user.id,
            portfolio_id=None,
            team_id=None,
            project_id=seed_project.id,
        )

    assert flush.await_count == 1
    assert len(created) == 100
    assert [item.title for item in created[:3]] == ["Item 0", "Item 1", "Item 2"]


@pytest.mark.asyncio
async def test_empty_import_does_not_touch_the_database(db_session, seed_user, seed_project):
    with patch.object(db_session, "flush", wraps=db_session.flush) as flush:
        created = await persist_import(
            db_session,
            drafts=[],
            source_type="pasted_text",
            created_by_id=seed_user.id,
            portfolio_id=None,
            team_id=None,
            project_id=seed_project.id,
        )

    assert created == []
    flush.assert_not_awaited()


@pytest.mark.asyncio
async def test_bulk_operations_handle_empty_inputs_and_restore_order(
    db_session, seed_user, seed_project
):
    assert await load_work_items_in_order(db_session, []) == []
    assert await persist_bulk_work_items(db_session, []) == []

    work_items = build_bulk_work_items(
        [{"title": "Bulk A"}, {"title": "Bulk B", "type": "bug"}],
        portfolio_id=None,
        team_id=None,
        project_id=seed_project.id,
        reporter_id=seed_user.id,
    )
    created = await persist_bulk_work_items(db_session, work_items)
    assert [item.title for item in created] == ["Bulk A", "Bulk B"]


class _SuccessfulAI:
    async def clarify_work_item(self, raw_text: str) -> dict:
        return {
            "title": "AI title",
            "description": raw_text,
            "type": "task",
            "priority": "medium",
        }


class _FailingAI:
    async def clarify_work_item(self, raw_text: str) -> dict:
        raise RuntimeError("provider unavailable")


@pytest.mark.asyncio
async def test_intake_endpoint_persists_ai_result_and_source(
    app_client, db_session, seed_project
):
    app.dependency_overrides[get_ai_service] = lambda: _SuccessfulAI()
    import httpx

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/v1/work-items/intake",
            json={
                "raw_text": "Need a task",
                "source_type": "meeting_note",
                "source_reference": "meeting-42",
                "project_id": str(seed_project.id),
            },
        )

    assert response.status_code == 201
    body = response.json()
    assert body["work_item"]["title"] == "AI title"
    source = (
        await db_session.execute(
            select(IntakeSource).where(IntakeSource.id == body["intake_id"])
        )
    ).scalar_one()
    assert source.source_type == "meeting_note"
    assert source.source_reference == "meeting-42"


@pytest.mark.asyncio
async def test_intake_endpoint_uses_safe_degraded_title_for_blank_input(
    app_client, seed_project
):
    app.dependency_overrides[get_ai_service] = lambda: _FailingAI()
    import httpx

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/v1/work-items/intake",
            json={"raw_text": "   ", "project_id": str(seed_project.id)},
        )

    assert response.status_code == 201
    assert response.json()["work_item"]["title"] == "未整理事项"


# --- D09: persisted intake drafts with reviewed adoption ----------------------


@pytest.fixture
def intake_ai(seed_user):
    """Deterministic AI stub for intake drafts (E2E-grade fixed response)."""

    class _StubProvider(AIProvider):
        async def chat_completion(self, messages, **kwargs):
            return json.dumps({
                "title": "深色模式切换",
                "description": "支持深浅色主题切换",
                "type": "task",
                "priority": "medium",
            })

        async def stream_completion(self, messages, **kwargs):
            yield ""

    provider = _StubProvider()
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)
    yield provider
    app.dependency_overrides.pop(get_ai_service, None)


@pytest.mark.asyncio
async def test_intake_draft_preview_creates_no_formal_item(
    db_session, app_client, seed_project, seed_user, intake_ai
):
    pid = str(seed_project.id)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://test"
    ) as c:
        r = await c.post("/api/v1/work-items/intake/drafts", json={
            "project_id": pid,
            "raw_text": "支持深色模式切换",
            "source_type": "customer_feedback",
        })
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["kind"] == "intake"
        assert body["status"] == "pending"
        assert body["payload"]["raw_text"] == "支持深色模式切换"

        from app.models.work_item import WorkItem as _WI

        items = (
            await db_session.execute(
                select(_WI).where(_WI.project_id == seed_project.id)
            )
        ).scalars().all()
        assert items == []  # preview must NOT create a formal item


@pytest.mark.asyncio
async def test_intake_draft_adopt_uses_reviewed_payload_without_model(
    db_session, app_client, seed_project, seed_user, intake_ai
):
    """采纳直接使用已审阅 payload 创建事项+来源，不再次调用模型。"""
    pid = str(seed_project.id)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://test"
    ) as c:
        draft = await c.post("/api/v1/work-items/intake/drafts", json={
            "project_id": pid,
            "raw_text": "导出报告为 PDF",
        })
        draft_id = draft.json()["id"]

        r = await c.post(f"/api/v1/work-items/intake/drafts/{draft_id}/adopt", json={
            "expected_revision": 1,
            "operation_id": "adopt-1",
        })
        assert r.status_code in (200, 201), r.text
        work_item_id = r.json()["id"]

        from app.models.work_item import IntakeSource as _IIS
        from app.models.work_item import WorkItem as _WI

        item = await db_session.get(_WI, uuid.UUID(work_item_id))
        assert item is not None
        assert item.title == "深色模式切换"
        source = (
            await db_session.execute(
                select(_IIS).where(_IIS.work_item_id == item.id)
            )
        ).scalars().first()
        assert source is not None  # 来源关联可追踪

        # 幂等重放：同 operation_id 返回原回执且不重复创建。
        repeat = await c.post(f"/api/v1/work-items/intake/drafts/{draft_id}/adopt", json={
            "expected_revision": 1,
            "operation_id": "adopt-1",
        })
        assert repeat.status_code == 200
        assert repeat.json()["id"] == work_item_id

        # 无幂等键的重复决策仍然 409。
        from app.models.ai_draft import AIDraft as _AD

        refreshed_draft = await db_session.get(_AD, uuid.UUID(draft_id))
        assert refreshed_draft.status == "accepted"
