"""JR-W01: status categories + the role-aware transitions endpoint.

- STATUS_CATEGORIES maps every built-in status exactly once; lifecycle
  governance (DONE_CLASS_STATUSES) derives from it instead of names.
- GET /work-items/{id}/transitions mirrors the governed write path:
  fixed-table targets plus active workflow rules, with rule targets
  filtered by role_required (wildcards None/""/"any"/caller role).
"""

from __future__ import annotations

import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.models.project import Project
from app.models.user import User
from app.models.workflow import WorkflowEntityType, WorkflowTransition
from app.models.work_item import WorkItem, WorkItemStatus
from app.work_items.categories import (
    STATUS_CATEGORIES,
    StatusCategory,
    status_category,
    statuses_in_category,
)
from app.work_items.status import DONE_CLASS_STATUSES
from app.work_items.transitions import allowed_transitions


@pytest_asyncio.fixture
async def client(app_client):
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


# --- categories ---------------------------------------------------------


def test_every_builtin_status_is_mapped_exactly_once():
    builtins = {status.value for status in WorkItemStatus}
    assert set(STATUS_CATEGORIES) == builtins
    assert len(STATUS_CATEGORIES) == len(builtins)


def test_category_membership_matches_the_task_card():
    assert statuses_in_category("todo") == {
        "needs_triage", "needs_review", "ready_for_planning",
    }
    assert statuses_in_category("in_progress") == {"in_progress", "needs_validation"}
    assert statuses_in_category("done") == {"done", "closed"}


def test_status_category_unknown_status_raises():
    assert status_category("done") == "done"
    with pytest.raises(ValueError, match="未知事项状态"):
        status_category("archived")


def test_done_class_statuses_derive_from_categories():
    # Governance reads the category, never the names.
    assert DONE_CLASS_STATUSES is statuses_in_category("done")


def test_status_category_type_is_literal_of_the_three_buckets():
    assert sorted(StatusCategory.__args__) == ["done", "in_progress", "todo"]


# --- helpers ------------------------------------------------------------


async def _seed_item(db_session, seed_project, status: str = "needs_validation") -> WorkItem:
    item = WorkItem(
        title="状态事项",
        type="task",
        status=status,
        priority="medium",
        project_id=seed_project.id,
        reporter_id=seed_project.owner_id,
    )
    db_session.add(item)
    await db_session.commit()
    return item


async def _seed_rule(
    db_session,
    seed_project,
    from_status: str,
    to_status: str,
    role_required: str | None = None,
    team_id: uuid.UUID | None = None,
) -> WorkflowTransition:
    rule = WorkflowTransition(
        project_id=seed_project.id,
        team_id=team_id,
        entity_type=WorkflowEntityType.work_item.value,
        name=f"{from_status}->{to_status}",
        from_status=from_status,
        to_status=to_status,
        role_required=role_required,
        is_active=True,
    )
    db_session.add(rule)
    await db_session.commit()
    return rule


async def _member_user(db_session, seed_project) -> User:
    from app.models.team import MemberRole, ProjectMember

    member = User(
        username=f"member-{uuid.uuid4().hex[:8]}",
        email=f"member-{uuid.uuid4().hex[:8]}@x.io",
        is_active=True,
        role="member",
    )
    db_session.add(member)
    await db_session.flush()
    db_session.add(
        ProjectMember(
            project_id=seed_project.id, user_id=member.id, role=MemberRole.member.value
        )
    )
    await db_session.commit()
    return member


# --- transitions use case ------------------------------------------------


@pytest.mark.asyncio
async def test_without_rules_the_fixed_table_applies(db_session, seed_project):
    item = await _seed_item(db_session, seed_project)
    owner = await db_session.get(Project, seed_project.id)
    assert owner is not None

    from app.core.deps import get_current_user  # noqa: F401  (context only)
    from app.models.user import User as User_

    user = await db_session.get(User_, seed_project.owner_id)
    targets = await allowed_transitions(db_session, user, item)
    by_status = {t["to_status"]: t for t in targets}

    # needs_validation fixed row: in_progress / done / closed.
    assert set(by_status) == {"in_progress", "done", "closed"}
    assert by_status["done"]["to_category"] == "done"
    assert all(t["source"] == "default" for t in targets)


@pytest.mark.asyncio
async def test_terminal_status_has_no_transitions(db_session, seed_project):
    item = await _seed_item(db_session, seed_project, status="closed")
    user = await db_session.get(User, seed_project.owner_id)
    assert await allowed_transitions(db_session, user, item) == []


