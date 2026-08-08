"""Tests for team health metrics calculation."""

import uuid

import pytest

from app.metrics.team_health import TeamHealthCalculator
from app.models.team import Team, TeamMember
from app.models.work_item import WorkItem


async def _make_team(db, name="Team A"):
    team = Team(name=name, key=f"T{uuid.uuid4().hex[:6].upper()}")
    db.add(team)
    await db.flush()
    return team


async def _add_member(db, team_id, user):
    member = TeamMember(team_id=team_id, user_id=user.id)
    db.add(member)
    await db.flush()
    return member


async def _add_item(db, *, team_id, owner_id, reporter_id=None, status="in_progress"):
    item = WorkItem(
        project_id=None,
        team_id=team_id,
        owner_id=owner_id,
        reporter_id=reporter_id,
        status=status,
        title="t",
        type="task",
    )
    db.add(item)
    await db.flush()
    return item


@pytest.mark.asyncio
async def test_no_members_returns_error(db_session):
    team = await _make_team(db_session)
    calc = TeamHealthCalculator(db_session)
    result = await calc.calculate(team.id)
    assert result["error"] == "No members found"


@pytest.mark.asyncio
async def test_balanced_team(db_session, seed_user):
    team = await _make_team(db_session)
    await _add_member(db_session, team.id, seed_user)
    # One open item assigned to the only member
    await _add_item(db_session, team_id=team.id, owner_id=seed_user.id, reporter_id=seed_user.id)

    calc = TeamHealthCalculator(db_session)
    result = await calc.calculate(team.id)
    assert result["member_count"] == 1
    assert result["workload_by_member"][str(seed_user.id)] >= 1
    assert result["workload_balance"] == 1.0


@pytest.mark.asyncio
async def test_counts_open_items_only(db_session, seed_user):
    team = await _make_team(db_session)
    await _add_member(db_session, team.id, seed_user)
    await _add_item(db_session, team_id=team.id, owner_id=seed_user.id, status="in_progress")
    await _add_item(db_session, team_id=team.id, owner_id=seed_user.id, status="done")

    calc = TeamHealthCalculator(db_session)
    result = await calc.calculate(team.id)
    assert result["workload_by_member"][str(seed_user.id)] == 1


@pytest.mark.asyncio
async def test_collaboration_index(db_session, seed_user):
    team = await _make_team(db_session)
    await _add_member(db_session, team.id, seed_user)
    # One collaborative item (owner != reporter, both set) out of two total.
    other = _make_user(db_session)
    await db_session.flush()
    await _add_item(db_session, team_id=team.id, owner_id=seed_user.id, reporter_id=other.id)
    # Second item is solo: owner == reporter, so it does not count as collaboration.
    await _add_item(db_session, team_id=team.id, owner_id=seed_user.id, reporter_id=seed_user.id)

    calc = TeamHealthCalculator(db_session)
    result = await calc.calculate(team.id)
    assert result["collaboration_index"] == 0.5


def _make_user(db):
    from app.models.user import User
    user = User(
        username=f"u{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db.add(user)
    return user
