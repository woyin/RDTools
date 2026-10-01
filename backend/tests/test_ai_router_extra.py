"""Extra AI router tests.

Covers endpoint branches missing from test_ai_router.py:
- /split, /brainstorm, /generate-test-cases, /chat
- requirement/work-item ID fetch helpers (_fetch_requirement_text,
  _fetch_work_item_text)
- project-context branches of /suggest-schedule, /detect-risks,
  /analyze-dependencies
- sprint-context branch of /retrospective
- /stream with an explicit model override

All AIService methods are replaced by a fake through the get_ai_service
dependency override, so no provider/network calls happen.
"""

import json
import uuid
from datetime import date
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.ai.service import get_ai_service
from app.main import app
from app.models.sprint import Sprint, SprintItem
from app.models.work_item import WorkItem

BASE = "/api/v1/ai"

SERVICE_METHODS = [
    "split_requirement",
    "brainstorm_requirement",
    "generate_test_cases",
    "analyze_requirement",
    "decompose_requirement",
    "generate_stories",
    "generate_test_plan",
    "analyze_test_coverage",
    "generate_acceptance_checklist",
    "verify_acceptance",
    "generate_acceptance_report",
    "suggest_schedule",
    "detect_risks",
    "predict_completion",
    "retrospective",
    "analyze_dependencies",
]


class FakeStreamProvider:
    """Provider double that records stream_completion arguments."""

    def __init__(self) -> None:
        self.last_messages: list[dict] | None = None
        self.last_kwargs: dict | None = None

    async def stream_completion(self, messages, **kwargs):
        self.last_messages = messages
        self.last_kwargs = kwargs
        yield "你好"
        yield "世界"

    async def chat_completion(self, messages, **kwargs):
        self.last_messages = messages
        self.last_kwargs = kwargs
        return json.dumps({"assignments": [], "risks": []}, ensure_ascii=False)


class FakeAIService:
    """Service double: deterministic payloads, no provider access."""

    def __init__(self) -> None:
        self.provider = FakeStreamProvider()
        for name in SERVICE_METHODS:
            setattr(self, name, AsyncMock(return_value={"ok": name}))
        self.chat = AsyncMock(return_value="chat-reply")


@pytest.fixture
def fake_service(app_client):
    svc = FakeAIService()

    def _override():
        return svc

    app.dependency_overrides[get_ai_service] = _override
    yield svc
    app.dependency_overrides.pop(get_ai_service, None)


@pytest_asyncio.fixture
async def seed_work_item(db_session, seed_project):
    wi = WorkItem(
        project_id=seed_project.id,
        title="用户登录",
        description="实现登录功能",
        type="task",
        status="in_progress",
        priority="high",
        acceptance_criteria="登录成功跳转首页",
        due_date=date(2026, 3, 1),
        completion_percentage=40.0,
    )
    db_session.add(wi)
    await db_session.flush()
    await db_session.refresh(wi)
    return wi


@pytest_asyncio.fixture
async def seed_requirement(db_session, seed_project, seed_user):
    # JR-M08: requirements are requirement-kind work items.
    req = WorkItem(
        project_id=seed_project.id,
        title="登录需求",
        description="支持账号密码登录",
        type="story",
        requirement_kind="functional",
        status="needs_triage",
        priority="high",
        acceptance_criteria="AC-1",
        reporter_id=seed_user.id,
        revision=1,
    )
    db_session.add(req)
    await db_session.flush()
    await db_session.refresh(req)
    return req


@pytest_asyncio.fixture
async def seed_sprint(db_session, seed_project):
    sprint = Sprint(
        project_id=seed_project.id,
        name="Sprint 1",
        goal="交付登录功能",
        status="active",
        start_date=date(2026, 1, 1),
        end_date=date(2026, 1, 14),
    )
    db_session.add(sprint)
    await db_session.flush()
    # JR-M09: sprint items are membership rows; points live on the work item.
    wi = WorkItem(
        title="登录任务",
        project_id=seed_project.id,
        reporter_id=seed_project.owner_id,
        type="task",
        status="needs_triage",
        story_points=3,
    )
    db_session.add(wi)
    await db_session.flush()
    db_session.add(SprintItem(sprint_id=sprint.id, work_item_id=wi.id))
    await db_session.flush()
    await db_session.refresh(sprint)
    return sprint


async def _post(app_client, path: str, payload: dict):
    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://testserver"
    ) as client:
        return await client.post(path, json=payload)


# ---------------------------------------------------------------------------
# Simple endpoints without IDs
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_split_passes_text_and_type(app_client, fake_service):
    resp = await _post(
        app_client,
        f"{BASE}/split",
        {"requirement_text": "一个大需求", "requirement_type": "bug"},
    )
    assert resp.status_code == 200
    assert resp.json() == {"ok": "split_requirement"}
    fake_service.split_requirement.assert_awaited_once_with("一个大需求", "bug")