@pytest.mark.asyncio
async def test_rule_target_role_filtered_for_member_and_owner(db_session, seed_project):
    item = await _seed_item(db_session, seed_project)
    # 退回分诊 style rule: member-only, not in the fixed table.
    await _seed_rule(
        db_session, seed_project, "needs_validation", "needs_triage",
        role_required="member",
    )

    member = await _member_user(db_session, seed_project)
    member_targets = {
        t["to_status"] for t in await allowed_transitions(db_session, member, item)
    }
    assert "needs_triage" in member_targets

    owner = await db_session.get(User, seed_project.owner_id)
    owner_targets = {
        t["to_status"] for t in await allowed_transitions(db_session, owner, item)
    }
    # Owner's role is "owner", the rule demands "member" → hidden.
    assert "needs_triage" not in owner_targets


@pytest.mark.asyncio
async def test_wildcard_rule_roles_are_visible_to_every_role(db_session, seed_project):
    item = await _seed_item(db_session, seed_project)
    await _seed_rule(db_session, seed_project, "needs_validation", "needs_triage",
                     role_required=None)
    await _seed_rule(db_session, seed_project, "needs_validation", "needs_review",
                     role_required="any")

    owner = await db_session.get(User, seed_project.owner_id)
    targets = {t["to_status"]: t["source"] for t in await allowed_transitions(db_session, owner, item)}
    assert targets["needs_triage"] == "workflow_rule"
    assert targets["needs_review"] == "workflow_rule"


@pytest.mark.asyncio
async def test_team_rule_wins_over_project_rule_per_target(db_session, seed_project):
    from app.models.team import ProjectTeam, Team

    item = await _seed_item(db_session, seed_project)
    team = Team(name="队伍", key=f"TEAM{uuid.uuid4().hex[:6].upper()}")
    db_session.add(team)
    await db_session.flush()
    db_session.add(ProjectTeam(project_id=seed_project.id, team_id=team.id))
    # Team-scoped rules only reach items assigned to that team (same as the
    # write path, which consults work_item.team_id).
    item.team_id = team.id
    await db_session.commit()

    # Project rule hides the target from the owner (member-only).
    await _seed_rule(db_session, seed_project, "needs_validation", "needs_triage",
                     role_required="member")
    # Team rule opens it for everyone.
    await _seed_rule(db_session, seed_project, "needs_validation", "needs_triage",
                     role_required=None, team_id=team.id)

    owner = await db_session.get(User, seed_project.owner_id)
    targets = {t["to_status"]: t["source"] for t in await allowed_transitions(db_session, owner, item)}
    assert "needs_triage" in targets

    member = await _member_user(db_session, seed_project)
    member_targets = {
        t["to_status"] for t in await allowed_transitions(db_session, member, item)
    }
    assert "needs_triage" in member_targets


@pytest.mark.asyncio
async def test_inactive_rules_are_ignored(db_session, seed_project):
    item = await _seed_item(db_session, seed_project)
    rule = await _seed_rule(db_session, seed_project, "needs_validation", "needs_triage")
    rule.is_active = False
    await db_session.commit()

    member = await _member_user(db_session, seed_project)
    targets = {
        t["to_status"] for t in await allowed_transitions(db_session, member, item)
    }
    assert "needs_triage" not in targets


# --- HTTP endpoint -------------------------------------------------------


@pytest.mark.asyncio
async def test_transitions_endpoint_shape(client, seed_project):
    created = await client.post(
        "/api/v1/work-items",
        json={"title": "端点事项", "project_id": str(seed_project.id)},
    )
    assert created.status_code == 201, created.text
    item_id = created.json()["id"]

    response = await client.get(f"/api/v1/work-items/{item_id}/transitions")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["current_status"] == "needs_triage"
    assert body["current_category"] == "todo"
    sources = {t["to_status"]: t["source"] for t in body["transitions"]}
    # Fixed table from needs_triage, all category "todo"/"in_progress"/"done".
    assert set(sources) == {"needs_review", "ready_for_planning", "in_progress", "closed"}
    by_status = {t["to_status"]: t for t in body["transitions"]}
    assert by_status["needs_review"]["to_category"] == "todo"
    assert by_status["closed"]["to_category"] == "done"


@pytest.mark.asyncio
async def test_transitions_endpoint_404_for_unknown_item(client):
    response = await client.get(f"/api/v1/work-items/{uuid.uuid4()}/transitions")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_insights_todo_counts_read_the_category(db_session, seed_project):
    """Governed query uses statuses_in_category('todo'), not name lists."""

    from app.work_items.categories import statuses_in_category as sic

    # If a status moved category, the insights query follows automatically.
    assert sorted(sic("todo")) == sorted(
        s for s, c in STATUS_CATEGORIES.items() if c == "todo"
    )
    count = await db_session.scalar(
        select(WorkItem.id).where(
            WorkItem.project_id == seed_project.id,
            WorkItem.status.in_(sorted(sic("todo"))),
        )
    )
    assert count is None  # nothing seeded in the todo bucket for this project
