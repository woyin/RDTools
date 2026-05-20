"""CI/CD integration service tests."""

import pytest

from app.ci_integration.schemas import BuildStatusEvent
from app.ci_integration.service import CIIntegrationService


@pytest.fixture
def ci_service():
    return CIIntegrationService()


def test_parse_github_actions(ci_service):
    payload = {
        "workflow_run": {
            "head_branch": "feature/x",
            "head_sha": "abc123",
            "conclusion": "success",
            "html_url": "https://github.com/org/repo/actions/runs/1",
            "status": "completed",
        },
        "repository": {
            "full_name": "org/repo",
        },
    }
    result = ci_service.parse_github_actions(payload)
    assert isinstance(result, BuildStatusEvent)
    assert result.repo == "org/repo"
    assert result.branch == "feature/x"
    assert result.status == "success"
    assert result.commit == "abc123"


def test_parse_github_actions_failure(ci_service):
    payload = {
        "workflow_run": {
            "head_branch": "main",
            "head_sha": "def456",
            "conclusion": "failure",
            "html_url": "https://github.com/org/repo/actions/runs/2",
            "status": "completed",
        },
        "repository": {
            "full_name": "org/repo",
        },
    }
    result = ci_service.parse_github_actions(payload)
    assert result.status == "failure"


def test_parse_jenkins(ci_service):
    payload = {
        "build": {
            "full_url": "https://jenkins.example.com/job/myjob/1/",
            "status": "SUCCESS",
            "duration": 120000,
            "scm": {
                "url": "https://github.com/org/repo",
                "branch": "main",
                "commit": "ghi789",
            },
        },
    }
    result = ci_service.parse_jenkins(payload)
    assert result.repo == "https://github.com/org/repo"
    assert result.branch == "main"
    assert result.status == "SUCCESS"
    assert result.commit == "ghi789"
    assert result.duration == 120000


def test_parse_jenkins_minimal(ci_service):
    payload = {
        "build": {
            "url": "https://jenkins.example.com/job/x/1/",
            "phase": "FINALIZED",
        },
    }
    result = ci_service.parse_jenkins(payload)
    assert result.status == "FINALIZED"


@pytest.mark.asyncio
async def test_handle_build_event_records_event(db_session):
    import json
    import uuid

    from app.models.integration import Integration

    integration = Integration(
        project_id=uuid.uuid4(),
        integration_type="github_actions",
        name="CI Test",
        webhook_token="x" * 64,
    )
    db_session.add(integration)
    await db_session.flush()
    await db_session.refresh(integration)

    service = CIIntegrationService()
    build_event = BuildStatusEvent(
        repo="org/repo",
        branch="main",
        status="success",
        commit="abc123",
        build_url="https://example.com/build/1",
    )
    result = await service.handle_build_event(db_session, str(integration.id), build_event)
    assert result["build_status"] == "success"
    assert result["commit"] == "abc123"
    assert result["issue_created"] is None  # success should not create issue
