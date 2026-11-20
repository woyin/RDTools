"""F5 apply request contract: operation id, selection limits and replay (§4.5)."""

import uuid

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ai_schedule import AIScheduleSuggestion
from app.models.ai_schedule_adoption import AIScheduleAdoption
from app.models.project import Project
from app.models.sprint import Sprint, SprintItem
from app.models.user import User
from app.models.work_item import WorkItem
from app.sprints.assignments import apply_schedule_suggestion
from app.work_items.access import WorkItemPrincipal


async def _world(db: AsyncSession):
    owner = User(
        username=f"sch-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db.add(owner)
    await db.flush()
    project = Project(
        name=f"SCH-{uuid.uuid4().hex[:6]}",
        key=f"SC{uuid.uuid4().hex[:5].upper()}",
        owner_id=owner.id,
    )
    db.add(project)
    await db.flush()
    sprint = Sprint(project_id=project.id, name="Sprint S", goal=None)
    db.add(sprint)
    await db.flush()
    item = WorkItem(
        title="被排期事项",
        project_id=project.id,
        reporter_id=owner.id,
        status="ready_for_planning",
    )
    db.add(item)
    await db.flush()
    suggestion = AIScheduleSuggestion(
        project_id=project.id,
        sprint_id=sprint.id,
        suggested_by=owner.id,
        suggestion={
            "plan": {"assignments": []},
            "candidate_versions": {str(item.id): item.revision},
            "current_sprint_items": [],
        },
    )
    db.add(suggestion)
    await db.commit()
    return owner, project, sprint, item, suggestion


def _request(sprint, assignments, **extra):
    return {"sprint_id": str(sprint.id), "assignments": assignments, **extra}


@pytest.mark.asyncio
async def test_apply_requires_operation_id(db_session):
    owner, _project, sprint, item, suggestion = await _world(db_session)

    with pytest.raises(HTTPException) as failure:
        await apply_schedule_suggestion(
            db_session,
            WorkItemPrincipal(owner),
            suggestion.id,
            _request(sprint, [{"item_id": str(item.id)}]),
        )
    assert failure.value.status_code == 422
    rows = (
        await db_session.execute(
            select(SprintItem).where(SprintItem.sprint_id == sprint.id)
        )
    ).scalars().all()
    assert rows == []


@pytest.mark.asyncio
async def test_apply_rejects_empty_assignments(db_session):
    owner, _project, sprint, _item, suggestion = await _world(db_session)

    with pytest.raises(HTTPException) as failure:
        await apply_schedule_suggestion(
            db_session,
            WorkItemPrincipal(owner),
            suggestion.id,
            _request(sprint, [], operation_id="apply-empty"),
        )
    assert failure.value.status_code == 422
    assert failure.value.detail == "请至少选择一条建议进行应用"


@pytest.mark.asyncio
async def test_apply_rejects_more_than_100_assignments(db_session):
    owner, _project, sprint, item, suggestion = await _world(db_session)
    assignments = [{"item_id": str(item.id)} for _ in range(101)]

    with pytest.raises(HTTPException) as failure:
        await apply_schedule_suggestion(
            db_session,
            WorkItemPrincipal(owner),
            suggestion.id,
            _request(sprint, assignments, operation_id="apply-many"),
        )
    assert failure.value.status_code == 422


@pytest.mark.asyncio
async def test_apply_rejects_missing_item_id(db_session):
    owner, _project, sprint, _item, suggestion = await _world(db_session)

    with pytest.raises(HTTPException) as failure:
        await apply_schedule_suggestion(
            db_session,
            WorkItemPrincipal(owner),
            suggestion.id,
            _request(sprint, [{"assignee_id": None}], operation_id="apply-missing"),
        )
    assert failure.value.status_code == 422
    assert failure.value.detail == "建议中的每个分配都必须关联既有工作事项"


@pytest.mark.asyncio
async def test_apply_path_sprint_overrides_body(db_session, app_client, seed_user, seed_project):
    """A body sprint_id never moves the apply away from the path sprint."""
    path_sprint = Sprint(project_id=seed_project.id, name="Path Sprint", goal=None)
    other_sprint = Sprint(project_id=seed_project.id, name="Other Sprint", goal=None)
    db_session.add_all([path_sprint, other_sprint])
    await db_session.flush()
    item = WorkItem(
        title="跨迭代偷渡事项",
        type="task",
        status="ready_for_planning",
        priority="medium",
        reporter_id=seed_project.owner_id,
        project_id=seed_project.id,
    )
    db_session.add(item)
    await db_session.flush()
    suggestion = AIScheduleSuggestion(
        project_id=seed_project.id,
        sprint_id=path_sprint.id,
        suggested_by=seed_user.id,
        suggestion={
            "plan": {"assignments": []},
            "candidate_versions": {str(item.id): item.revision},
            "current_sprint_items": [],
        },
    )
    db_session.add(suggestion)
    await db_session.commit()

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        response = await client.post(
            f"/api/v1/sprints/{path_sprint.id}/schedule-suggestions/{suggestion.id}/apply",
            json={
                "sprint_id": str(other_sprint.id),
                "operation_id": "apply-path-wins",
                "assignments": [{"item_id": str(item.id)}],
            },
        )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["replayed"] is False
    assert len(body["created"]) == 1

    path_items = (
        await db_session.execute(
            select(SprintItem).where(SprintItem.sprint_id == path_sprint.id)
        )
    ).scalars().all()
    other_items = (
        await db_session.execute(
            select(SprintItem).where(SprintItem.sprint_id == other_sprint.id)
        )
    ).scalars().all()
    assert len(path_items) == 1
    assert other_items == []


@pytest.mark.asyncio
async def test_apply_replay_same_operation_id(db_session):
    owner, _project, sprint, item, suggestion = await _world(db_session)
    principal = WorkItemPrincipal(owner)
    request = _request(
        sprint, [{"item_id": str(item.id)}], operation_id="apply-replay"
    )

    first = await apply_schedule_suggestion(
        db_session, principal, suggestion.id, request
    )
    await db_session.commit()
    second = await apply_schedule_suggestion(
        db_session, principal, suggestion.id, request
    )

    assert first["replayed"] is False
    assert second["replayed"] is True
    assert second["receipt_id"] == first["receipt_id"]
    assert second["created"] == first["created"]
    rows = (
        await db_session.execute(
            select(SprintItem).where(SprintItem.sprint_id == sprint.id)
        )
    ).scalars().all()
    assert len(rows) == 1
    receipts = (
        await db_session.execute(
            select(AIScheduleAdoption).where(
                AIScheduleAdoption.suggestion_id == suggestion.id
            )
        )
    ).scalars().all()
    assert len(receipts) == 1


@pytest.mark.asyncio
async def test_apply_replay_hash_conflict(db_session):
    owner, _project, sprint, item, suggestion = await _world(db_session)
    principal = WorkItemPrincipal(owner)
    await apply_schedule_suggestion(
        db_session,
        principal,
        suggestion.id,
        _request(
            sprint,
            [{"item_id": str(item.id), "assignee_id": str(owner.id)}],
            operation_id="apply-conflict",
        ),
    )
    await db_session.commit()

    with pytest.raises(HTTPException) as failure:
        await apply_schedule_suggestion(
            db_session,
            principal,
            suggestion.id,
            _request(
                sprint,
                [{"item_id": str(item.id), "assignee_id": None, "replace_existing": True}],
                operation_id="apply-conflict",
            ),
        )
    assert failure.value.status_code == 409
    assert failure.value.detail == "操作 ID 已被其他请求使用，且请求内容不一致"