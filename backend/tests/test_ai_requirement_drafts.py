"""JR-AI06/AI12: persisted, version-bound requirement AI drafts."""

import uuid
import json

import httpx
import pytest
from sqlalchemy import select

from app.ai.providers.e2e_stub import E2EStubProvider
from app.ai.service import AIService, get_ai_service
from app.core.database import get_db
from app.core.deps import get_current_user
from app.main import app
from app.models.ai_draft import AIDraft
from app.models.ai_work_item_summary import AIWorkItemSummary
from app.models.team import MemberRole, ProjectMember
from app.models.user import User
from app.models.work_item import WorkItem


@pytest.fixture
def ai_requirement_stub(app_client):
    provider = E2EStubProvider()
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)
    yield provider


@pytest.fixture
def committed_api(app_client, db_session, seed_user):
    """Mirror production request commit/rollback boundaries for API calls."""
    original = app.dependency_overrides[get_db]
    user_id = seed_user.id

    async def request_db():
        try:
            yield db_session
            await db_session.commit()
        except Exception:
            await db_session.rollback()
            raise

    async def request_user():
        # Production auth resolves a fresh row per request. The shared-session
        # test override must do the same after a rollback expires ORM objects.
        user = await db_session.get(User, user_id)
        assert user is not None
        return user

    app.dependency_overrides[get_db] = request_db
    app.dependency_overrides[get_current_user] = request_user
    yield app_client
    app.dependency_overrides[get_db] = original


async def _client(app_instance):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_instance), base_url="http://testserver"
    )


