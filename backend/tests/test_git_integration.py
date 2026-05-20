"""Git integration service tests."""

import json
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
