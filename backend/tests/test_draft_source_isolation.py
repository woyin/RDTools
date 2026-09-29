"""Source and access isolation for the test case draft lifecycle (D01).

Every draft entry point (list, detail, generate, adopt, reject) enforces the
caller's identity in the use case: an invisible source can never trigger a
model call, and list/detail visibility agree.
"""

import json
import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.ai.providers.base import AIProvider
from app.ai.service import AIService, get_ai_service
from app.main import app
from app.models.project import Project
from app.models.user import User
from app.models.work_item import WorkItem

PAYLOAD = json.dumps({"test_cases": [{"title": "case-1", "steps": "s", "expected": "e"}]})


class _CountingProvider(AIProvider):
    def __init__(self):
        self.calls = 0

    async def chat_completion(self, messages, **kwargs):
        self.calls += 1
        return PAYLOAD

    async def stream_completion(self, messages, **kwargs):
        yield PAYLOAD


async def _client(app_instance):
    transport = ASGITransport(app=app_instance)
    return AsyncClient(transport=transport, base_url="http://testserver")


@pytest.fixture
def counting_ai(seed_user):
    provider = _CountingProvider()

    def _factory():
        return AIService(provider=provider)

    app.dependency_overrides[get_ai_service] = _factory
    yield provider
    app.dependency_overrides.pop(get_ai_service, None)


async def _foreign_world(db_session, seed_user):
    """A project the caller has no membership in, holding one requirement."""
    stranger = User(
        username=f"foreign-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(stranger)
    await db_session.flush()
    project = Project(
        name=f"Foreign-{uuid.uuid4().hex[:6]}",
        key=f"F{uuid.uuid4().hex[:6].upper()}",
        owner_id=stranger.id,
    )
    db_session.add(project)
    await db_session.flush()
    # JR-M08: requirements are requirement-kind work items.
    requirement = WorkItem(
        project_id=project.id,
        title="Secret requirement",
        description="internal only",
        type="story",
        requirement_kind="functional",
        reporter_id=stranger.id,
        revision=1,
    )
    db_session.add(requirement)
    await db_session.flush()
    return project, requirement


@pytest.mark.asyncio
async def test_generation_from_invisible_source_never_calls_model(
    db_session, app_client, seed_user, counting_ai
):
    project, requirement = await _foreign_world(db_session, seed_user)
    async with await _client(app_client) as c:
        response = await c.post(
            "/api/v1/test-cases/drafts/generate",
            json={"requirement_id": str(requirement.id), "test_type": "functional"},
        )
    assert response.status_code == 403
    assert counting_ai.calls == 0  # the source text never reached a model


@pytest.mark.asyncio
async def test_cross_project_requirement_work_item_combination_rejected(
    db_session, app_client, seed_project, seed_user, counting_ai
):
    foreign_project, _ = await _foreign_world(db_session, seed_user)
    requirement = WorkItem(
        project_id=foreign_project.id,
        title="Foreign req",
        type="story",
        requirement_kind="functional",
        reporter_id=seed_user.id,
        revision=1,
    )
    db_session.add(requirement)
    await db_session.flush()
    work_item = WorkItem(
        title="Own item", project_id=seed_project.id, reporter_id=seed_user.id
    )
    db_session.add(work_item)
    await db_session.flush()

    async with await _client(app_client) as c:
        response = await c.post(
            "/api/v1/test-cases/drafts/generate",
            json={
                "requirement_id": str(requirement.id),
                "work_item_id": str(work_item.id),
                "test_type": "functional",
            },
        )
    assert response.status_code == 422
    assert "同一项目" in response.json()["detail"]
    assert counting_ai.calls == 0


@pytest.mark.asyncio
async def test_draft_list_without_project_filters_to_visible(
    db_session, app_client, seed_project, seed_user, counting_ai
):
    await _foreign_world(db_session, seed_user)

    async with await _client(app_client) as c:
        r = await c.get("/api/v1/test-cases/drafts")
        assert r.status_code == 200
        # The unfiltered list must not leak foreign projects' drafts; the
        # caller sees none because they created none yet.
        assert r.json() == []


@pytest.mark.asyncio
async def test_draft_detail_matches_list_visibility(
    db_session, app_client, seed_user, counting_ai
):
    foreign_project, requirement = await _foreign_world(db_session, seed_user)
    from app.models.test_case_draft import TestCaseDraft

    draft = TestCaseDraft(
        project_id=foreign_project.id,
        requirement_id=requirement.id,
        suggested_by=seed_user.id,
        test_type="functional",
        payload={"test_cases": [{"title": "hidden"}]},
    )
    db_session.add(draft)
    await db_session.flush()

    async with await _client(app_client) as c:
        listed = await c.get("/api/v1/test-cases/drafts")
        assert listed.status_code == 200
        assert listed.json() == []  # not in the visible list

        detail = await c.get(f"/api/v1/test-cases/drafts/{draft.id}")
        # Not readable by id: the platform-wide non-member 403, matching the
        # work item single-item read behavior.
        assert detail.status_code == 403


@pytest.mark.asyncio
async def test_scope_restricted_identity_cannot_generate_from_outside_scope(
    db_session, app_client, seed_user, seed_project, counting_ai
):
    """A scoped credential cannot reach a source outside its project scope."""
    from app.core.execution_context import ExecutionContext
    from app.core.execution_context import (
        reset_execution_context,
        set_execution_context,
    )

    foreign_project, requirement = await _foreign_world(db_session, seed_user)

    scope_token = set_execution_context(
        ExecutionContext.from_authentication(
            seed_user,
            entrypoint="mcp",
            scopes={"projects": [str(seed_project.id)], "entities": []},
        )
    )
    try:
        async with await _client(app_client) as c:
            response = await c.post(
                "/api/v1/test-cases/drafts/generate",
                json={"requirement_id": str(requirement.id), "test_type": "functional"},
            )
    finally:
        reset_execution_context(scope_token)

    assert response.status_code == 404
    assert counting_ai.calls == 0