@pytest.mark.asyncio
async def test_brainstorm_appends_context(app_client, fake_service):
    resp = await _post(
        app_client,
        f"{BASE}/brainstorm",
        {"requirement_text": "主题A", "context": "背景B"},
    )
    assert resp.status_code == 200
    assert resp.json() == {"ok": "brainstorm_requirement"}
    topic = fake_service.brainstorm_requirement.await_args.args[0]
    assert "主题A" in topic
    assert "背景B" in topic


@pytest.mark.asyncio
async def test_generate_test_cases_passes_test_type(app_client, fake_service):
    resp = await _post(
        app_client,
        f"{BASE}/generate-test-cases",
        {"requirement_text": "登录功能", "test_type": "boundary"},
    )
    assert resp.status_code == 200
    assert resp.json() == {"ok": "generate_test_cases"}
    fake_service.generate_test_cases.assert_awaited_once_with(
        "登录功能", "boundary"
    )


@pytest.mark.asyncio
async def test_chat_returns_project_scoped_ai_response(app_client, fake_service, seed_project):
    resp = await _post(
        app_client,
        f"{BASE}/chat",
        {
            "project_id": str(seed_project.id),
            "messages": [{"role": "user", "content": "hi"}],
        },
    )
    assert resp.status_code == 200
    assert resp.json() == {"content": '{"assignments": [], "risks": []}', "citations": []}
    assert fake_service.provider.last_messages[0]["role"] == "system"
    assert str(seed_project.id) in fake_service.provider.last_messages[0]["content"]


# ---------------------------------------------------------------------------
# Requirement-ID fetch branches
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_analyze_requirement_fetches_requirement_text(
    app_client, fake_service, seed_requirement
):
    resp = await _post(
        app_client,
        f"{BASE}/analyze-requirement",
        {
            "requirement_id": str(seed_requirement.id),
            "analysis_types": ["completeness"],
        },
    )
    assert resp.status_code == 200
    text = fake_service.analyze_requirement.await_args.args[0]
    assert "标题: 登录需求" in text
    assert "描述: 支持账号密码登录" in text
    assert "类型: functional" in text
    assert "优先级: high" in text
    assert "验收标准: AC-1" in text


@pytest.mark.asyncio
async def test_decompose_requirement_with_id(
    app_client, fake_service, seed_requirement
):
    resp = await _post(
        app_client,
        f"{BASE}/decompose-requirement",
        {"requirement_id": str(seed_requirement.id), "strategy": "vertical"},
    )
    assert resp.status_code == 200
    text = fake_service.decompose_requirement.await_args.args[0]
    assert "登录需求" in text
    fake_service.decompose_requirement.assert_awaited_once_with(
        text, "vertical"
    )


@pytest.mark.asyncio
async def test_generate_stories_with_id(
    app_client, fake_service, seed_requirement
):
    resp = await _post(
        app_client,
        f"{BASE}/generate-stories",
        {"requirement_id": str(seed_requirement.id)},
    )
    assert resp.status_code == 200
    text = fake_service.generate_stories.await_args.args[0]
    assert "登录需求" in text


@pytest.mark.asyncio
async def test_generate_test_plan_with_id(
    app_client, fake_service, seed_requirement
):
    resp = await _post(
        app_client,
        f"{BASE}/generate-test-plan",
        {"requirement_id": str(seed_requirement.id)},
    )
    assert resp.status_code == 200
    text = fake_service.generate_test_plan.await_args.args[0]
    assert "登录需求" in text


@pytest.mark.asyncio
async def test_analyze_test_coverage_with_id(
    app_client, fake_service, seed_requirement
):
    resp = await _post(
        app_client,
        f"{BASE}/analyze-test-coverage",
        {"requirement_id": str(seed_requirement.id)},
    )
    assert resp.status_code == 200
    text = fake_service.analyze_test_coverage.await_args.args[0]
    assert "登录需求" in text


@pytest.mark.asyncio
async def test_missing_requirement_falls_back_to_raw_id(
    app_client, fake_service
):
    missing_id = str(uuid.uuid4())
    resp = await _post(
        app_client,
        f"{BASE}/analyze-requirement",
        {"requirement_id": missing_id},
    )
    assert resp.status_code == 200
    fake_service.analyze_requirement.assert_awaited_once_with(
        missing_id, None
    )


@pytest.mark.asyncio
async def test_missing_work_item_falls_back_to_raw_id(
    app_client, fake_service
):
    missing_id = str(uuid.uuid4())
    resp = await _post(
        app_client,
        f"{BASE}/acceptance-report",
        {"work_item_id": missing_id},
    )
    assert resp.status_code == 200
    fake_service.generate_acceptance_report.assert_awaited_once_with(missing_id)