async def _create_item(client, project_id, *, item_type="requirement", title="原始需求"):
    response = await client.post(
        "/api/v1/work-items/",
        json={"project_id": str(project_id), "title": title, "type": item_type},
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.asyncio
async def test_refinement_is_a_partial_version_bound_idempotent_adoption(
    db_session, committed_api, seed_project, ai_requirement_stub
):
    async with await _client(committed_api) as client:
        item = await _create_item(client, seed_project.id)
        created = await client.post(
            f"/api/v1/work-items/{item['id']}/ai/refinement-drafts"
        )
        assert created.status_code == 200, created.text
        draft = created.json()
        assert draft["status"] == "pending"
        assert draft["source_revision"] == item["revision"]
        assert (await client.get(f"/api/v1/work-items/{item['id']}")).json()["title"] == "原始需求"

        reviewed = await client.put(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/refinement",
            json={
                "expected_revision": draft["revision"],
                "suggestions": {
                    "title": {
                        "value": "经确认的新标题",
                        "certainty": "fact",
                        "reason": "仅校正表述。",
                    },
                    "description": {
                        "value": "不采纳的描述",
                        "certainty": "assumption",
                        "reason": "待确认。",
                    },
                },
                "clarification_questions": [],
            },
        )
        assert reviewed.status_code == 200, reviewed.text
        request = {
            "decision": "accept",
            "expected_revision": reviewed.json()["revision"],
            "selected_fields": ["title"],
            "operation_id": "refine-once",
        }
        adopted = await client.post(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/refinement/decision",
            json=request,
        )
        assert adopted.status_code == 200, adopted.text
        assert adopted.json()["work_item"]["title"] == "经确认的新标题"
        assert adopted.json()["work_item"]["description"] is None

        replay = await client.post(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/refinement/decision",
            json=request,
        )
        assert replay.status_code == 200, replay.text
        assert replay.json()["result"]["replayed"] is True
        assert replay.json()["work_item"]["revision"] == adopted.json()["work_item"]["revision"]

    persisted = await db_session.get(AIDraft, uuid.UUID(draft["id"]))
    assert persisted is not None and persisted.status == "accepted"


@pytest.mark.asyncio
async def test_refinement_source_change_returns_409_and_keeps_draft_pending(
    db_session, committed_api, seed_project, ai_requirement_stub
):
    async with await _client(committed_api) as client:
        item = await _create_item(client, seed_project.id)
        created = await client.post(
            f"/api/v1/work-items/{item['id']}/ai/refinement-drafts"
        )
        draft = created.json()
        changed = await client.put(
            f"/api/v1/work-items/{item['id']}",
            json={"title": "用户后来更新", "expected_revision": item["revision"]},
        )
        assert changed.status_code == 200, changed.text

        decision = await client.post(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/refinement/decision",
            json={
                "decision": "accept",
                "expected_revision": draft["revision"],
                "selected_fields": ["acceptance_criteria"],
                "operation_id": "stale-refinement",
            },
        )
        assert decision.status_code == 409, decision.text

    persisted = await db_session.get(AIDraft, uuid.UUID(draft["id"]))
    assert persisted is not None
    await db_session.refresh(persisted)
    assert persisted.status == "pending"
    source = await db_session.get(WorkItem, uuid.UUID(item["id"]))
    assert source.title == "用户后来更新"


@pytest.mark.asyncio
async def test_decomposition_creates_children_and_dependencies_once(
    db_session, committed_api, seed_project, ai_requirement_stub
):
    async with await _client(committed_api) as client:
        parent = await _create_item(client, seed_project.id)
        generated = await client.post(
            f"/api/v1/work-items/{parent['id']}/ai/decomposition-drafts",
            json={"mode": "children"},
        )
        assert generated.status_code == 200, generated.text
        draft = generated.json()
        candidates = draft["payload"]["items"]
        assert len(candidates) == 2
        assert candidates[1]["depends_on"] == [candidates[0]["id"]]

        children_before = await db_session.scalars(
            select(WorkItem).where(WorkItem.parent_id == uuid.UUID(parent["id"]))
        )
        assert list(children_before) == []

        reviewed = await client.put(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/decomposition",
            json={"expected_revision": draft["revision"], "items": candidates},
        )
        assert reviewed.status_code == 200, reviewed.text
        request = {
            "decision": "accept",
            "expected_revision": reviewed.json()["revision"],
            "selected_fields": [candidate["id"] for candidate in candidates],
            "operation_id": "decompose-once",
        }
        adopted = await client.post(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/decomposition/decision",
            json=request,
        )
        assert adopted.status_code == 200, adopted.text
        children = adopted.json()["work_items"]
        assert len(children) == 2
        assert all(child["parent_id"] == parent["id"] for child in children)
        links = await client.get(f"/api/v1/work-items/{children[0]['id']}/links")
        assert links.status_code == 200, links.text
        assert any(link["target_id"] == children[1]["id"] for link in links.json())

        replay = await client.post(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/decomposition/decision",
            json=request,
        )
        assert replay.status_code == 200, replay.text
        assert replay.json()["result"]["replayed"] is True
        count = await db_session.scalar(
            select(WorkItem.id).where(WorkItem.parent_id == uuid.UUID(parent["id"]))
        )
        assert count is not None
        all_children = list((await db_session.scalars(
            select(WorkItem).where(WorkItem.parent_id == uuid.UUID(parent["id"]))
        )).all())
        assert len(all_children) == 2


@pytest.mark.asyncio
async def test_decomposition_missing_dependency_rolls_back_all_formal_writes(
    db_session, committed_api, seed_project, ai_requirement_stub
):
    async with await _client(committed_api) as client:
        parent = await _create_item(client, seed_project.id)
        generated = await client.post(
            f"/api/v1/work-items/{parent['id']}/ai/decomposition-drafts",
            json={"mode": "children"},
        )
        draft = generated.json()
        dependency_id = draft["payload"]["items"][0]["id"]
        dependent_id = draft["payload"]["items"][1]["id"]
        response = await client.post(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/decomposition/decision",
            json={
                "decision": "accept",
                "expected_revision": draft["revision"],
                "selected_fields": [dependent_id],
                "operation_id": "missing-dependency",
            },
        )
        assert response.status_code == 422, response.text

    children = list((await db_session.scalars(
        select(WorkItem).where(WorkItem.parent_id == uuid.UUID(parent["id"]))
    )).all())
    assert children == []
    persisted = await db_session.get(AIDraft, uuid.UUID(draft["id"]))
    assert persisted is not None and persisted.status == "pending"
    assert dependency_id != dependent_id


@pytest.mark.asyncio
async def test_acceptance_checklist_requires_explicit_adoption(
    db_session, committed_api, seed_project, ai_requirement_stub
):
    async with await _client(committed_api) as client:
        parent = await _create_item(client, seed_project.id)
        generated = await client.post(
            f"/api/v1/work-items/{parent['id']}/ai/decomposition-drafts",
            json={"mode": "acceptance"},
        )
        assert generated.status_code == 200, generated.text
        draft = generated.json()
        assert draft["payload"]["mode"] == "acceptance"
        source_before = (await client.get(f"/api/v1/work-items/{parent['id']}")).json()
        assert source_before["acceptance_items"] in (None, [])

        candidate = draft["payload"]["items"][0]
        reviewed = await client.put(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/acceptance",
            json={"expected_revision": draft["revision"], "items": [candidate]},
        )
        assert reviewed.status_code == 200, reviewed.text
        adopted = await client.post(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/decomposition/decision",
            json={
                "decision": "accept",
                "expected_revision": reviewed.json()["revision"],
                "selected_fields": [candidate["id"]],
                "operation_id": "acceptance-once",
            },
        )
        assert adopted.status_code == 200, adopted.text
        updated = await client.get(f"/api/v1/work-items/{parent['id']}")
        assert updated.status_code == 200
        assert updated.json()["acceptance_items"][0]["text"] == candidate["text"]


@pytest.mark.asyncio
async def test_draft_decision_requires_current_project_edit_permission(
    db_session, committed_api, seed_project, seed_user, ai_requirement_stub
):
    async with await _client(committed_api) as client:
        item = await _create_item(client, seed_project.id)
        created = await client.post(
            f"/api/v1/work-items/{item['id']}/ai/refinement-drafts"
        )
        draft = created.json()

    viewer = User(
        username=f"ai-viewer-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(viewer)
    await db_session.flush()
    db_session.add(ProjectMember(
        project_id=seed_project.id,
        user_id=viewer.id,
        role=MemberRole.viewer.value,
    ))
    await db_session.flush()

    async def override_viewer():
        return viewer

    app.dependency_overrides[get_current_user] = override_viewer
    try:
        async with await _client(committed_api) as client:
            rejected = await client.post(
                f"/api/v1/work-items/ai-drafts/{draft['id']}/refinement/decision",
                json={"decision": "reject", "expected_revision": draft["revision"]},
            )
    finally:
        app.dependency_overrides[get_current_user] = lambda: seed_user

    assert rejected.status_code == 403
    persisted = await db_session.get(AIDraft, uuid.UUID(draft["id"]))
    assert persisted is not None and persisted.status == "pending"


@pytest.mark.asyncio
async def test_batch_intake_adoption_is_all_or_none_and_keeps_reviewed_drafts(
    db_session, committed_api, seed_project
):
    project_id = seed_project.id
    class BatchProvider(E2EStubProvider):
        async def chat_completion(self, messages, **kwargs):
            return json.dumps({
                "requirements": [
                    {
                        "title": "批量事项一",
                        "description": "第一条需求",
                        "type": "task",
                        "priority": "high",
                        "acceptance_criteria": "可观察到第一条结果",
                        "labels": ["批次"],
                        "component_suggestions": [],
                        "clarification_questions": [],
                    },
                    {
                        "title": "批量事项二",
                        "description": "第二条需求",
                        "type": "bug",
                        "priority": "medium",
                        "acceptance_criteria": "可观察到第二条结果",
                        "labels": [],
                        "component_suggestions": [],
                        "clarification_questions": [],
                    },
                ]
            }, ensure_ascii=False)

        async def stream_completion(self, messages, **kwargs):
            yield ""

    provider = BatchProvider()
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)
    async with await _client(committed_api) as client:
        generated = await client.post(
            "/api/v1/work-items/intake/drafts/batch",
            json={"project_id": str(project_id), "raw_text": "两条彼此独立的交付要求"},
        )
        assert generated.status_code == 201, generated.text
        drafts = generated.json()
        assert len(drafts) == 2
        assert all(draft["status"] == "pending" for draft in drafts)
        assert await db_session.scalar(
                select(WorkItem.id).where(WorkItem.project_id == project_id)
        ) is None

        reviewed = []
        invalid_parent_id = str(uuid.uuid4())
        for index, draft in enumerate(drafts):
            payload = draft["payload"]
            response = await client.put(
                f"/api/v1/work-items/intake/drafts/{draft['id']}",
                json={
                    "expected_revision": draft["revision"],
                    "title": payload["title"],
                    "description": payload["description"],
                    "type": payload["type"],
                    "priority": payload["priority"],
                    "intent_summary": payload["intent_summary"],
                    "acceptance_criteria": payload["acceptance_criteria"],
                    "clarification_questions": payload["clarification_questions"],
                    "scope": [],
                    "non_goals": [],
                    "edge_cases": [],
                    "executable_specs": [],
                    "labels": payload["labels"],
                    "parent_id": invalid_parent_id if index == 1 else None,
                    "owner_id": None,
                    "component_ids": [],
                },
            )
            assert response.status_code == 200, response.text
            reviewed.append(response.json())

        def batch_items(operation_suffix: str):
            return [
                {
                    "draft_id": draft["id"],
                    "expected_revision": draft["revision"],
                    "operation_id": f"{operation_suffix}-{index}",
                }
                for index, draft in enumerate(reviewed)
            ]

        failed = await client.post(
            "/api/v1/work-items/intake/drafts/batch/adopt",
            json={"items": batch_items("atomic-fail")},
        )
        assert failed.status_code == 422, failed.text

        formal_items = list((await db_session.scalars(
            select(WorkItem).where(WorkItem.project_id == project_id)
        )).all())
        assert formal_items == []
        for draft in reviewed:
            persisted = await db_session.get(AIDraft, uuid.UUID(draft["id"]))
            assert persisted is not None and persisted.status == "pending"

        second = reviewed[1]
        repaired = await client.put(
            f"/api/v1/work-items/intake/drafts/{second['id']}",
            json={
                "expected_revision": second["revision"],
                "title": second["payload"]["title"],
                "description": second["payload"]["description"],
                "type": second["payload"]["type"],
                "priority": second["payload"]["priority"],
                "intent_summary": second["payload"]["intent_summary"],
                "acceptance_criteria": second["payload"]["acceptance_criteria"],
                "clarification_questions": second["payload"]["clarification_questions"],
                "scope": [],
                "non_goals": [],
                "edge_cases": [],
                "executable_specs": [],
                "labels": second["payload"]["labels"],
                "parent_id": None,
                "owner_id": None,
                "component_ids": [],
            },
        )
        assert repaired.status_code == 200, repaired.text
        reviewed[1] = repaired.json()
        adopted = await client.post(
            "/api/v1/work-items/intake/drafts/batch/adopt",
            json={"items": batch_items("atomic-retry")},
        )
        assert adopted.status_code == 200, adopted.text
        assert [item["title"] for item in adopted.json()] == ["批量事项一", "批量事项二"]
        assert len(list((await db_session.scalars(
            select(WorkItem).where(WorkItem.project_id == project_id)
        )).all())) == 2


@pytest.mark.asyncio
async def test_work_item_summary_cache_is_revision_bound_and_feature_gated(
    db_session, committed_api, seed_project
):
    class SummaryProvider(E2EStubProvider):
        def __init__(self):
            self.calls = 0

        async def chat_completion(self, messages, **kwargs):
            self.calls += 1
            return json.dumps({
                "summary": f"摘要版本 {self.calls}",
                "key_points": ["事项中的明确事实"],
            }, ensure_ascii=False)

        async def stream_completion(self, messages, **kwargs):
            yield ""

    provider = SummaryProvider()
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)
    project_id = seed_project.id
    async with await _client(committed_api) as client:
        item = await _create_item(client, project_id, title="需要总结的事项")
        request = {"work_item_id": item["id"], "project_id": str(project_id)}
        first = await client.post("/api/v1/ai/summarize", json=request)
        assert first.status_code == 200, first.text
        assert first.json()["cached"] is False
        assert first.json()["source_revision"] == item["revision"]
        assert first.json()["summary"] == "摘要版本 1"

        cached = await client.post("/api/v1/ai/summarize", json=request)
        assert cached.status_code == 200, cached.text
        assert cached.json()["cached"] is True
        assert provider.calls == 1

        changed = await client.put(
            f"/api/v1/work-items/{item['id']}",
            json={"title": "事项已更新", "expected_revision": item["revision"]},
        )
        assert changed.status_code == 200, changed.text
        refreshed = await client.post("/api/v1/ai/summarize", json=request)
        assert refreshed.status_code == 200, refreshed.text
        assert refreshed.json()["cached"] is False
        assert refreshed.json()["source_revision"] == changed.json()["revision"]
        assert refreshed.json()["summary"] == "摘要版本 2"
        seed_project.ai_settings = {
            "enabled_features": {"report.summary": False},
            "monthly_token_budget": None,
            "monthly_budget_usd": None,
        }
        await db_session.commit()
        disabled = await client.post("/api/v1/ai/summarize", json=request)
        assert disabled.status_code == 403
        assert disabled.json()["detail"]["code"] == "ai_feature_disabled"
        assert provider.calls == 2

    summaries = list((await db_session.scalars(
        select(AIWorkItemSummary).where(AIWorkItemSummary.work_item_id == uuid.UUID(item["id"]))
    )).all())
    assert {row.source_revision for row in summaries} == {item["revision"], changed.json()["revision"]}


