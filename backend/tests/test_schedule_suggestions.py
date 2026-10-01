"""Persisted, reviewable AI schedule suggestions (D11)."""

import json
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.ai.schedule_drafts import (
    collect_schedule_candidates,
    flag_unverifiable_assignments,
    normalize_schedule_suggestion,
)
from app.work_items.access import WorkItemPrincipal
from app.ai.providers.base import AIProvider
from app.ai.service import AIService, get_ai_service
from app.main import app
from app.models.ai_schedule import AIScheduleSuggestion
from app.models.project import Project
from app.models.user import User


class _StubProvider(AIProvider):
    async def chat_completion(self, messages, **kwargs):
        return json.dumps({
            "assignments": [
                {"item_id": "in-candidates", "executor": "alice"},
                {"item_id": "hallucinated-id", "executor": "bob"},
            ],
            "risks": ["容量不足"],
            "warnings": ["两位候选人无历史速率"],
        })

    async def stream_completion(self, messages, **kwargs):
        yield ""


@pytest.fixture
def schedule_ai(seed_user):
    provider = _StubProvider()

    def _factory():
        return AIService(provider=provider)

    app.dependency_overrides[get_ai_service] = _factory
    yield provider
    app.dependency_overrides.pop(get_ai_service, None)


async def _client(app_instance):
    return AsyncClient(
        transport=ASGITransport(app=app_instance), base_url="http://testserver"
    )


@pytest.mark.asyncio
async def test_generation_does_not_mutate_sprint(db_session, app_client, seed_project, seed_user, schedule_ai):
    """生成仅保存建议，迭代内容不变。"""
    from app.models.sprint import Sprint, SprintItem

    from app.models.work_item import WorkItem

    sprint = Sprint(
        project_id=seed_project.id, name="S1", goal="g",
        start_date=None, end_date=None,
    )
    db_session.add(sprint)
    await db_session.flush()
    # JR-M09: sprint items are membership rows; points live on the work item.
    existing_wi = WorkItem(
        title="既有任务",
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        type="task",
        status="needs_triage",
        story_points=3,
    )
    db_session.add(existing_wi)
    await db_session.flush()
    db_session.add(SprintItem(sprint_id=sprint.id, work_item_id=existing_wi.id))
    await db_session.commit()

    # One real backlog item so the stub's first assignment is verifiable.
    known = WorkItem(
        title="真实候选", project_id=seed_project.id, reporter_id=seed_user.id
    )
    db_session.add(known)
    await db_session.flush()

    # Point the stub's verifiable assignment at the real candidate.
    provider = schedule_ai
    async def _patched_chat(messages, **kwargs):
        return json.dumps({
            "assignments": [
                {"item_id": str(known.id), "executor": "alice"},
                {"item_id": "hallucinated-id", "executor": "bob"},
            ],
            "risks": ["容量不足"],
            "warnings": ["两位候选人无历史速率"],
        })
    provider.chat_completion = _patched_chat

    async with await _client(app_client) as c:
        r = await c.post("/api/v1/ai/suggest-schedule", json={
            "project_id": str(seed_project.id),
            "sprint_id": str(sprint.id),
        })
    assert r.status_code == 200, r.text
    suggestion_id = r.json()["suggestion_id"]

    rows = (
        await db_session.execute(
            select(SprintItem).where(SprintItem.sprint_id == sprint.id)
        )
    ).scalars().all()
    assert len(rows) == 1  # sprint untouched
    # JR-M09: item fields live on the linked work item.
    assert rows[0].work_item.title == "既有任务"

    row = await db_session.get(AIScheduleSuggestion, uuid.UUID(suggestion_id))
    assert row.suggestion["plan"]["needs_correction"] == [1]  # hallucinated id flagged
    assert row.suggestion["plan"]["risks"] == ["容量不足"]
    assert row.suggestion["candidate_versions"]  # candidate revisions preserved


@pytest.mark.asyncio
async def test_invisible_backlog_never_enters_candidates(db_session, seed_user):
    """无项目权限的候选不进模型：非成员的候选集为空。"""
    stranger = User(
        username=f"sched-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(stranger)
    await db_session.flush()
    project = Project(
        name=f"SCH-{uuid.uuid4().hex[:6]}",
        key=f"S{uuid.uuid4().hex[:6].upper()}",
        owner_id=stranger.id,
    )
    db_session.add(project)
    await db_session.commit()

    principal = WorkItemPrincipal(seed_user)
    # 非成员在候选收集前即被项目权限拒绝（隐藏事项绝不进模型）。
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        await collect_schedule_candidates(db_session, principal, project.id)
    assert exc.value.status_code == 403


def test_unverifiable_assignments_flagged():
    suggestion = {"assignments": [
        {"item_id": "known", "executor": "a"},
        {"item_id": "ghost", "executor": "b"},
    ]}
    candidates = [{"id": "known", "revision": 1}]
    flagged = flag_unverifiable_assignments(suggestion, candidates)
    assert flagged["needs_correction"] == [1]
    # Original payload not mutated.
    assert "needs_correction" not in suggestion


def test_schedule_suggestion_reorders_blocked_items_and_warns_over_capacity():
    blocker_id = str(uuid.uuid4())
    dependent_id = str(uuid.uuid4())
    suggestion = normalize_schedule_suggestion(
        {
            "assignments": [
                {"item_id": dependent_id, "assignee": "not-a-member"},
                {"item_id": str(uuid.uuid4())},
                {"item_id": blocker_id},
            ],
            "risks": [],
            "warnings": [],
        },
        {
            "candidates": [
                {"id": blocker_id, "title": "先决事项", "type": "task", "story_points": 3, "blocked_by": []},
                {"id": dependent_id, "title": "后续事项", "type": "story", "story_points": 5, "blocked_by": [{"id": blocker_id, "status": "in_progress"}]},
            ],
            "executors": [],
        },
        7,
    )

    assert [item["item_id"] for item in suggestion["assignments"]] == [blocker_id, dependent_id]
    assert suggestion["needs_correction"] == [1]
    assert suggestion["planning_validation"] == {
        "capacity_story_points": 7,
        "planned_story_points": 8,
        "unknown_story_points_count": 0,
    }
    assert any("调整了建议顺序" in warning for warning in suggestion["warnings"])
    assert any("超过迭代容量" in warning for warning in suggestion["warnings"])
    assert any("当前项目成员" in warning for warning in suggestion["warnings"])
