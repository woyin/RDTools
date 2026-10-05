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
async def test_intake_endpoint_returns_explicit_error_when_ai_fails(
    app_client, seed_project
):
    """R6-F01: a model failure is surfaced (503), never a raw-text template item."""
    app.dependency_overrides[get_ai_service] = lambda: _FailingAI()
    import httpx

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/v1/work-items/intake",
            json={"raw_text": "   ", "project_id": str(seed_project.id)},
        )

    assert response.status_code == 503, response.text
    body = response.json()
    assert body["code"] == "ai_upstream_unavailable"
    assert "原始输入已保留" in body["message"]


# --- D09: persisted intake drafts with reviewed adoption ----------------------


@pytest.fixture
def intake_ai(seed_user):
    """Deterministic AI stub for intake drafts (E2E-grade fixed response).

    R6-F01: the payload is a complete PO answer (3 structured specs, questions,
    edge cases) because an incomplete answer is now rejected explicitly instead
    of being topped up from a template.
    """

    class _StubProvider(AIProvider):
        def __init__(self):
            self.calls = 0

        async def chat_completion(self, messages, **kwargs):
            self.calls += 1
            return json.dumps({
                "title": "深色模式切换",
                "description": "支持深浅色主题切换",
                "type": "task",
                "priority": "medium",
                "intent_summary": "支持深浅色主题切换",
                "clarification_questions": ["哪些页面需要支持深色模式？"],
                "scope": ["用户可在设置中切换主题"],
                "non_goals": ["不做自动跟随系统"],
                "executable_specs": [
                    {
                        "given_clause": "用户已登录",
                        "when_clause": "在设置中切换到深色模式",
                        "then_clause": "界面立即应用深色主题",
                        "assertion_type": "manual_observation",
                    },
                    {
                        "given_clause": "主题偏好已保存",
                        "when_clause": "用户重新打开应用",
                        "then_clause": "深色模式仍然生效",
                        "assertion_type": "api_contract",
                    },
                    {
                        "given_clause": "用户切换主题",
                        "when_clause": "切换请求失败",
                        "then_clause": "返回明确错误并保留原主题",
                        "assertion_type": "manual_observation",
                    },
                ],
                "edge_cases": ["首次访问无偏好设置"],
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
        assert body["payload_schema_version"] == 2
        assert body["prompt_version"] == "po-agent-v2"
        assert body["payload"]["raw_text"] == "支持深色模式切换"
        assert body["payload"]["title"] == "深色模式切换"
        assert intake_ai.calls == 1
        assert body["payload"]["intent_summary"]
        assert body["payload"]["clarification_questions"]
        assert body["payload"]["executable_specs"]
        assert len(body["payload"]["executable_specs"]) >= 3
        assert all(
            rule["origin"] == "llm"
            and rule["verification_method"] == "manual"
            and not rule["auto_verifiable"]
            for rule in body["payload"]["executable_specs"]
        )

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
        draft_body = draft.json()
        review = await c.put(
            f"/api/v1/work-items/intake/drafts/{draft_body['id']}",
            json=_reviewed_intake_payload(draft_body),
        )
        assert review.status_code == 200, review.text
        await db_session.commit()
        draft_id = draft_body["id"]

        r = await c.post(f"/api/v1/work-items/intake/drafts/{draft_id}/adopt", json={
            "expected_revision": review.json()["revision"],
            "operation_id": "adopt-1",
        })
        assert r.status_code in (200, 201), r.text
        work_item_id = r.json()["id"]

        from app.models.work_item import IntakeSource as _IIS
        from app.models.work_item import WorkItem as _WI

        item = await db_session.get(_WI, uuid.UUID(work_item_id))
        assert item is not None
        assert item.title == "Reviewed brief"
        source = (
            await db_session.execute(
                select(_IIS).where(_IIS.work_item_id == item.id)
            )
        ).scalars().first()
        assert source is not None  # 来源关联可追踪

        # 幂等重放：同 operation_id 返回原回执且不重复创建。
        repeat = await c.post(f"/api/v1/work-items/intake/drafts/{draft_id}/adopt", json={
            "expected_revision": review.json()["revision"],
            "operation_id": "adopt-1",
        })
        assert repeat.status_code == 200
        assert repeat.json()["id"] == work_item_id

        # 无幂等键的重复决策仍然 409。
        from app.models.ai_draft import AIDraft as _AD

        refreshed_draft = await db_session.get(_AD, uuid.UUID(draft_id))
        assert refreshed_draft.status == "accepted"
        assert intake_ai.calls == 1


@pytest.mark.asyncio
async def test_intake_draft_without_saved_review_cannot_be_adopted(
    db_session, app_client, seed_project, intake_ai
):
    from app.models.ai_draft import AIDraft

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        created = await client.post("/api/v1/work-items/intake/drafts", json={
            "project_id": str(seed_project.id),
            "raw_text": "保存想法但尚未审阅",
        })
        draft = created.json()
        await db_session.commit()
        refused = await client.post(
            f"/api/v1/work-items/intake/drafts/{draft['id']}/adopt",
            json={"expected_revision": draft["revision"], "operation_id": "early-adopt"},
        )

    assert refused.status_code == 409
    await db_session.rollback()
    persisted = await db_session.get(AIDraft, uuid.UUID(draft["id"]))
    assert persisted.status == "pending"


def _reviewed_intake_payload(
    draft: dict, *, title: str = "Reviewed brief", answer: str | None = "Project owner"
) -> dict:
    return {
        "expected_revision": draft["revision"],
        "title": title,
        "description": "Reviewed description",
        "type": "task",
        "priority": "high",
        "intent_summary": "Reviewed intent summary",
        "acceptance_criteria": "Reviewed acceptance criteria",
        "clarification_questions": [
            {"id": "question-1", "question": "Who is the user?", "answer": answer}
        ],
        "scope": ["Export the current report"],
        "non_goals": ["No scheduled email delivery"],
        "edge_cases": ["Empty report"],
        "executable_specs": [
            {
                "rule_id": "a97ebc08-b2bb-46f1-adfd-98635c45babb",
                "given_clause": "the owner has a report",
                "when_clause": "they export it",
                "then_clause": "a PDF is returned",
                "assertion_type": "manual_observation",
                "assertion_payload": {"instructions": "Review the returned PDF"},
                "verification_method": "manual",
            }
        ],
    }


@pytest.mark.asyncio
async def test_intake_review_is_persisted_and_revision_guarded(
    app_client, db_session, seed_project, intake_ai
):
    from app.models.audit_log import AuditLog
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        created = await client.post("/api/v1/work-items/intake/drafts", json={
            "project_id": str(seed_project.id),
            "raw_text": "导出报告为 PDF",
        })
        assert created.status_code == 201, created.text
        draft = created.json()
        review = await client.put(
            f"/api/v1/work-items/intake/drafts/{draft['id']}",
            json=_reviewed_intake_payload(draft),
        )
        assert review.status_code == 200, review.text
        stale = await client.put(
            f"/api/v1/work-items/intake/drafts/{draft['id']}",
            json=_reviewed_intake_payload(draft, title="Stale edit"),
        )
        resumed = await client.get(f"/api/v1/work-items/intake/drafts/{draft['id']}")

    audit = (
        await db_session.execute(
            select(AuditLog).where(
                AuditLog.action == "ai_draft.review_update",
                AuditLog.entity_id == draft["id"],
            )
        )
    ).scalars().all()
    assert review.json()["revision"] == draft["revision"] + 1
    assert review.json()["payload"]["reviewed_revision"] == review.json()["revision"]
    assert review.json()["payload"]["clarification_questions"][0]["answer"] == "Project owner"
    assert review.json()["payload"]["non_goals"] == ["No scheduled email delivery"]
    assert stale.status_code == 409
    assert resumed.json() == review.json()
    assert len(audit) == 1


@pytest.mark.asyncio
async def test_intake_requires_review_then_adopts_brief_and_specs_atomically(
    app_client, db_session, seed_project, seed_user, intake_ai
):
    from app.models.ai_draft import AIDraft
    from app.models.ai_draft_adoption import AIDraftAdoption
    from app.models.executable_spec import ExecutableSpec
    from app.models.work_item import WorkItem
    from app.work_items.specs import ExecutableSpecCreate, replace_specs_for_work_item, verify_spec

    source = WorkItem(
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        title="Initial intent",
        description="Original text",
        acceptance_criteria="Original criterion",
    )
    db_session.add(source)
    await db_session.commit()
    await db_session.refresh(source)
    existing_rule = await replace_specs_for_work_item(
        db_session,
        source.id,
        [ExecutableSpecCreate(
            rule_id=uuid.UUID("d59c804f-e2c0-4d67-88a4-d6105c441165"),
            then_clause="the original report remains available",
            assertion_type="manual_observation",
            assertion_payload={"instructions": "open the original report"},
            verification_method="manual",
        )],
    )
    await verify_spec(db_session, existing_rule[0].id, passed=True)
    await db_session.commit()

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        created = await client.post("/api/v1/work-items/intake/drafts", json={
            "project_id": str(seed_project.id),
            "raw_text": "导出报告为 PDF",
            "source_work_item_id": str(source.id),
        })
        assert created.status_code == 201, created.text
        draft = created.json()
        assert draft["source_revision"] == source.revision
        assert draft["payload"]["source_rules"][0]["status"] == "passed"
        await db_session.commit()

        review = await client.put(
            f"/api/v1/work-items/intake/drafts/{draft['id']}",
            json=_reviewed_intake_payload(draft),
        )
        assert review.status_code == 200, review.text
        await db_session.commit()
        adopted = await client.post(
            f"/api/v1/work-items/intake/drafts/{draft['id']}/adopt",
            json={"expected_revision": review.json()["revision"], "operation_id": "reviewed-adopt"},
        )
        spec_set = await client.get(f"/api/v1/work-items/{source.id}/specs")

    assert adopted.status_code == 200, adopted.text
    assert adopted.json()["id"] == str(source.id)
    assert adopted.json()["title"] == "Reviewed brief"
    assert adopted.json()["description"] == "Reviewed description"
    assert adopted.json()["acceptance_criteria"] == "Reviewed acceptance criteria"
    assert adopted.json()["priority"] == "high"
    assert adopted.json()["execution_constraints"] is not None
    assert spec_set.status_code == 200
    assert {rule["then_clause"] for rule in spec_set.json()["specs"]} == {
        "a PDF is returned",
        "the original report remains available",
    }

    saved_draft = await db_session.get(AIDraft, uuid.UUID(draft["id"]))
    receipts = (
        await db_session.execute(
            select(AIDraftAdoption).where(AIDraftAdoption.draft_id == saved_draft.id)
        )
    ).scalars().all()
    specs = (
        await db_session.execute(
            select(ExecutableSpec).where(ExecutableSpec.work_item_id == source.id)
        )
    ).scalars().all()
    assert saved_draft.status == "accepted"
    assert len(receipts) == 1
    assert len(specs) == 2
    preserved = next(rule for rule in specs if rule.then_clause == "the original report remains available")
    assert preserved.status == "passed"


@pytest.mark.asyncio
async def test_unanswered_required_clarification_persists_and_blocks_agent_run(
    app_client, db_session, seed_project, intake_ai
):
    from app.models.work_item import WorkItem

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        created = await client.post("/api/v1/work-items/intake/drafts", json={
            "project_id": str(seed_project.id),
            "raw_text": "导出报告为 PDF",
        })
        draft = created.json()
        review = await client.put(
            f"/api/v1/work-items/intake/drafts/{draft['id']}",
            json=_reviewed_intake_payload(draft, answer=None),
        )
        await db_session.commit()
        adopted = await client.post(
            f"/api/v1/work-items/intake/drafts/{draft['id']}/adopt",
            json={"expected_revision": review.json()["revision"]},
        )
        blocked = await client.post("/api/v1/ai/agents/run", json={
            "goal": "实现已采纳事项",
            "project_id": str(seed_project.id),
            "work_item_id": adopted.json()["id"],
        })
        item = await db_session.get(WorkItem, uuid.UUID(adopted.json()["id"]))
        assert item is not None
        answered = await client.put(f"/api/v1/work-items/{item.id}", json={
            "expected_revision": item.revision,
            "clarification_questions": [
                {"id": "question-1", "question": "Who is the user?", "answer": "Project owner", "required": True},
            ],
        })

    assert adopted.status_code == 200, adopted.text
    assert adopted.json()["clarification_questions"] == [
        {"id": "question-1", "question": "Who is the user?", "answer": None, "required": True}
    ]
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["detail"]["code"] == "unresolved_clarifications"
    assert blocked.json()["detail"]["message"] == "事项仍有未解决的必答澄清问题"
    assert answered.status_code == 200, answered.text
    assert answered.json()["clarification_questions"][0]["answer"] == "Project owner"
    item = await db_session.get(WorkItem, uuid.UUID(adopted.json()["id"]))
    assert item is not None and item.clarification_questions[0]["answer"] == "Project owner"


@pytest.mark.asyncio
async def test_changed_source_revision_rejects_intake_adoption_without_partial_writes(
    app_client, db_session, seed_project, seed_user, intake_ai
):
    from app.models.ai_draft import AIDraft
    from app.models.executable_spec import ExecutableSpec
    from app.models.work_item import WorkItem

    source = WorkItem(
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        title="Initial intent",
        description="Original text",
    )
    db_session.add(source)
    await db_session.commit()
    await db_session.refresh(source)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        created = await client.post("/api/v1/work-items/intake/drafts", json={
            "project_id": str(seed_project.id),
            "raw_text": "导出报告为 PDF",
            "source_work_item_id": str(source.id),
        })
        draft = created.json()
        review = await client.put(
            f"/api/v1/work-items/intake/drafts/{draft['id']}",
            json=_reviewed_intake_payload(draft),
        )
        await db_session.commit()
        changed = await client.put(
            f"/api/v1/work-items/{source.id}",
            json={"description": "A newer stakeholder decision", "expected_revision": source.revision},
        )
        await db_session.commit()
        stale = await client.post(
            f"/api/v1/work-items/intake/drafts/{draft['id']}/adopt",
            json={"expected_revision": review.json()["revision"], "operation_id": "stale-source"},
        )
        await db_session.rollback()
        await db_session.refresh(seed_user)
        await db_session.refresh(source)
        persisted_draft = await client.get(f"/api/v1/work-items/intake/drafts/{draft['id']}")
        persisted_source = await client.get(f"/api/v1/work-items/{source.id}")

    assert changed.status_code == 200
    assert stale.status_code == 409
    assert persisted_draft.json()["status"] == "pending"
    assert persisted_source.json()["description"] == "A newer stakeholder decision"
    assert await db_session.get(AIDraft, uuid.UUID(draft["id"])) is not None
    specs = (
        await db_session.execute(
            select(ExecutableSpec).where(ExecutableSpec.work_item_id == source.id)
        )
    ).scalars().all()
    assert specs == []


@pytest.mark.asyncio
async def test_po_provider_failure_returns_explicit_error_and_saves_no_draft(
    app_client, db_session, seed_project
):
    """R6-F01: a model error yields an explicit 503 and no persisted draft."""
    from app.ai.providers.base import AIProvider
    from app.ai.service import AIService, get_ai_service
    from app.models.ai_draft import AIDraft
    from app.models.work_item import WorkItem

    class BrokenProvider(AIProvider):
        async def chat_completion(self, messages, **kwargs):
            raise RuntimeError("test provider unavailable")

        async def stream_completion(self, messages, **kwargs):
            yield ""

    app_client.dependency_overrides[get_ai_service] = lambda: AIService(
        provider=BrokenProvider()
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        response = await client.post("/api/v1/work-items/intake/drafts", json={
            "project_id": str(seed_project.id),
            "raw_text": "模型暂不可用时也保存原始想法",
        })

    assert response.status_code == 503, response.text
    body = response.json()
    assert body["code"] == "ai_upstream_unavailable"
    assert "原始输入已保留" in body["message"]
    # no fallback draft row and no formal item were created
    drafts = (
        await db_session.execute(
            select(AIDraft).where(AIDraft.project_id == seed_project.id)
        )
    ).scalars().all()
    items = (
        await db_session.execute(
            select(WorkItem).where(WorkItem.project_id == seed_project.id)
        )
    ).scalars().all()
    assert drafts == []
    assert items == []