@pytest.mark.asyncio
async def test_duplicate_detection_is_project_gated_and_only_returns_real_candidates(
    committed_api, db_session, seed_project
):
    class DuplicateProvider(E2EStubProvider):
        def __init__(self, candidate_id):
            self.candidate_id = candidate_id
            self.calls = 0

        async def chat_completion(self, messages, **kwargs):
            self.calls += 1
            return json.dumps({"duplicates": [
                {"id": self.candidate_id, "similarity": 1.4, "reason": "标题和行为相近"},
                {"id": str(uuid.uuid4()), "similarity": 0.99, "reason": "模型臆造的候选"},
            ]}, ensure_ascii=False)

        async def stream_completion(self, messages, **kwargs):
            yield ""

    project_id = seed_project.id
    async with await _client(committed_api) as client:
        candidate = await _create_item(client, project_id, title="登录按钮无响应")
        provider = DuplicateProvider(candidate["id"])
        app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)
        response = await client.post("/api/v1/ai/detect-duplicates", json={
            "text": "登录按钮点击没有反应",
            "project_id": str(project_id),
        })
        assert response.status_code == 200, response.text
        duplicates = response.json()["data"]["duplicates"]
        assert [entry["id"] for entry in duplicates] == [candidate["id"]]
        assert duplicates[0]["title"] == candidate["title"]
        assert duplicates[0]["similarity"] == 1.0
        assert provider.calls == 1

        seed_project.ai_settings = {
            "enabled_features": {"duplicate.detect": False},
            "monthly_token_budget": None,
            "monthly_budget_usd": None,
        }
        await db_session.commit()
        rejected = await client.post("/api/v1/ai/detect-duplicates", json={
            "text": "登录按钮点击没有反应",
            "project_id": str(project_id),
        })
        assert rejected.status_code == 403
        assert rejected.json()["detail"]["code"] == "ai_feature_disabled"
        assert provider.calls == 1


