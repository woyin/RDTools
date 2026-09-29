"""Atomic adoption of reviewed schedule suggestions (D12)."""

import uuid

import httpx

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ai_schedule import AIScheduleSuggestion
from app.models.ai_decision import AIDecisionEvent
from app.models.draft_adoption import DraftAdoption
from app.models.project import Project
from app.models.sprint import Sprint, SprintItem
from app.models.user import User, UserKind
from app.models.work_item import WorkItem
from app.sprints.assignments import (
    apply_schedule_suggestion,
    ensure_executor_eligible,
)
from app.work_items.access import WorkItemPrincipal


async def _world(db: AsyncSession, *, candidate_revision: int = 1):
    owner = User(
        username=f"adp-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db.add(owner)
    await db.flush()
    project = Project(
        name=f"ADP-{uuid.uuid4().hex[:6]}",
        key=f"AP{uuid.uuid4().hex[:5].upper()}",
        owner_id=owner.id,
    )
    db.add(project)
    await db.flush()
    sprint = Sprint(project_id=project.id, name="Sprint A", goal=None)
    db.add(sprint)
    await db.flush()
    item = WorkItem(
        title="被排期事项", project_id=project.id, reporter_id=owner.id,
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
            "candidate_versions": {str(item.id): candidate_revision},
            "current_sprint_items": [],
        },
    )
    db.add(suggestion)
    await db.flush()
    return owner, project, sprint, item, suggestion



def _request(sprint, assignments, **extra):
    return {"sprint_id": str(sprint.id), "assignments": assignments, **extra}


@pytest.mark.asyncio
async def test_apply_creates_items_and_receipt(db_session):
    owner, project, sprint, item, suggestion = await _world(db_session)
    principal = WorkItemPrincipal(owner)

    outcome = await apply_schedule_suggestion(
        db_session,
        principal,
        suggestion.id,
        _request(sprint, [
            {"item_id": str(item.id), "title": item.title,
             "assignee_id": str(owner.id), "item_type": "task"},
        ], operation_id="apply-1", expected_revision=1),
    )
    await db_session.commit()

    assert len(outcome["created"]) == 1
    items = (
        await db_session.execute(
            select(SprintItem).where(SprintItem.sprint_id == sprint.id)
        )
    ).scalars().all()
    assert len(items) == 1
    assert str(items[0].work_item_id) == str(item.id)
    assert str(items[0].assignee_id) == str(owner.id)

    receipt = (
        await db_session.execute(select(DraftAdoption))
    ).scalars().one()
    assert receipt.operation_id == "apply-1"
    event = (
        await db_session.execute(
            select(AIDecisionEvent).where(
                AIDecisionEvent.subject_type == "ai_schedule_suggestion",
                AIDecisionEvent.subject_id == suggestion.id,
            )
        )
    ).scalar_one()
    assert event.project_id == project.id
    assert event.generation_batch_id == suggestion.id
    assert event.task_type == "schedule"
    assert event.prompt_version == "unknown"
    assert event.generated_at == suggestion.created_at


@pytest.mark.asyncio
async def test_stale_candidate_version_aborts_whole_suggestion(db_session):
    """候选事项版本过期：整份建议不生效（无任何 SprintItem）。"""
    owner, project, sprint, item, suggestion = await _world(db_session, candidate_revision=9)
    principal = WorkItemPrincipal(owner)

    with pytest.raises(HTTPException) as exc:
        await apply_schedule_suggestion(
            db_session,
            principal,
            suggestion.id,
            _request(sprint, [
                {"item_id": str(item.id), "title": item.title},
            ]),
        )
    assert exc.value.status_code == 409

    rows = (
        await db_session.execute(
            select(SprintItem).where(SprintItem.sprint_id == sprint.id)
        )
    ).scalars().all()
    assert rows == []


@pytest.mark.asyncio
async def test_agent_executor_allowed_owner_not_replaced(db_session):
    """agent 可执行；WorkItem 的 owner 不被指派动作替换。"""
    owner, project, sprint, item, suggestion = await _world(db_session)
    agent = User(
        username=f"agent-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
        user_kind=UserKind.agent.value,
    )
    db_session.add(agent)
    await db_session.flush()
    from app.models.team import ProjectMember

    db_session.add(ProjectMember(project_id=project.id, user_id=agent.id))
    original_owner = item.owner_id
    await db_session.commit()

    principal = WorkItemPrincipal(owner)
    await apply_schedule_suggestion(
        db_session,
        principal,
        suggestion.id,
        _request(sprint, [
            {"item_id": str(item.id), "title": item.title,
             "assignee_id": str(agent.id)},
        ]),
    )
    await db_session.commit()

    items = (
        await db_session.execute(
            select(SprintItem).where(SprintItem.sprint_id == sprint.id)
        )
    ).scalars().all()
    assert str(items[0].assignee_id) == str(agent.id)  # agent executes
    await db_session.refresh(item)
    assert item.owner_id == original_owner  # owner untouched