# ---------------------------------------------------------------------------
# Work-item-ID fetch branches
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_acceptance_checklist_fetches_work_item_text(
    app_client, fake_service, seed_work_item
):
    resp = await _post(
        app_client,
        f"{BASE}/generate-acceptance-checklist",
        {"work_item_id": str(seed_work_item.id)},
    )
    assert resp.status_code == 200
    text = fake_service.generate_acceptance_checklist.await_args.args[0]
    assert "标题: 用户登录" in text
    assert "描述: 实现登录功能" in text
    assert "类型: task" in text
    assert "状态: in_progress" in text
    assert "优先级: high" in text
    assert "验收标准: 登录成功跳转首页" in text
    assert "截止日期: 2026-03-01" in text
    assert "完成百分比: 40.0%" in text


@pytest.mark.asyncio
async def test_verify_acceptance_with_work_item_id(
    app_client, fake_service, seed_work_item
):
    resp = await _post(
        app_client,
        f"{BASE}/verify-acceptance",
        {
            "work_item_id": str(seed_work_item.id),
            "acceptance_criteria": ["AC-1"],
        },
    )
    assert resp.status_code == 200
    args = fake_service.verify_acceptance.await_args.args
    assert "用户登录" in args[0]
    assert args[1] == ["AC-1"]


@pytest.mark.asyncio
async def test_acceptance_report_with_work_item_id(
    app_client, fake_service, seed_work_item
):
    resp = await _post(
        app_client,
        f"{BASE}/acceptance-report",
        {"work_item_id": str(seed_work_item.id)},
    )
    assert resp.status_code == 200
    text = fake_service.generate_acceptance_report.await_args.args[0]
    assert "用户登录" in text


@pytest.mark.asyncio
async def test_predict_completion_with_target_id(
    app_client, fake_service, seed_work_item
):
    resp = await _post(
        app_client,
        f"{BASE}/predict-completion",
        {"target_id": str(seed_work_item.id)},
    )
    assert resp.status_code == 200
    text = fake_service.predict_completion.await_args.args[0]
    assert "用户登录" in text


# ---------------------------------------------------------------------------
# Project-context branches
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_suggest_schedule_with_project_context(
    app_client, fake_service, seed_work_item
):
    resp = await _post(
        app_client,
        f"{BASE}/suggest-schedule",
        {"project_id": str(seed_work_item.project_id)},
    )
    assert resp.status_code == 200
    prompt = fake_service.provider.last_messages[-1]["content"]
    assert "用户登录" in prompt
    assert "capacity_story_points" in prompt


@pytest.mark.asyncio
async def test_detect_risks_with_project_context(
    app_client, fake_service, seed_work_item
):
    resp = await _post(
        app_client,
        f"{BASE}/detect-risks",
        {"project_id": str(seed_work_item.project_id)},
    )
    assert resp.status_code == 200
    ctx_json = fake_service.detect_risks.await_args.args[0]
    parsed = json.loads(ctx_json)
    assert parsed["statistics"]["work_item_count"] == 1


@pytest.mark.asyncio
async def test_analyze_dependencies_with_project_context(
    app_client, fake_service, seed_work_item
):
    resp = await _post(
        app_client,
        f"{BASE}/analyze-dependencies",
        {"project_id": str(seed_work_item.project_id)},
    )
    assert resp.status_code == 200
    items_json = fake_service.analyze_dependencies.await_args.args[0]
    assert "用户登录" in items_json


# ---------------------------------------------------------------------------
# Sprint-context branch
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_retrospective_with_sprint_context(
    app_client, fake_service, seed_sprint
):
    resp = await _post(
        app_client,
        f"{BASE}/retrospective",
        {"sprint_id": str(seed_sprint.id)},
    )
    assert resp.status_code == 410
    fake_service.retrospective.assert_not_awaited()


# ---------------------------------------------------------------------------
# Streaming with explicit model
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_stream_with_model_override(app_client, fake_service):
    resp = await _post(
        app_client,
        f"{BASE}/stream",
        {
            "messages": [{"role": "user", "content": "hello"}],
            "model": "custom-model",
        },
    )
    assert resp.status_code == 200
    body = resp.text
    assert '"content": "你好"' in body
    assert '"content": "世界"' in body
    assert "data: [DONE]" in body
    # The system prompt is prepended and the model kwarg forwarded.
    assert fake_service.provider.last_messages[0]["role"] == "system"
    assert fake_service.provider.last_kwargs == {"model": "custom-model"}


@pytest.mark.asyncio
async def test_stream_without_model_passes_no_kwargs(app_client, fake_service):
    resp = await _post(
        app_client,
        f"{BASE}/stream",
        {"messages": [{"role": "user", "content": "hello"}]},
    )
    assert resp.status_code == 200
    assert fake_service.provider.last_kwargs == {}