@pytest.mark.asyncio
async def test_triage_is_scoped_version_bound_and_only_applies_after_confirmation(
    committed_api, seed_project, seed_user
):
    project_owner_id = str(seed_user.id)
    project_owner_name = seed_user.full_name or seed_user.username

    class TriageProvider(E2EStubProvider):
        def __init__(self):
            self.calls = 0

        async def chat_completion(self, messages, **kwargs):
            self.calls += 1
            return json.dumps({
                "recommendations": [
                    {"user_id": str(uuid.uuid4()), "name": "虚构成员", "score": 100, "reason": "不应保留"},
                    {"user_id": project_owner_id, "name": "模型错误姓名", "score": 91, "reason": "负责过相似模块"},
                ],
                "best_match": str(uuid.uuid4()),
                "suggested_type": "bug",
                "type_reason": "描述中包含可复现故障",
                "suggested_priority": "high",
                "priority_reason": "影响主要流程",
            }, ensure_ascii=False)

        async def stream_completion(self, messages, **kwargs):
            yield ""

    provider = TriageProvider()
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)
    async with await _client(committed_api) as client:
        item = await _create_item(client, seed_project.id, title="登录请求失败")
        created = await client.post(f"/api/v1/work-items/{item['id']}/ai/triage-drafts")
        assert created.status_code == 200, created.text
        draft = created.json()
        assert draft["kind"] == "work_item_triage"
        assert [row["user_id"] for row in draft["payload"]["recommendations"]] == [project_owner_id]
        assert draft["payload"]["recommendations"][0]["name"] == project_owner_name
        assert draft["payload"]["suggestions"]["owner_id"]["value"] == project_owner_id

        unchanged = await client.get(f"/api/v1/work-items/{item['id']}")
        assert unchanged.json()["type"] == "requirement"
        assert unchanged.json()["priority"] == "medium"
        assert unchanged.json()["owner_id"] is None

        invalid_review = await client.put(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/triage",
            json={"expected_revision": draft["revision"], "owner_id": str(uuid.uuid4())},
        )
        assert invalid_review.status_code == 422

        reviewed = await client.put(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/triage",
            json={
                "expected_revision": draft["revision"],
                "owner_id": project_owner_id,
                "type": "bug",
                "priority": "high",
            },
        )
        assert reviewed.status_code == 200, reviewed.text
        request = {
            "decision": "accept",
            "expected_revision": reviewed.json()["revision"],
            "selected_fields": ["owner_id", "type", "priority"],
            "operation_id": "triage-once",
        }
        adopted = await client.post(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/triage/decision",
            json=request,
        )
        assert adopted.status_code == 200, adopted.text
        assert adopted.json()["work_item"]["owner_id"] == project_owner_id
        assert adopted.json()["work_item"]["type"] == "bug"
        assert adopted.json()["work_item"]["priority"] == "high"
        replay = await client.post(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/triage/decision",
            json=request,
        )
        assert replay.status_code == 200, replay.text
        assert replay.json()["result"]["replayed"] is True
        assert replay.json()["work_item"]["revision"] == adopted.json()["work_item"]["revision"]
    assert provider.calls == 1


