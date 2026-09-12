"""Tests for the centralized work item access and owner rules (A05)."""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.project import Project
from app.models.team import MemberRole, ProjectMember, ProjectTeam, Team
from app.models.user import User, UserKind
from app.models.work_item import WorkItem
from app.work_items.access import (
    WorkItemPrincipal,
    ensure_work_item_access,
    ensure_work_item_associations,
    ensure_work_item_owner,
    get_visible_work_item,
    visible_work_items_query,
)
from app.core.execution_context import ExecutionScopes


async def _user(db: AsyncSession, kind: str = "human", active: bool = True) -> User:
    user = User(
        username=f"u-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
        user_kind=UserKind.agent.value if kind == "agent" else UserKind.human.value,
        is_active=active,
    )
    db.add(user)
    await db.flush()
    return user


async def _project(db: AsyncSession, owner: User, *, portfolio_id=None) -> Project:
    project = Project(
        name=f"Proj-{uuid.uuid4().hex[:6]}",
        key=f"P{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
        portfolio_id=portfolio_id,
    )
    db.add(project)
    await db.flush()
    return project


async def _member(
    db: AsyncSession, project: Project, user: User, role: str = MemberRole.member.value
) -> None:
    db.add(ProjectMember(project_id=project.id, user_id=user.id, role=role))
    await db.flush()


async def _item(
    db: AsyncSession,
    *,
    project: Project | None = None,
    reporter: User | None = None,
    owner: User | None = None,
    parent: WorkItem | None = None,
) -> WorkItem:
    item = WorkItem(
        title=f"Item-{uuid.uuid4().hex[:6]}",
        project_id=project.id if project else None,
        reporter_id=reporter.id if reporter else None,
        owner_id=owner.id if owner else None,
        parent_id=parent.id if parent else None,
    )
    db.add(item)
    await db.flush()
    return item


def _principal(user: User, scoped_projects: set[str] | None = None) -> WorkItemPrincipal:
    scopes = (
        ExecutionScopes(projects=frozenset(scoped_projects))
        if scoped_projects is not None
        else None
    )
    return WorkItemPrincipal(user, scopes)


# --- single-item read access -------------------------------------------------


@pytest.mark.asyncio
async def test_project_member_can_read(db_session, seed_user):
    project = await _project(db_session, seed_user)
    await _member(db_session, project, seed_user, MemberRole.owner.value)
    item = await _item(db_session, project=project, reporter=seed_user)

    loaded = await get_visible_work_item(db_session, _principal(seed_user), item.id)
    assert loaded.id == item.id


@pytest.mark.asyncio
async def test_non_member_cannot_read_project_item(db_session, seed_user):
    owner = await _user(db_session)
    project = await _project(db_session, owner)
    item = await _item(db_session, project=project, reporter=owner)

    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        await get_visible_work_item(db_session, _principal(seed_user), item.id)
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_missing_item_returns_404(db_session, seed_user):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        await get_visible_work_item(
            db_session, _principal(seed_user), uuid.uuid4()
        )
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_scope_outside_project_cannot_read(db_session, seed_user):
    member_project = await _project(db_session, seed_user)
    await _member(db_session, member_project, seed_user)
    inside = await _item(db_session, project=member_project, reporter=seed_user)

    other_owner = await _user(db_session)
    other_project = await _project(db_session, other_owner)
    await _member(db_session, other_project, seed_user)
    outside = await _item(db_session, project=other_project, reporter=seed_user)

    scoped = _principal(seed_user, scoped_projects={str(member_project.id)})

    loaded = await get_visible_work_item(db_session, scoped, inside.id)
    assert loaded.id == inside.id

    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        await get_visible_work_item(db_session, scoped, outside.id)
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_no_project_item_visible_to_reporter_only(db_session, seed_user):
    item = await _item(db_session, reporter=seed_user)

    await ensure_work_item_access(db_session, _principal(seed_user), item)

    stranger = await _user(db_session)
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        await ensure_work_item_access(db_session, _principal(stranger), item)
    assert exc.value.status_code == 403


# --- list visibility and pagination ------------------------------------------


@pytest.mark.asyncio
async def test_list_applies_visibility_before_limit(db_session, seed_user):
    visible_project = await _project(db_session, seed_user)
    await _member(db_session, visible_project, seed_user)
    await _item(db_session, project=visible_project, reporter=seed_user)
    await _item(db_session, project=visible_project, reporter=seed_user)

    foreign_owner = await _user(db_session)
    foreign_project = await _project(db_session, foreign_owner)
    await _item(db_session, project=foreign_project, reporter=foreign_owner)
    await _item(db_session, project=foreign_project, reporter=foreign_owner)

    query = visible_work_items_query(_principal(seed_user), limit=3)
    rows = (await db_session.execute(query)).scalars().all()
    assert len(rows) == 2
    assert all(row.project_id == visible_project.id for row in rows)


