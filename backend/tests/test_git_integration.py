"""Git integration service tests."""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.git_integration.service import GitIntegrationService
from app.models.integration import Integration
from app.models.work_item import WorkItem


@pytest.fixture
def git_service():
    return GitIntegrationService()


def test_parse_push_commits_github(git_service):
    payload = {
        "ref": "refs/heads/main",
        "commits": [
            {
                "id": "abc123",
                "message": "feat: add login RD-42",
                "author": {"name": "dev"},
            },
            {
                "id": "def456",
                "message": "fix: typo",
                "author": {"name": "dev2"},
            },
        ],
    }
    result = git_service.parse_push_commits(payload)
    assert len(result) == 2
    assert result[0]["commit_sha"] == "abc123"
    assert result[0]["branch"] == "main"
    assert result[0]["author"] == "dev"
    assert result[1]["message"] == "fix: typo"


def test_parse_pull_request_github(git_service):
    payload = {
        "action": "opened",
        "number": 5,
        "pull_request": {
            "title": "Add feature X",
            "html_url": "https://github.com/org/repo/pull/5",
        },
    }
    result = git_service.parse_pull_request(payload)
    assert result["action"] == "opened"
    assert result["pr_number"] == 5
    assert result["title"] == "Add feature X"
    assert "github.com" in result["url"]


def test_parse_pull_request_gitlab(git_service):
    payload = {
        "object_kind": "merge_request",
        "merge_request": {
            "iid": 12,
            "title": "Fix bug Y",
            "url": "https://gitlab.com/org/repo/-/merge_requests/12",
        },
    }
    result = git_service.parse_pull_request(payload)
    assert result["pr_number"] == 12
    assert result["title"] == "Fix bug Y"


@pytest.mark.asyncio
async def test_match_work_item_from_commit(db_session: AsyncSession):
    # Create a work item with source_summary
    wi = WorkItem(
        title="Test WI",
        source_summary="RD-123",
    )
    db_session.add(wi)
    await db_session.flush()
    await db_session.refresh(wi)

    service = GitIntegrationService()
    matched = await service.match_work_item_from_commit("fix: bug RD-123", db_session)
    assert matched is not None
    assert matched.id == wi.id

    # No match
    matched2 = await service.match_work_item_from_commit("no reference here", db_session)
    assert matched2 is None


@pytest.mark.asyncio
async def test_handle_push_records_event(db_session: AsyncSession):
    integration = Integration(
        project_id=uuid.uuid4(),
        integration_type="github",
        name="Test",
        webhook_token="abc" * 21 + "a",
    )
    db_session.add(integration)
    await db_session.flush()
    await db_session.refresh(integration)

    service = GitIntegrationService()
    payload = {
        "ref": "refs/heads/main",
        "after": "sha123",
        "commits": [
            {"id": "sha1", "message": "init", "author": {"name": "dev"}},
        ],
    }
    result = await service.handle_push(db_session, str(integration.id), payload)
    assert result["commits_processed"] == 1
    assert result["work_items_matched"] == 0


# --- A14: governed, project-scoped advancement from git callbacks -------------