@pytest.mark.asyncio
async def test_triage_feature_disable_and_stale_source_block_model_or_adoption(
    committed_api, db_session, seed_project
):
    class CountingProvider(E2EStubProvider):
        def __init__(self):
            self.calls = 0

        async def chat_completion(self, messages, **kwargs):
            self.calls += 1
            return json.dumps({"recommendations": []})

        async def stream_completion(self, messages, **kwargs):
            yield ""

    provider = CountingProvider()
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)
    async with await _client(committed_api) as client:
        item = await _create_item(client, seed_project.id)
        seed_project.ai_settings = {"enabled_features": {"work_item.triage": False}}
        await db_session.commit()
        disabled = await client.post(f"/api/v1/work-items/{item['id']}/ai/triage-drafts")
        assert disabled.status_code == 403
        assert disabled.json()["detail"]["code"] == "ai_feature_disabled"
        assert provider.calls == 0

        seed_project.ai_settings = {"enabled_features": {"work_item.triage": True}}
        await db_session.commit()
        created = await client.post(f"/api/v1/work-items/{item['id']}/ai/triage-drafts")
        assert created.status_code == 200, created.text
        draft = created.json()
        updated = await client.put(
            f"/api/v1/work-items/{item['id']}",
            json={"title": "事项已被其他人修改", "expected_revision": item["revision"]},
        )
        assert updated.status_code == 200, updated.text
        stale = await client.post(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/triage/decision",
            json={
                "decision": "accept",
                "expected_revision": draft["revision"],
                "selected_fields": ["priority"],
                "operation_id": "triage-stale",
            },
        )
        assert stale.status_code == 409, stale.text
        persisted = await db_session.get(AIDraft, uuid.UUID(draft["id"]))
        assert persisted is not None and persisted.status == "pending"
        assert provider.calls == 1


@pytest.mark.asyncio
async def test_new_bug_split_assigns_types_but_reviewed_illegal_types_are_rejected(
    db_session, committed_api, seed_project, ai_requirement_stub
):
    from evals.artifacts import existing_artifact
    saved = existing_artifact('docs/verification/2026-10-02-rw03-final-frozen-core.json')
    if saved is None:
        pytest.skip('未提交的评测工件缺失：2026-10-02-rw03-final-frozen-core.json')
    report = json.loads(saved.read_text())
    original = next(row['output'] for row in report['cases'] if row['case_id'] == 'split-22')

    async def captured_completion(messages, **kwargs):
        return json.dumps(original)

    ai_requirement_stub.chat_completion = captured_completion
    async with await _client(committed_api) as client:
        parent = await _create_item(client, seed_project.id, item_type='bug', title='保存工时返回500')
        response = await client.post(f"/api/v1/work-items/{parent['id']}/ai/decomposition-drafts", json={'mode': 'children'})
        assert response.status_code == 200, response.text
        draft = response.json()
        assert [i['type'] for i in draft['payload']['items']] == ['subtask', 'subtask']
        assert draft['payload']['generation']['original_candidate'] == original
        reviewed = await client.put(f"/api/v1/work-items/ai-drafts/{draft['id']}/decomposition", json={'expected_revision': draft['revision'], 'items': original['items']})
        assert reviewed.status_code == 422
        children = await db_session.scalars(select(WorkItem).where(WorkItem.parent_id == uuid.UUID(parent['id'])))
        assert list(children) == []


@pytest.mark.asyncio
async def test_v2_refinement_review_invalidates_support_and_adopts_human_text(
    db_session, committed_api, seed_project, ai_requirement_stub, monkeypatch
):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings().ai, 'requirement_generation_v2', True)
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=ai_requirement_stub)
    async with await _client(committed_api) as client:
        item = await _create_item(client, seed_project.id, title='用户可切换主题')
        response = await client.post(f"/api/v1/work-items/{item['id']}/ai/refinement-drafts")
        assert response.status_code == 200, response.text
        draft = response.json()
        assert draft['payload_schema_version'] == 2
        suggestion = draft['payload']['suggestions']['acceptance_criteria']
        assert suggestion['provenance']['review_status'] == 'model_claim'
        suggestion['value'] = '人工确认的主题呈现方式'
        reviewed = await client.put(f"/api/v1/work-items/ai-drafts/{draft['id']}/refinement", json={'expected_revision': draft['revision'], 'suggestions': {'acceptance_criteria': suggestion}})
        assert reviewed.status_code == 200, reviewed.text
        assert reviewed.json()['payload']['suggestions']['acceptance_criteria']['provenance']['review_status'] == 'human_edited'
        decision = await client.post(f"/api/v1/work-items/ai-drafts/{draft['id']}/refinement/decision", json={'decision': 'accept', 'expected_revision': reviewed.json()['revision'], 'selected_fields': ['acceptance_criteria']})
        assert decision.status_code == 200, decision.text
        assert decision.json()['work_item']['acceptance_criteria'] == suggestion['value']


@pytest.mark.asyncio
async def test_v2_invalid_quote_is_502_without_persisting_any_draft(
    db_session, committed_api, seed_project, ai_requirement_stub, monkeypatch
):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings().ai, 'requirement_generation_v2', True)
    async def invalid(messages, **kwargs):
        return json.dumps({'protocol_version': 2, 'source_facts': [{'id': 'f1', 'quote': '不存在的来源'}], 'suggestions': {'acceptance_criteria': {'criteria': [{'text': '伪造要求', 'fact_ids': ['f1'], 'certainty': 'fact', 'reason': '伪造'}]}}})
    ai_requirement_stub.chat_completion = invalid
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=ai_requirement_stub)
    async with await _client(committed_api) as client:
        item = await _create_item(client, seed_project.id)
        response = await client.post(f"/api/v1/work-items/{item['id']}/ai/refinement-drafts")
        assert response.status_code == 502, response.text
        drafts = await db_session.scalars(select(AIDraft).where(AIDraft.source_ref == f"work_item:{item['id']}"))
        assert list(drafts) == []


