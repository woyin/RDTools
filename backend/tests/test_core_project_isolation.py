"""Cross-project authorization regression tests for core delivery entities."""

import uuid

import httpx
import pytest

from app.core.deps import get_current_user
from app.models.release import Release
from app.models.sprint import Sprint
from app.models.user import User
from app.models.work_item import WorkItem


@pytest.mark.asyncio
async def test_non_member_cannot_read_core_project_entities(
    db_session, app_client, seed_project, seed_user
):
    work_item = WorkItem(
        project_id=seed_project.id, title="Private item", reporter_id=seed_user.id
    )
    requirement = WorkItem(
        project_id=seed_project.id,
        title="Private requirement",
        type="story",
        requirement_kind="functional",
        reporter_id=seed_user.id,
        revision=1,
    )
    # JR-M06: the legacy issue fixture — a bug-type work item; the /issues
    # endpoints answer 410 since JR-M06.
    issue = WorkItem(
        project_id=seed_project.id,
        type="bug",
        title="Private issue",
        status="needs_triage",
        reporter_id=seed_user.id,
    )
    sprint = Sprint(project_id=seed_project.id, name="Private sprint")
    release = Release(
        project_id=seed_project.id,
        name="Private release",
        version=f"v-{uuid.uuid4().hex[:6]}",
    )
    outsider = User(
        username=f"outsider-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@test.invalid",
    )
    db_session.add_all([work_item, requirement, issue, sprint, release, outsider])
    await db_session.flush()
    app_client.dependency_overrides[get_current_user] = lambda: outsider

    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        responses = [
            await c.get(f"/api/v1/work-items/{work_item.id}"),
            await c.get(f"/api/v1/requirements/{requirement.id}"),
            await c.get(f"/api/v1/issues/{issue.id}"),
            await c.get(f"/api/v1/sprints/{sprint.id}"),
            await c.get(f"/api/v1/releases/{release.id}"),
        ]
        scoped_lists = [
            await c.get("/api/v1/work-items/", params={"project_id": str(seed_project.id)}),
            await c.get("/api/v1/requirements/", params={"project_id": str(seed_project.id)}),
            await c.get("/api/v1/issues/", params={"project_id": str(seed_project.id)}),
            await c.get("/api/v1/sprints/", params={"project_id": str(seed_project.id)}),
            await c.get("/api/v1/releases/", params={"project_id": str(seed_project.id)}),
        ]

    # JR-M08: /requirements answers 410 (endpoint retired); JR-M06: the same
    # for /issues. Neither may leak data to outsiders either way.
    assert {response.status_code for response in responses} == {403, 410}
    assert responses[1].status_code == 410
    assert responses[2].status_code == 410
    assert {response.status_code for response in responses} - {410} == {403}
    assert {response.status_code for response in scoped_lists} == {403, 410}
    assert scoped_lists[1].status_code == 410
    assert scoped_lists[2].status_code == 410
    assert {response.status_code for response in scoped_lists} - {410} == {403}


@pytest.mark.asyncio
async def test_unscoped_issue_release_and_sprint_lists_are_rejected(db_session, app_client):
    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        responses = [
            await c.get("/api/v1/issues/"),
            await c.get("/api/v1/sprints/"),
            await c.get("/api/v1/releases/"),
        ]
    # JR-M06: /issues/ is a 410 stub now; the unscoped lists stay 400.
    assert responses[0].status_code == 410
    assert {response.status_code for response in responses[1:]} == {400}