@pytest.mark.asyncio
async def test_list_scope_filters_foreign_projects(db_session, seed_user):
    own_project = await _project(db_session, seed_user)
    await _member(db_session, own_project, seed_user)
    own_item = await _item(db_session, project=own_project, reporter=seed_user)

    foreign_owner = await _user(db_session)
    foreign_project = await _project(db_session, foreign_owner)
    foreign_item = await _item(db_session, project=foreign_project)

    scoped = _principal(seed_user, scoped_projects={str(own_project.id)})
    rows = (
        await db_session.execute(visible_work_items_query(scoped, limit=50))
    ).scalars().all()
    assert [row.id for row in rows] == [own_item.id]
    assert foreign_item.id not in {row.id for row in rows}


# --- owner eligibility --------------------------------------------------------


@pytest.mark.asyncio
async def test_owner_must_exist(db_session, seed_user):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        await ensure_work_item_owner(db_session, uuid.uuid4(), None)
    assert exc.value.status_code == 400
    assert "不存在" in exc.value.detail


@pytest.mark.asyncio
async def test_owner_must_be_human(db_session, seed_user):
    agent = await _user(db_session, kind="agent")
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        await ensure_work_item_owner(db_session, agent.id, None)
    assert exc.value.status_code == 400
    assert "人类成员" in exc.value.detail


@pytest.mark.asyncio
async def test_owner_must_be_active(db_session, seed_user):
    inactive = await _user(db_session, active=False)
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        await ensure_work_item_owner(db_session, inactive.id, None)
    assert exc.value.status_code == 400
    assert "禁用" in exc.value.detail


@pytest.mark.asyncio
async def test_project_item_owner_must_be_project_member(db_session, seed_user):
    project = await _project(db_session, seed_user)
    outsider = await _user(db_session)
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        await ensure_work_item_owner(db_session, outsider.id, project.id)
    assert exc.value.status_code == 400
    assert "项目成员" in exc.value.detail


@pytest.mark.asyncio
async def test_project_member_and_owner_are_eligible_owners(db_session, seed_user):
    project = await _project(db_session, seed_user)
    member = await _user(db_session)
    await _member(db_session, project, member)

    await ensure_work_item_owner(db_session, member.id, project.id)
    # The project owner qualifies through ownership, not membership rows.
    await ensure_work_item_owner(db_session, seed_user.id, project.id)
    # No project: existence/activity/humanity is enough.
    await ensure_work_item_owner(db_session, member.id, None)


# --- association coherence -----------------------------------------------------


@pytest.mark.asyncio
async def test_cross_project_parent_rejected(db_session, seed_user):
    project_a = await _project(db_session, seed_user)
    project_b = await _project(db_session, seed_user)
    parent = await _item(db_session, project=project_a)
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        await ensure_work_item_associations(
            db_session, project_id=project_b.id, parent_id=parent.id
        )
    assert exc.value.status_code == 422
    assert "同一项目" in exc.value.detail


@pytest.mark.asyncio
async def test_same_project_parent_accepted(db_session, seed_user):
    project = await _project(db_session, seed_user)
    parent = await _item(db_session, project=project)
    await ensure_work_item_associations(
        db_session, project_id=project.id, parent_id=parent.id
    )


@pytest.mark.asyncio
async def test_team_must_be_linked_to_project(db_session, seed_user):
    project = await _project(db_session, seed_user)
    team = Team(name="T", key=f"T{uuid.uuid4().hex[:6].upper()}")
    db_session.add(team)
    await db_session.flush()
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        await ensure_work_item_associations(
            db_session, project_id=project.id, team_id=team.id
        )
    assert exc.value.status_code == 422

    db_session.add(ProjectTeam(project_id=project.id, team_id=team.id))
    await db_session.flush()
    await ensure_work_item_associations(
        db_session, project_id=project.id, team_id=team.id
    )


@pytest.mark.asyncio
async def test_portfolio_must_contain_the_project(db_session, seed_user):
    from app.models.portfolio import Portfolio

    portfolio = Portfolio(name="PF", key=f"PF{uuid.uuid4().hex[:6].upper()}")
    db_session.add(portfolio)
    await db_session.flush()
    project = await _project(db_session, seed_user)
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        await ensure_work_item_associations(
            db_session, project_id=project.id, portfolio_id=portfolio.id
        )
    assert exc.value.status_code == 422

    project.portfolio_id = portfolio.id
    await db_session.flush()
    await ensure_work_item_associations(
        db_session, project_id=project.id, portfolio_id=portfolio.id
    )