@pytest.mark.asyncio
async def test_v2_source_changed_during_first_response_stops_content_repair(
    db_session, committed_api, seed_project, ai_requirement_stub, monkeypatch
):
    from sqlalchemy import update
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings().ai, 'requirement_generation_v2', True)
    monkeypatch.setattr(get_settings().ai, 'requirement_repair_enabled', True)
    calls = 0
    item_id = None
    original = ai_requirement_stub.chat_completion
    async def concurrent_update(messages, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            await db_session.execute(update(WorkItem).where(WorkItem.id == item_id).values(title='来源已被并发修改', revision=WorkItem.revision + 1).execution_options(synchronize_session=False))
            return '{}'
        return await original(messages[:2], **kwargs)
    ai_requirement_stub.chat_completion = concurrent_update
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=ai_requirement_stub)
    async with await _client(committed_api) as client:
        item = await _create_item(client, seed_project.id, title='用户可切换主题')
        item_id = uuid.UUID(item['id'])
        response = await client.post(f"/api/v1/work-items/{item['id']}/ai/refinement-drafts")
        assert response.status_code == 409, response.text
        assert calls == 1
        drafts = await db_session.scalars(select(AIDraft).where(AIDraft.source_ref == f"work_item:{item['id']}"))
        assert list(drafts) == []


@pytest.mark.asyncio
async def test_triage_six_fields_create_review_and_adopt(db_session, committed_api, seed_project, seed_user):
    """R4-T01: component/label/parent suggestions flow through review and adoption."""
    from app.models.component import Component, WorkItemComponent
    from app.models.label import Label

    project_owner_id = str(seed_user.id)
    component = Component(project_id=seed_project.id, name='登录模块')
    db_session.add(component)
    other_component = Component(project_id=seed_project.id, name='导出模块')
    db_session.add(other_component)
    label = Label(project_id=seed_project.id, name='线上问题', name_lower='线上问题')
    db_session.add(label)
    epic = WorkItem(project_id=seed_project.id, number=2, reporter_id=seed_user.id,
                    title='账号体系史诗', type='epic', status='needs_triage', priority='high')
    db_session.add(epic)
    await db_session.flush()

    class SixFieldProvider(E2EStubProvider):
        async def chat_completion(self, messages, **kwargs):
            return json.dumps({
                'recommendations': [
                    {'user_id': project_owner_id, 'name': '项目负责人', 'score': 90, 'reason': '项目负责人'},
                ],
                'best_match': project_owner_id,
                'suggested_type': 'bug',
                'type_reason': '描述中包含可复现故障',
                'suggested_priority': 'high',
                'priority_reason': '影响主要流程',
                'suggested_component_id': str(component.id),
                'component_reason': '登录相关故障属于登录模块',
                'suggested_label_ids': [str(label.id)],
                'label_reason': '线上故障',
                'suggested_parent_id': str(epic.id),
                'parent_reason': '归属账号体系史诗',
            }, ensure_ascii=False)

    provider = SixFieldProvider()
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)
    async with await _client(committed_api) as client:
        item = await _create_item(client, seed_project.id, title='登录验证码不生效')
        created = await client.post(f"/api/v1/work-items/{item['id']}/ai/triage-drafts")
        assert created.status_code == 200, created.text
        draft = created.json()
        suggestions = draft['payload']['suggestions']
        assert suggestions['component_id']['value'] == str(component.id)
        assert suggestions['component_id']['reason']
        assert suggestions['label_ids']['value'] == [str(label.id)]
        assert suggestions['parent_id']['value'] == str(epic.id)
        options = draft['payload']['options']
        assert {row['name'] for row in options['components']} == {'登录模块', '导出模块'}
        assert options['labels'][0]['name'] == '线上问题'
        assert options['parents'][0]['title'] == '账号体系史诗'

        reviewed = await client.put(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/triage",
            json={
                'expected_revision': draft['revision'],
                'owner_id': project_owner_id,
                'type': 'bug',
                'priority': 'high',
                'component_id': str(other_component.id),
                'label_ids': [str(label.id)],
                'parent_id': str(epic.id),
            },
        )
        assert reviewed.status_code == 200, reviewed.text
        adopted = await client.post(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/triage/decision",
            json={
                'decision': 'accept',
                'expected_revision': reviewed.json()['revision'],
                'selected_fields': ['owner_id', 'type', 'priority', 'component_id', 'label_ids', 'parent_id'],
                'operation_id': 'triage-six-fields',
            },
        )
        assert adopted.status_code == 200, adopted.text
        work_item = adopted.json()['work_item']
        assert work_item['type'] == 'bug'
        assert work_item['parent_id'] == str(epic.id)
        links = (await db_session.scalars(
            select(WorkItemComponent).where(WorkItemComponent.work_item_id == uuid.UUID(item['id']))
        )).all()
        assert [str(row.component_id) for row in links] == [str(other_component.id)]
        await db_session.refresh(await db_session.get(WorkItem, uuid.UUID(item['id'])))
        refreshed = await db_session.get(WorkItem, uuid.UUID(item['id']))
        assert [label_row.name for label_row in refreshed.labels] == ['线上问题']


