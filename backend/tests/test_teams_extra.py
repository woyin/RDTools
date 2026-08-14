"""Extra teams router tests: team CRUD, team members, project member updates."""

import uuid

import httpx
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user
from app.models.portfolio import Portfolio
from app.models.team import Team, TeamMember
from app.models.user import User, UserRole


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest_asyncio.fixture
async def manager_user(db_session: AsyncSession) -> User:
    user = User(
        username="mgr-extra",
        email="mgr-extra@example.test",
        role=UserRole.manager.value,
        full_name="Manager Extra",
    )
    db_session.add(user)
    await db_session.flush()
    await db_session.refresh(user)
    return user


def _act_as(app_instance, user):
    async def override():
        return user

    app_instance.dependency_overrides[get_current_user] = override


async def _create_team(c, key, name="Team", portfolio_id=None):
    payload = {"name": name, "key": key}
    if portfolio_id is not None:
        payload["portfolio_id"] = str(portfolio_id)
    r = await c.post("/api/v1/teams/", json=payload)
    assert r.status_code == 201
    return r.json()["id"]


@pytest.mark.asyncio
async def test_list_teams_portfolio_filter(db_session, app_client, manager_user):
    portfolio = Portfolio(name="PF", key=f"PF{uuid.uuid4().hex[:6].upper()}")
    db_session.add(portfolio)
    await db_session.flush()

    _act_as(app_client, manager_user)
    try:
        async with await _client(app_client) as c:
            team_in = await _create_team(
                c, f"K{uuid.uuid4().hex[:6].upper()}", portfolio_id=portfolio.id
            )
            await _create_team(c, f"K{uuid.uuid4().hex[:6].upper()}")

            r = await c.get("/api/v1/teams/")
            assert r.status_code == 200
            assert len(r.json()) >= 2

            r = await c.get(
                "/api/v1/teams/", params={"portfolio_id": str(portfolio.id)}
            )
            assert r.status_code == 200
            ids = [t["id"] for t in r.json()]
            assert ids == [team_in]
    finally:
        app_client.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_create_team_duplicate_key_409(db_session, app_client, manager_user):
    _act_as(app_client, manager_user)
    try:
        async with await _client(app_client) as c:
            key = f"DUP{uuid.uuid4().hex[:6].upper()}"
            await _create_team(c, key)
            r = await c.post("/api/v1/teams/", json={"name": "Again", "key": key})
            assert r.status_code == 409
    finally:
        app_client.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_get_team_ok_and_404(db_session, app_client, manager_user):
    _act_as(app_client, manager_user)
    try:
        async with await _client(app_client) as c:
            team_id = await _create_team(c, f"G{uuid.uuid4().hex[:6].upper()}")
            r = await c.get(f"/api/v1/teams/{team_id}")
            assert r.status_code == 200
            assert r.json()["id"] == team_id

            r = await c.get(f"/api/v1/teams/{uuid.uuid4()}")
            assert r.status_code == 404
    finally:
        app_client.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_update_team_ok_404_and_forbidden(db_session, app_client, manager_user, seed_user):
    _act_as(app_client, manager_user)
    try:
        async with await _client(app_client) as c:
            team_id = await _create_team(c, f"U{uuid.uuid4().hex[:6].upper()}")

            r = await c.put(
                f"/api/v1/teams/{team_id}",
                json={"name": "Renamed", "status": "archived"},
            )
            assert r.status_code == 200
            body = r.json()
            assert body["name"] == "Renamed"
            assert body["status"] == "archived"

            r = await c.put(f"/api/v1/teams/{uuid.uuid4()}", json={"name": "X"})
            assert r.status_code == 404

            # Developer role cannot update teams
            _act_as(app_client, seed_user)
            r = await c.put(f"/api/v1/teams/{team_id}", json={"name": "Evil"})
            assert r.status_code == 403
    finally:
        app_client.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_team_member_lifecycle(db_session, app_client, manager_user, seed_user):
    _act_as(app_client, manager_user)
    try:
        async with await _client(app_client) as c:
            team_id = await _create_team(c, f"M{uuid.uuid4().hex[:6].upper()}")

            # Empty roster
            r = await c.get(f"/api/v1/teams/{team_id}/members")
            assert r.status_code == 200
            assert r.json() == []

            # Developer cannot manage members
            _act_as(app_client, seed_user)
            r = await c.post(
                f"/api/v1/teams/{team_id}/members",
                json={"user_id": str(seed_user.id)},
            )
            assert r.status_code == 403
            r = await c.put(
                f"/api/v1/teams/{team_id}/members/{seed_user.id}",
                json={"role": "admin"},
            )
            assert r.status_code == 403
            r = await c.delete(f"/api/v1/teams/{team_id}/members/{seed_user.id}")
            assert r.status_code == 403

            # Manager adds a member
            _act_as(app_client, manager_user)
            r = await c.post(
                f"/api/v1/teams/{team_id}/members",
                json={"user_id": str(seed_user.id), "role": "member"},
            )
            assert r.status_code == 201
            assert r.json()["username"] == seed_user.username

            # Duplicate membership -> 409
            r = await c.post(
                f"/api/v1/teams/{team_id}/members",
                json={"user_id": str(seed_user.id)},
            )
            assert r.status_code == 409

            # Roster now lists the member with user details
            r = await c.get(f"/api/v1/teams/{team_id}/members")
            assert r.status_code == 200
            roster = r.json()
            assert len(roster) == 1
            assert roster[0]["user_id"] == str(seed_user.id)
            assert roster[0]["full_name"] is None

            # Update role
            r = await c.put(
                f"/api/v1/teams/{team_id}/members/{seed_user.id}",
                json={"role": "admin"},
            )
            assert r.status_code == 200
            assert r.json()["role"] == "admin"

            # Update/remove unknown membership -> 404
            stranger_id = uuid.uuid4()
            r = await c.put(
                f"/api/v1/teams/{team_id}/members/{stranger_id}",
                json={"role": "member"},
            )
            assert r.status_code == 404
            r = await c.delete(f"/api/v1/teams/{team_id}/members/{stranger_id}")
            assert r.status_code == 404

            # Remove member
            r = await c.delete(f"/api/v1/teams/{team_id}/members/{seed_user.id}")
            assert r.status_code == 204
            r = await c.get(f"/api/v1/teams/{team_id}/members")
            assert r.json() == []
    finally:
        app_client.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_project_members_list_update_remove(db_session, app_client, seed_project, seed_user):
    target = User(username="pm-target", email="pm-target@example.test")
    db_session.add(target)
    await db_session.flush()

    async with await _client(app_client) as c:
        pid = seed_project.id

        # Owner lists members (owner row may or may not exist yet)
        r = await c.get(f"/api/v1/teams/projects/{pid}/members")
        assert r.status_code == 200

        # Add then duplicate -> 409
        r = await c.post(
            f"/api/v1/teams/projects/{pid}/members",
            json={"user_id": str(target.id), "role": "member"},
        )
        assert r.status_code == 201
        r = await c.post(
            f"/api/v1/teams/projects/{pid}/members",
            json={"user_id": str(target.id)},
        )
        assert r.status_code == 409

        # Listing now includes the new member with username populated
        r = await c.get(f"/api/v1/teams/projects/{pid}/members")
        usernames = [m["username"] for m in r.json()]
        assert "pm-target" in usernames

        # Update role
        r = await c.put(
            f"/api/v1/teams/projects/{pid}/members/{target.id}",
            json={"role": "admin"},
        )
        assert r.status_code == 200
        assert r.json()["role"] == "admin"

        # Unknown member -> 404 for update and remove
        stranger_id = uuid.uuid4()
        r = await c.put(
            f"/api/v1/teams/projects/{pid}/members/{stranger_id}",
            json={"role": "member"},
        )
        assert r.status_code == 404
        r = await c.delete(f"/api/v1/teams/projects/{pid}/members/{stranger_id}")
        assert r.status_code == 404

        # Remove member
        r = await c.delete(f"/api/v1/teams/projects/{pid}/members/{target.id}")
        assert r.status_code == 204
