"""Repository and coding-agent result authorization regression tests."""

import uuid

import httpx
import pytest

from app.core.deps import get_current_user
from app.models.coding_agent_run import CodingAgentRun
from app.models.repository import Repository
from app.models.team import ProjectMember
from app.models.user import User


async def _client(app):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    )


@pytest.mark.asyncio
async def test_repository_response_hides_local_server_path(
    db_session, app_client, seed_project
):
    repo = Repository(
        project_id=seed_project.id,
        name="local",
        url="https://github.com/example/repo.git",
        local_path="/srv/private/source",
    )
    db_session.add(repo)
    await db_session.flush()
    async with await _client(app_client) as client:
        response = await client.get(f"/api/v1/repos/{repo.id}")
    assert response.status_code == 200
    assert "local_path" not in response.json()


@pytest.mark.asyncio
async def test_non_member_cannot_read_repository(
    db_session, app_client, seed_project
):
    repo = Repository(
        project_id=seed_project.id,
        name="private",
        url="https://github.com/example/private.git",
    )
    outsider = User(
        username=f"outsider-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@test.invalid",
    )
    db_session.add_all([repo, outsider])
    await db_session.flush()
    app_client.dependency_overrides[get_current_user] = lambda: outsider
    async with await _client(app_client) as client:
        response = await client.get(f"/api/v1/repos/{repo.id}")
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_agent_run_visible_to_starter_and_project_admin_only(
    db_session, app_client, seed_project, seed_user
):
    starter = User(
        username=f"starter-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@test.invalid",
    )
    viewer = User(
        username=f"viewer-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@test.invalid",
    )
    db_session.add_all([starter, viewer])
    await db_session.flush()
    db_session.add_all([
        ProjectMember(project_id=seed_project.id, user_id=starter.id, role="member"),
        ProjectMember(project_id=seed_project.id, user_id=viewer.id, role="viewer"),
    ])
    repo = Repository(
        project_id=seed_project.id,
        name="agent-target",
        url="https://github.com/example/agent.git",
    )
    db_session.add(repo)
    await db_session.flush()
    run = CodingAgentRun(
        repository_id=repo.id,
        project_id=seed_project.id,
        user_id=starter.id,
        agent_name="test",
        prompt="sensitive prompt",
        workspace_path="/srv/private/run",
        status="completed",
        diff="secret source diff",
    )
    db_session.add(run)
    await db_session.flush()

    app_client.dependency_overrides[get_current_user] = lambda: starter
    async with await _client(app_client) as client:
        own = await client.get(f"/api/v1/code-agent/runs/{run.id}")
    assert own.status_code == 200
    assert "workspace_path" not in own.json()

    app_client.dependency_overrides[get_current_user] = lambda: viewer
    async with await _client(app_client) as client:
        forbidden = await client.get(f"/api/v1/code-agent/runs/{run.id}")
    assert forbidden.status_code == 403

    app_client.dependency_overrides[get_current_user] = lambda: seed_user
    async with await _client(app_client) as client:
        admin_view = await client.get(f"/api/v1/code-agent/runs/{run.id}")
    assert admin_view.status_code == 200

@pytest.mark.asyncio
async def test_agent_list_omits_heavy_details(db_session, app_client, seed_project, seed_user):
    from app.models.coding_agent_run import CodingAgentRunEvent

    repo = Repository(
        project_id=seed_project.id,
        name="bounded",
        url="https://github.com/example/bounded.git",
    )
    db_session.add(repo)
    await db_session.flush()
    run = CodingAgentRun(
        repository_id=repo.id,
        project_id=seed_project.id,
        user_id=seed_user.id,
        agent_name="test",
        prompt="p" * 1000,
        workspace_path="/private/path",
        status="completed",
        diff="d" * 10000,
        changed_files='["secret.py"]',
    )
    db_session.add(run)
    await db_session.flush()
    for seq in range(205):
        db_session.add(CodingAgentRunEvent(
            run_id=run.id,
            seq=seq,
            kind="message",
            payload='{"token":"secret","text":"ok"}',
        ))
    await db_session.flush()

    async with await _client(app_client) as client:
        listing = await client.get(
            "/api/v1/code-agent/runs", params={"project_id": str(seed_project.id)}
        )
        detail = await client.get(f"/api/v1/code-agent/runs/{run.id}")

    item = next(item for item in listing.json()["items"] if item["id"] == str(run.id))
    assert item["diff"] is None
    assert item["changed_files"] is None
    assert item["events"] == []
    assert len(item["prompt"]) == 500
    assert "workspace_path" not in item

    body = detail.json()
    assert len(body["events"]) == 200
    assert body["events"][0]["payload"]["token"] == "***"