@pytest.mark.asyncio
async def test_triage_rejects_off_project_component_label_and_bad_parent(db_session, committed_api, seed_project, seed_user):
    """R4-T01: candidates outside the project are filtered at creation and blocked at adoption."""
    from app.models.component import Component
    from app.models.label import Label
    from app.models.project import Project
    other_project = Project(name='Other', key=f'O{uuid.uuid4().hex[:6].upper()}', owner_id=seed_user.id)
    db_session.add(other_project)
    await db_session.flush()
    off_component = Component(project_id=other_project.id, name='外部组件')
    off_label = Label(project_id=other_project.id, name='外部标签', name_lower='外部标签')
    db_session.add_all([off_component, off_label])
    story = WorkItem(project_id=seed_project.id, number=3, reporter_id=seed_user.id,
                     title='普通故事', type='story', status='needs_triage', priority='medium')
    db_session.add(story)
    await db_session.flush()
    off_component_id = str(off_component.id)
    off_label_id = str(off_label.id)

    class OffProjectProvider(E2EStubProvider):
        async def chat_completion(self, messages, **kwargs):
            return json.dumps({
                'recommendations': [],
                'best_match': None,
                'suggested_type': 'requirement',
                'type_reason': 'r',
                'suggested_priority': 'medium',
                'priority_reason': 'r',
                'suggested_component_id': off_component_id,
                'component_reason': '越权候选',
                'suggested_label_ids': [off_label_id],
                'label_reason': '越权候选',
                'suggested_parent_id': str(story.id),
                'parent_reason': 'requirement 不能挂在 story 下，应被过滤',
            }, ensure_ascii=False)

    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=OffProjectProvider())
    async with await _client(committed_api) as client:
        item = await _create_item(client, seed_project.id, title='导出报表失败')
        created = await client.post(f"/api/v1/work-items/{item['id']}/ai/triage-drafts")
        assert created.status_code == 200, created.text
        draft = created.json()
        suggestions = draft['payload']['suggestions']
        assert suggestions['component_id']['value'] is None
        assert suggestions['label_ids']['value'] == []
        assert suggestions['parent_id']['value'] is None

        reviewed = await client.put(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/triage",
            json={'expected_revision': draft['revision'], 'component_id': off_component_id},
        )
        assert reviewed.status_code == 422

        # Forged suggestions cannot be adopted either. Forge AFTER the failed
        # review: its 422 rolls the session back and would drop an earlier edit.
        payload = dict(draft['payload'])
        payload['suggestions'] = dict(suggestions)
        payload['suggestions']['component_id'] = {'value': off_component_id, 'reason': '伪造'}
        payload['suggestions']['label_ids'] = {'value': [off_label_id], 'reason': '伪造'}
        from sqlalchemy import update as sa_update
        await db_session.execute(
            sa_update(AIDraft).where(AIDraft.id == uuid.UUID(draft['id']))
            .values(payload=payload).execution_options(synchronize_session=False)
        )
        await db_session.flush()
        adopted = await client.post(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/triage/decision",
            json={
                'decision': 'accept',
                'expected_revision': draft['revision'],
                'selected_fields': ['component_id', 'label_ids'],
                'operation_id': 'triage-off-project',
            },
        )
        assert adopted.status_code == 422


@pytest.mark.asyncio
async def test_triage_adopts_only_owner_when_other_fields_have_no_candidates(
    db_session, committed_api, seed_project, seed_user
):
    """R6-T03: a field with no candidate must not be sent; owner-only adoption
    writes exactly the owner field and bumps the revision by one."""
    project_owner_id = str(seed_user.id)

    class OwnerOnlyProvider(E2EStubProvider):
        async def chat_completion(self, messages, **kwargs):
            return json.dumps({
                'recommendations': [
                    {'user_id': project_owner_id, 'name': '项目负责人', 'score': 90, 'reason': '项目负责人'},
                ],
                'best_match': project_owner_id,
                'suggested_type': 'bug',
                'type_reason': '描述中包含可复现故障',
                'suggested_priority': 'high',
                'priority_reason': '影响主要流程',
                'suggested_component_id': None,
                'component_reason': '',
                'suggested_label_ids': [],
                'label_reason': '',
                'suggested_parent_id': None,
                'parent_reason': '',
            }, ensure_ascii=False)

    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=OwnerOnlyProvider())
    async with await _client(committed_api) as client:
        item = await _create_item(client, seed_project.id, title='登录验证码不生效')
        before_revision = item['revision']
        created = await client.post(f"/api/v1/work-items/{item['id']}/ai/triage-drafts")
        assert created.status_code == 200, created.text
        draft = created.json()
        assert draft['payload']['options']['components'] == []
        assert draft['payload']['options']['labels'] == []
        assert draft['payload']['options']['parents'] == []

        # Only the owner field is reviewed and adopted — no component_id /
        # label_ids / parent_id may be sent (they would be rejected with 422).
        # Submitting a no-candidate field is refused with an explicit 422 while
        # the draft is still pending.
        refused = await client.put(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/triage",
            json={'expected_revision': draft['revision'], 'component_id': None},
        )
        assert refused.status_code == 422
        assert '组件候选' in str(refused.json()['detail'])
        from app.models.component import WorkItemComponent
        assert list((await db_session.scalars(
            select(WorkItemComponent).where(WorkItemComponent.work_item_id == uuid.UUID(item['id']))
        )).all()) == []

        reviewed = await client.put(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/triage",
            json={'expected_revision': draft['revision'], 'owner_id': project_owner_id},
        )
        assert reviewed.status_code == 200, reviewed.text
        adopted = await client.post(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/triage/decision",
            json={
                'decision': 'accept',
                'expected_revision': reviewed.json()['revision'],
                'selected_fields': ['owner_id'],
                'operation_id': 'triage-owner-only',
            },
        )
        assert adopted.status_code == 200, adopted.text
        work_item = adopted.json()['work_item']
        assert work_item['owner_id'] == project_owner_id
        # Every unselected field keeps its original value.
        assert work_item['type'] == 'requirement'
        assert work_item['priority'] == 'medium'
        assert work_item['revision'] == before_revision + 1