async def _seed_integration_world(db_session: AsyncSession):
    """Integration + its project item + a foreign project item (forged ref)."""
    from app.models.project import Project
    from app.models.user import User
    from app.models.work_item import WorkItem

    owner = User(
        username=f"git-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(owner)
    await db_session.flush()
    project = Project(
        name=f"Git-{uuid.uuid4().hex[:6]}",
        key=f"GT{uuid.uuid4().hex[:5].upper()}",
        owner_id=owner.id,
    )
    db_session.add(project)
    await db_session.flush()
    integration = Integration(
        project_id=project.id,
        integration_type="github",
        name="git integration",
        webhook_token="t" * 64,
    )
    db_session.add(integration)
    await db_session.flush()

    review_item = WorkItem(
        title="Linked review item",
        project_id=project.id,
        reporter_id=owner.id,
        status="ready_for_planning",
        source_summary="RD-9001",
    )
    forged = WorkItem(
        title="Forged foreign item",
        project_id=uuid.uuid4(),  # another project entirely
        reporter_id=owner.id,
        status="ready_for_planning",
        source_summary="RD-9002",
    )
    db_session.add_all([review_item, forged])
    await db_session.flush()
    return integration, review_item, forged


@pytest.mark.asyncio
async def test_push_links_item_without_changing_status(
    db_session: AsyncSession,
):
    integration, review_item, _ = await _seed_integration_world(db_session)
    service = GitIntegrationService()
    payload = {
        "ref": "refs/heads/main",
        "after": "goodsha",
        "commits": [
            {"id": "c1", "message": "implement RD-9001", "author": {"name": "dev"}},
        ],
    }
    result = await service.handle_push(db_session, str(integration.id), payload)
    assert result["work_items_matched"] == 1
    details = result["details"][0]
    assert details.get("linked") is True

    await db_session.refresh(review_item)
    assert review_item.status == "ready_for_planning"
    assert review_item.revision == 1


@pytest.mark.asyncio
async def test_forged_cross_project_reference_is_not_advanced(
    db_session: AsyncSession,
):
    integration, _, forged = await _seed_integration_world(db_session)
    service = GitIntegrationService()
    payload = {
        "ref": "refs/heads/main",
        "after": "forgedsha",
        "commits": [
            {"id": "c2", "message": "fix RD-9002", "author": {"name": "attacker"}},
        ],
    }
    result = await service.handle_push(db_session, str(integration.id), payload)
    details = result["details"][0]
    assert details.get("skipped") == "item_not_in_integration_project"

    await db_session.refresh(forged)
    assert forged.status == "ready_for_planning"


@pytest.mark.asyncio
async def test_git_link_does_not_attempt_workflow_transition(
    db_session: AsyncSession,
):
    integration, review_item, _ = await _seed_integration_world(db_session)
    review_item.status = "done"  # done has no path to in_progress
    await db_session.flush()

    service = GitIntegrationService()
    payload = {
        "ref": "refs/heads/main",
        "after": "invalidsha",
        "commits": [
            {"id": "c3", "message": "touch RD-9001", "author": {"name": "dev"}},
        ],
    }
    result = await service.handle_push(db_session, str(integration.id), payload)
    details = result["details"][0]
    assert details.get("linked") is True
    await db_session.refresh(review_item)
    assert review_item.status == "done"


@pytest.mark.asyncio
async def test_duplicate_delivery_does_not_re_advance_or_re_audit(
    db_session: AsyncSession,
):

    from app.models.audit_log import AuditLog
    from app.models.integration import GitWorkItemLink

    integration, review_item, _ = await _seed_integration_world(db_session)
    service = GitIntegrationService()
    payload = {
        "ref": "refs/heads/main",
        "after": "dupsha",
        "commits": [
            {"id": "c4", "message": "work RD-9001", "author": {"name": "dev"}},
        ],
    }
    first = await service.handle_push(db_session, str(integration.id), payload)
    assert first["details"][0].get("linked") is True
    revision_after_first = review_item.revision

    # Redelivery of the same head SHA: nothing may advance again.
    second = await service.handle_push(db_session, str(integration.id), payload)
    assert second["details"][0].get("skipped") == "duplicate_delivery"
    await db_session.refresh(review_item)
    assert review_item.revision == revision_after_first

    audits = (
        await db_session.execute(
            select(AuditLog).where(
                AuditLog.action == "work_item.status_change",
                AuditLog.entity_id == str(review_item.id),
            )
        )
    ).scalars().all()
    assert len(audits) == 0
    links = (await db_session.scalars(
        select(GitWorkItemLink).where(GitWorkItemLink.work_item_id == review_item.id)
    )).all()
    assert len(links) == 2  # one commit plus one branch


@pytest.mark.asyncio
async def test_project_key_in_commit_branch_and_pr_persists_links(
    db_session: AsyncSession, app_client, seed_project, seed_user,
):
    import httpx

    from app.models.integration import GitWorkItemLink

    item = WorkItem(
        project_id=seed_project.id,
        number=31,
        title="Implement account recovery",
        status="in_progress",
        reporter_id=seed_user.id,
    )
    integration = Integration(
        project_id=seed_project.id,
        integration_type="github",
        name="Primary repository",
        webhook_token="g" * 64,
    )
    db_session.add_all([item, integration])
    await db_session.flush()
    key = f"{seed_project.key}-31"

    service = GitIntegrationService()
    push_result = await service.handle_push(
        db_session,
        str(integration.id),
        {
            "ref": f"refs/heads/feature/{key}-account-recovery",
            "after": "head-31",
            "commits": [{
                "id": "commit-31",
                "message": f"Add recovery flow {key}",
                "url": "https://github.com/acme/app/commit/commit-31",
                "author": {"name": "Ari"},
            }],
        },
    )
    assert push_result["work_items_matched"] == 1

    pr_result = await service.handle_pr_event(
        db_session,
        str(integration.id),
        {
            "action": "opened",
            "number": 18,
            "pull_request": {
                "number": 18,
                "title": f"Review {key} account recovery",
                "body": "Add recovery validation.",
                "html_url": "https://github.com/acme/app/pull/18",
                "head": {"ref": f"feature/{key}-account-recovery"},
            },
        },
    )
    assert pr_result["linked_work_items"] == [{"work_item_id": str(item.id), "key": key}]
    types = set((await db_session.scalars(
        select(GitWorkItemLink.link_type).where(GitWorkItemLink.work_item_id == item.id)
    )).all())
    assert types == {"commit", "branch", "pull_request"}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        response = await client.get(f"/api/v1/git-integration/work-items/{item.id}/links")
    assert response.status_code == 200, response.text
    assert {link["link_type"] for link in response.json()["links"]} == types
    assert all(link["integration_name"] == "Primary repository" for link in response.json()["links"])