@pytest.mark.asyncio
async def test_repeat_apply_does_not_duplicate_sprint_items(db_session):
    owner, project, sprint, item, suggestion = await _world(db_session)
    principal = WorkItemPrincipal(owner)
    request = _request(sprint, [
        {"item_id": str(item.id), "title": item.title},
    ], operation_id="apply-once")

    await apply_schedule_suggestion(
        db_session, principal, suggestion.id, request,
    )
    await db_session.commit()

    # Second apply: the item is already in the sprint -> rejected, no duplicate.
    with pytest.raises(HTTPException) as exc:
        await apply_schedule_suggestion(
            db_session, principal, suggestion.id, request,
        )
    assert "已在迭代中" in exc.value.detail
    rows = (
        await db_session.execute(
            select(SprintItem).where(SprintItem.sprint_id == sprint.id)
        )
    ).scalars().all()
    assert len(rows) == 1


@pytest.mark.asyncio
async def test_executor_eligibility_rules(db_session):
    owner, project, sprint, item, suggestion = await _world(db_session)
    agent = User(
        username=f"agent-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
        user_kind=UserKind.agent.value,
    )
    db_session.add(agent)
    await db_session.flush()
    from app.models.team import ProjectMember as _PM

    db_session.add(_PM(project_id=project.id, user_id=agent.id))
    await db_session.flush()
    outsider_agent = User(
        username=f"oag-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
        user_kind=UserKind.agent.value,
    )
    db_session.add(outsider_agent)
    await db_session.commit()

    # Agent member: allowed.
    await ensure_executor_eligible(
        db_session, project_id=project.id, assignee_id=agent.id
    )
    # Agent non-member: rejected.
    from fastapi import HTTPException

    with pytest.raises(HTTPException):
        await ensure_executor_eligible(
            db_session, project_id=project.id, assignee_id=outsider_agent.id
        )
    # Stopped user: rejected.
    from app.models.user import User as _U

    stopped = _U(
        username=f"stop-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
        is_active=False,
    )
    db_session.add(stopped)
    await db_session.flush()
    with pytest.raises(HTTPException):
        await ensure_executor_eligible(
            db_session, project_id=project.id, assignee_id=stopped.id
        )


# --- T02: independent human reviewer on sprint items ---------------------------


@pytest.mark.asyncio
async def test_reviewer_rules_human_member_owner_only(db_session):
    owner, project, sprint, item, suggestion = await _world(db_session)
    from app.sprints.assignments import ensure_reviewer_eligible

    # Project owner: eligible.
    await ensure_reviewer_eligible(db_session, project_id=project.id, reviewer_id=owner.id)

    # Agent: rejected even if a member.
    agent = User(
        username=f"rev-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
        user_kind=UserKind.agent.value,
    )
    db_session.add(agent)
    await db_session.flush()
    from app.models.team import ProjectMember

    db_session.add(ProjectMember(project_id=project.id, user_id=agent.id))
    await db_session.flush()
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        await ensure_reviewer_eligible(db_session, project_id=project.id, reviewer_id=agent.id)
    assert "人类成员" in exc.value.detail

    # Cross-project human: rejected.
    foreign = User(
        username=f"fx-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(foreign)
    await db_session.flush()
    with pytest.raises(HTTPException):
        await ensure_reviewer_eligible(db_session, project_id=project.id, reviewer_id=foreign.id)


@pytest.mark.asyncio
async def test_reviewer_change_via_endpoint_audited(db_session, app_client, seed_user, seed_project):
    from app.models.sprint import Sprint as _Sprint
    from app.models.sprint import SprintItem as _SI

    sprint = _Sprint(project_id=seed_project.id, name="S", goal=None)
    db_session.add(sprint)
    await db_session.flush()
    # JR-M09: membership requires a real work item.
    wi = WorkItem(
        project_id=seed_project.id,
        title="T",
        type="task",
        status="needs_triage",
        priority="medium",
        reporter_id=seed_project.owner_id,
    )
    db_session.add(wi)
    await db_session.flush()
    item = _SI(sprint_id=sprint.id, work_item_id=wi.id)
    db_session.add(item)
    await db_session.commit()

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://test"
    ) as c:
        r = await c.put(
            f"/api/v1/sprints/{sprint.id}/items/{item.id}",
            json={"reviewer_id": str(seed_user.id)},
        )
        assert r.status_code == 200, r.text
        assert str(r.json()["reviewer_id"]) == str(seed_user.id)

    from sqlalchemy import select as _select

    from app.models.audit_log import AuditLog as _AL

    entry = (
        await db_session.execute(
            _select(_AL).where(
                _AL.action == "sprint_item.reviewer_change",
                _AL.entity_id == str(item.id),
            )
        )
    ).scalar_one()
    assert entry.user_id == seed_user.id


@pytest.mark.asyncio
async def test_get_schedule_suggestion_endpoint(db_session, app_client, seed_user, seed_project):
    """D13: Retrieve schedule suggestion endpoint."""
    from app.models.sprint import Sprint as _Sprint
    from app.models.ai_schedule import AIScheduleSuggestion

    sprint = _Sprint(project_id=seed_project.id, name="S-Sug", goal=None)
    db_session.add(sprint)
    await db_session.flush()

    suggestion = AIScheduleSuggestion(
        project_id=seed_project.id,
        sprint_id=sprint.id,
        suggested_by=seed_user.id,
        suggestion={"items": []},
    )
    db_session.add(suggestion)
    await db_session.commit()

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://test"
    ) as c:
        r = await c.get(f"/api/v1/sprints/{sprint.id}/schedule-suggestions/{suggestion.id}")
        assert r.status_code == 200
        data = r.json()
        assert data["id"] == str(suggestion.id)
        assert data["project_id"] == str(seed_project.id)
        assert data["sprint_id"] == str(sprint.id)
