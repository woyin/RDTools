"""Permission enforcement tests for teams router."""

import uuid

import httpx
import pytest

from app.core.deps import get_current_user
from app.models.team import ProjectMember
from app.models.user import User, UserRole


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_non_member_cannot_list_project_members(db_session, app_client, seed_project, seed_user):
    """User who is NOT a project member gets 403 on list_members."""
    other = User(username="other", email="other@example.com")
    db_session.add(other)
    await db_session.flush()

    async def override_user():
        return other

    app_client.dependency_overrides[get_current_user] = override_user
    try:
        async with await _client(app_client) as c:
            r = await c.get(f"/api/v1/teams/projects/{seed_project.id}/members")
            assert r.status_code == 403
    finally:
        app_client.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_member_cannot_add_project_member(db_session, app_client, seed_project, seed_user):
    """Project member (viewer) cannot add members — administer required."""
    from app.models.project import Project

    # Create a project owned by someone else, with seed_user as viewer member
    owner = User(username="realowner", email="realowner@example.com")
    db_session.add(owner)
    await db_session.flush()
    other_project = Project(
        name="Other Project",
        key=f"O{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
    )
    db_session.add(other_project)
    await db_session.flush()
    member = ProjectMember(
        project_id=other_project.id,
        user_id=seed_user.id,
        role="viewer",
    )
    db_session.add(member)
    await db_session.flush()

    target = User(username="target", email="target@example.com")
    db_session.add(target)
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/teams/projects/{other_project.id}/members",
            json={"user_id": str(target.id), "role": "member"},
        )
        assert r.status_code == 403


@pytest.mark.asyncio
async def test_owner_can_add_project_member(db_session, app_client, seed_project, seed_user):
    """Project owner can add members."""
    target = User(username="target2", email="target2@example.com")
    db_session.add(target)
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/teams/projects/{seed_project.id}/members",
            json={"user_id": str(target.id), "role": "member"},
        )
        assert r.status_code == 201


@pytest.mark.asyncio
async def test_list_users_requires_project_id(db_session, app_client, seed_user):
    """/teams/users without project_id returns 422."""
    async with await _client(app_client) as c:
        r = await c.get("/api/v1/teams/users")
        assert r.status_code == 422


@pytest.mark.asyncio
async def test_list_users_only_returns_project_members(db_session, app_client, seed_project, seed_user):
    """/teams/users?project_id=X returns only members of project X, not all users."""
    # Add an unrelated active user who is NOT a project member
    outsider = User(username="outsider", email="outsider@example.com")
    db_session.add(outsider)
    # seed_user is project owner, thus a member
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.get("/api/v1/teams/users", params={"project_id": str(seed_project.id)})
        assert r.status_code == 200
        usernames = [u["username"] for u in r.json()]
        assert seed_user.username in usernames
        assert "outsider" not in usernames
        owner = next(user for user in r.json() if user["id"] == str(seed_user.id))
        assert owner["user_kind"] == "human"


@pytest.mark.asyncio
async def test_developer_cannot_create_team(db_session, app_client, seed_user):
    """Non-admin/manager cannot create teams."""
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/teams/", json={"name": "X", "key": "XKEY"})
        assert r.status_code == 403


@pytest.mark.asyncio
async def test_non_admin_cannot_list_available_users(db_session, app_client, seed_project, seed_user):
    """A viewer member cannot enumerate candidate users (administer required)."""
    member = ProjectMember(
        project_id=seed_project.id,
        user_id=seed_user.id,
        role="viewer",
    )
    # Make seed_user a viewer instead of the owner of a fresh project.
    from app.models.project import Project

    owner = User(username="avail-owner", email="avail-owner@example.com")
    db_session.add(owner)
    await db_session.flush()
    project = Project(
        name="Available Users Project",
        key=f"A{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
    )
    db_session.add(project)
    await db_session.flush()
    db_session.add(ProjectMember(project_id=project.id, user_id=seed_user.id, role="viewer"))
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.get(
            "/api/v1/teams/users/available", params={"project_id": str(project.id)}
        )
        assert r.status_code == 403


@pytest.mark.asyncio
async def test_owner_lists_available_users_excluding_members(db_session, app_client, seed_project, seed_user):
    """Owner gets active non-members; existing members and inactive users are excluded."""
    candidate = User(username="candidate", email="candidate@example.com", full_name="候选用户")
    existing = User(username="already-member", email="already-member@example.com")
    inactive = User(username="inactive-user", email="inactive@example.com", is_active=False)
    db_session.add_all([candidate, existing, inactive])
    await db_session.flush()
    db_session.add(
        ProjectMember(project_id=seed_project.id, user_id=existing.id, role="member")
    )
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.get(
            "/api/v1/teams/users/available", params={"project_id": str(seed_project.id)}
        )
        assert r.status_code == 200
        usernames = [u["username"] for u in r.json()]
        assert "candidate" in usernames
        assert "already-member" not in usernames
        assert "inactive-user" not in usernames
        # The owner is not a ProjectMember row but is the project owner, so the
        # candidate list must not offer them either.
        assert seed_user.username not in usernames
        listed = next(u for u in r.json() if u["username"] == "candidate")
        assert listed["email"] == "candidate@example.com"


@pytest.mark.asyncio
async def test_available_users_query_filter_and_paging(db_session, app_client, seed_project, seed_user):
    """`q` filters username/email/full_name and limit caps the page."""
    db_session.add_all([
        User(username="alpha-one", email="alpha1@example.com"),
        User(username="beta-two", email="beta2@example.com", full_name="Alpha 姓名"),
    ])
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.get(
            "/api/v1/teams/users/available",
            params={"project_id": str(seed_project.id), "q": "alpha"},
        )
        assert r.status_code == 200
        usernames = sorted(u["username"] for u in r.json())
        assert usernames == ["alpha-one", "beta-two"]

        r = await c.get(
            "/api/v1/teams/users/available",
            params={"project_id": str(seed_project.id), "limit": 1},
        )
        assert r.status_code == 200
        assert len(r.json()) == 1

        r = await c.get(
            "/api/v1/teams/users/available",
            params={"project_id": str(seed_project.id), "limit": 0},
        )
        assert r.status_code == 422


@pytest.mark.asyncio
async def test_developer_cannot_update_team(db_session, app_client, seed_user, seed_project):
    """Non-admin/manager cannot update teams."""
    from app.models.team import Team

    seed_user.role = UserRole.admin.value
    await db_session.flush()
    team = Team(name="Existing", key="EXIST")
    db_session.add(team)
    await db_session.flush()
    seed_user.role = UserRole.developer.value
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.put(f"/api/v1/teams/{team.id}", json={"description": "hack"})
        assert r.status_code == 403