@pytest.mark.asyncio
async def test_triage_adopts_only_component_and_leaves_owner_unset(
    db_session, committed_api, seed_project, seed_user
):
    """R6-T03: component-only adoption changes the component and nothing else."""
    from app.models.component import Component, WorkItemComponent

    component = Component(project_id=seed_project.id, name='登录模块')
    db_session.add(component)
    await db_session.flush()

    class ComponentOnlyProvider(E2EStubProvider):
        async def chat_completion(self, messages, **kwargs):
            return json.dumps({
                'recommendations': [],
                'best_match': None,
                'suggested_type': None,
                'type_reason': '',
                'suggested_priority': None,
                'priority_reason': '',
                'suggested_component_id': str(component.id),
                'component_reason': '登录相关故障属于登录模块',
                'suggested_label_ids': [],
                'label_reason': '',
                'suggested_parent_id': None,
                'parent_reason': '',
            }, ensure_ascii=False)

    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=ComponentOnlyProvider())
    async with await _client(committed_api) as client:
        item = await _create_item(client, seed_project.id, title='登录验证码不生效')
        before_revision = item['revision']
        created = await client.post(f"/api/v1/work-items/{item['id']}/ai/triage-drafts")
        assert created.status_code == 200, created.text
        draft = created.json()
        assert draft['payload']['recommendations'] == []

        reviewed = await client.put(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/triage",
            json={'expected_revision': draft['revision'], 'component_id': str(component.id)},
        )
        assert reviewed.status_code == 200, reviewed.text
        adopted = await client.post(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/triage/decision",
            json={
                'decision': 'accept',
                'expected_revision': reviewed.json()['revision'],
                'selected_fields': ['component_id'],
                'operation_id': 'triage-component-only',
            },
        )
        assert adopted.status_code == 200, adopted.text
        work_item = adopted.json()['work_item']
        # The component link is not a work-item column, so the documented CAS
        # rule ("changes that change nothing keep the revision untouched")
        # leaves the revision alone while every field stays as it was.
        assert work_item['revision'] == before_revision
        assert work_item['owner_id'] is None
        assert work_item['type'] == 'requirement'
        assert work_item['priority'] == 'medium'
        links = (await db_session.scalars(
            select(WorkItemComponent).where(WorkItemComponent.work_item_id == uuid.UUID(item['id']))
        )).all()
        assert [str(row.component_id) for row in links] == [str(component.id)]


@pytest.mark.asyncio
async def test_triage_adopts_all_six_fields_with_one_revision_bump(
    db_session, committed_api, seed_project, seed_user
):
    """R6-T03: adopting every candidate field writes all values in one revision."""
    from app.models.component import Component, WorkItemComponent
    from app.models.label import Label

    project_owner_id = str(seed_user.id)
    component = Component(project_id=seed_project.id, name='登录模块')
    label = Label(project_id=seed_project.id, name='线上问题', name_lower='线上问题')
    epic = WorkItem(project_id=seed_project.id, number=7, reporter_id=seed_user.id,
                    title='账号体系史诗', type='epic', status='needs_triage', priority='high')
    db_session.add_all([component, label, epic])
    await db_session.flush()

    class AllFieldsProvider(E2EStubProvider):
        async def chat_completion(self, messages, **kwargs):
            return json.dumps({
                'recommendations': [
                    {'user_id': project_owner_id, 'name': '项目负责人', 'score': 95, 'reason': '项目负责人'},
                ],
                'best_match': project_owner_id,
                'suggested_type': 'bug',
                'type_reason': '可复现故障',
                'suggested_priority': 'high',
                'priority_reason': '影响主要流程',
                'suggested_component_id': str(component.id),
                'component_reason': '登录相关',
                'suggested_label_ids': [str(label.id)],
                'label_reason': '线上故障',
                'suggested_parent_id': str(epic.id),
                'parent_reason': '归属账号体系史诗',
            }, ensure_ascii=False)

    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=AllFieldsProvider())
    async with await _client(committed_api) as client:
        item = await _create_item(client, seed_project.id, title='登录验证码不生效')
        before_revision = item['revision']
        created = await client.post(f"/api/v1/work-items/{item['id']}/ai/triage-drafts")
        assert created.status_code == 200, created.text
        draft = created.json()
        reviewed = await client.put(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/triage",
            json={
                'expected_revision': draft['revision'],
                'owner_id': project_owner_id,
                'type': 'bug',
                'priority': 'high',
                'component_id': str(component.id),
                'label_ids': [str(label.id)],
                'parent_id': str(epic.id),
            },
        )
        assert reviewed.status_code == 200, reviewed.text
        adopted = await client.post(
            f"/api/v1/work-items/ai-drafts/{draft['id']}/triage/decision",
            json={
                'decision': 'accept',
                'expected_revision': reviewed.json()['revision'],
                'selected_fields': ['owner_id', 'type', 'priority', 'component_id', 'label_ids', 'parent_id'],
                'operation_id': 'triage-all-six',
            },
        )
        assert adopted.status_code == 200, adopted.text
        work_item = adopted.json()['work_item']
        assert (work_item['owner_id'], work_item['type'], work_item['priority']) == (project_owner_id, 'bug', 'high')
        assert work_item['parent_id'] == str(epic.id)
        assert work_item['revision'] == before_revision + 1
        links = (await db_session.scalars(
            select(WorkItemComponent).where(WorkItemComponent.work_item_id == uuid.UUID(item['id']))
        )).all()
        assert [str(row.component_id) for row in links] == [str(component.id)]
        refreshed = await db_session.get(WorkItem, uuid.UUID(item['id']))
        assert [row.name for row in refreshed.labels] == ['线上问题']
