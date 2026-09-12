"""Workspace aggregation API tests (A24)."""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.models.approval import ApprovalRequest
from app.models.project import Project
from app.models.user import User
from app.models.test_case_draft import TestCaseDraft as DraftModel
from app.models.work_item import WorkItem


async def _client(app_instance):
    transport = ASGITransport(app=app_instance)
    return AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_summary_returns_all_categories_with_exact_counts(
    db_session, app_client, seed_project, seed_user
):
    # Seed across categories: 2 triage items, 1 validation item, 1 draft,
    # 1 pending approval — counts are exact over the full visible set.
    db_session.add_all([
        WorkItem(title="triage 1", project_id=seed_project.id, reporter_id=seed_user.id, status="needs_triage"),
        WorkItem(title="triage 2", project_id=seed_project.id, reporter_id=seed_user.id, status="needs_triage"),
        WorkItem(title="validate me", project_id=seed_project.id, reporter_id=seed_user.id,
                 owner_id=seed_user.id, status="needs_validation"),
    ])
    draft = DraftModel(
        project_id=seed_project.id, suggested_by=seed_user.id,
        test_type="functional", payload={"test_cases": [{"title": "c"}]},
    )
    approval = ApprovalRequest(
        project_id=seed_project.id, entity_type="custom", entity_id=uuid.uuid4(),
        title="approve me", requester_id=seed_user.id, status="pending",
    )
    db_session.add_all([draft, approval])
    await db_session.commit()

    async with await _client(app_client) as c:
        r = await c.get("/api/v1/workspace/summary")
    assert r.status_code == 200
    cats = r.json()["categories"]
    assert cats["to_triage"]["total"] == 2
    assert cats["to_validate"]["total"] == 1
    assert cats["to_adopt"]["total"] == 1
    assert cats["to_approve"]["total"] == 1
    assert cats["failed_runs"]["total"] == 0
    # Every category returns at most the page limit with full counts intact.
    assert len(cats["to_triage"]["items"]) <= 10


@pytest.mark.asyncio
async def test_hidden_projects_excluded_from_stats(db_session, app_client, seed_user):
    """其他项目的待办不出现在调用者的统计中。"""
    stranger = User(
        username=f"ws-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(stranger)
    await db_session.flush()
    foreign = Project(
        name=f"WS-{uuid.uuid4().hex[:6]}",
        key=f"W{uuid.uuid4().hex[:5].upper()}",
        owner_id=stranger.id,
    )
    db_session.add(foreign)
    await db_session.flush()
    db_session.add(
        WorkItem(title="foreign triage", project_id=foreign.id,
                 reporter_id=stranger.id, status="needs_triage")
    )
    await db_session.commit()

    async with await _client(app_client) as c:
        r = await c.get("/api/v1/workspace/summary")
    cats = r.json()["categories"]
    assert cats["to_triage"]["total"] == 0
    assert all(item["title"] != "foreign triage" for item in cats["to_triage"]["items"])


@pytest.mark.asyncio
async def test_same_object_not_duplicated_across_categories(
    db_session, app_client, seed_project, seed_user
):
    """同一对象不同时进入互斥类别（needs_validation 且 owner=我 → 只在 to_validate）。"""
    item = WorkItem(
        title="overlap probe", project_id=seed_project.id, reporter_id=seed_user.id,
        owner_id=seed_user.id, status="needs_validation",
    )
    db_session.add(item)
    await db_session.commit()

    async with await _client(app_client) as c:
        r = await c.get("/api/v1/workspace/summary")
    cats = r.json()["categories"]
    in_validate = any(i["id"] == str(item.id) for i in cats["to_validate"]["items"])
    in_triage = any(i["id"] == str(item.id) for i in cats["to_triage"]["items"])
    assert in_validate is True
    assert in_triage is False
