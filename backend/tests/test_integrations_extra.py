"""Extra coverage for app.integrations router/service and app.ci_integration.

Webhook flows run against the in-memory DB only; all outbound HTTP connection
tests stub httpx.AsyncClient via monkeypatching — no real network traffic.
"""

import json
import uuid
from typing import cast

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

import app.integrations.service as integrations_service_module
from app.ci_integration.schemas import BuildStatusEvent
from app.ci_integration.service import CIIntegrationService
from app.execution.worker import run_worker_poll_once
from app.integrations.service import IntegrationService
from app.models.integration import Integration, IntegrationEvent, IntegrationType
from app.models.issue import Issue

INT_API = "/api/v1/integrations"


# ---------------------------------------------------------------------------
# Helpers / fakes
# ---------------------------------------------------------------------------


class FakeResponse:
    def __init__(self, status_code: int):
        self.status_code = status_code


def _patch_httpx_get(monkeypatch, status_code: int = 200, exc: Exception | None = None):
    """Replace httpx.AsyncClient with a fake that records GETs."""
    requests = []

    class FakeClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc_info):
            return False

        async def get(self, url, **kwargs):
            requests.append({"url": url, **kwargs})
            if exc is not None:
                raise exc
            return FakeResponse(status_code)

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
    return requests


async def _no_validate(url):
    return None


async def _make_integration(db_session, project_id, integration_type="github",
                            config=None, enabled=True, token=None):
    integration = Integration(
        project_id=project_id,
        integration_type=integration_type,
        name="Integration under test",
        config=config,
        webhook_token=token or (uuid.uuid4().hex + uuid.uuid4().hex),
        enabled=enabled,
    )
    db_session.add(integration)
    await db_session.flush()
    await db_session.refresh(integration)
    return integration


async def _accept_and_process_webhook(client, db_session, integration, payload):
    response = await client.post(
        f"{INT_API}/webhooks/{integration.id}/{integration.webhook_token}",
        headers={"x-delivery-id": f"test-{uuid.uuid4()}"},
        json=payload,
    )
    assert response.status_code == 200
    assert response.json()["status"] == "accepted"
    assert response.json()["processed"] is False
    await db_session.commit()
    sessions = async_sessionmaker(db_session.bind, expire_on_commit=False)
    assert await run_worker_poll_once(sessions, f"test-worker-{uuid.uuid4().hex[:8]}") == 1
    return response


@pytest_asyncio.fixture
async def client(app_client):
    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


# ---------------------------------------------------------------------------
# Router: update / delete / sync / events 404s and config handling
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_integration_not_found(client):
    res = await client.put(f"{INT_API}/{uuid.uuid4()}", json={"name": "x"})
    assert res.status_code == 404


@pytest.mark.asyncio
async def test_update_integration_serializes_config(client, db_session, seed_project):
    integration = await _make_integration(db_session, seed_project.id)
    res = await client.put(
        f"{INT_API}/{integration.id}",
        json={"config": {
            "token": "abc",
            "webhook_secret": "provider-secret",
            "repo_url": "https://example.com/r",
        }},
    )
    assert res.status_code == 200
    assert res.json()["config"] == {
        "token": "***", "webhook_secret": "***", "repo_url": "https://example.com/r",
    }

    await db_session.refresh(integration)
    assert integration.config is not None
    assert json.loads(integration.config) == {
        "token": "abc",
        "webhook_secret": "provider-secret",
        "repo_url": "https://example.com/r",
    }


@pytest.mark.asyncio
async def test_update_integration_config_null_clears(client, db_session, seed_project):
    integration = await _make_integration(
        db_session, seed_project.id, config=json.dumps({"a": 1})
    )
    res = await client.put(f"{INT_API}/{integration.id}", json={"config": None})
    assert res.status_code == 200
    assert res.json()["config"] is None


@pytest.mark.asyncio
async def test_delete_integration_not_found(client):
    res = await client.delete(f"{INT_API}/{uuid.uuid4()}")
    assert res.status_code == 404


@pytest.mark.asyncio
async def test_sync_integration_not_found(client):
    res = await client.post(f"{INT_API}/{uuid.uuid4()}/sync")
    assert res.status_code == 404


@pytest.mark.asyncio
async def test_list_events_not_found(client):
    res = await client.get(f"{INT_API}/{uuid.uuid4()}/events")
    assert res.status_code == 404


# ---------------------------------------------------------------------------
# Router: webhook receiver branches
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_webhook_disabled_integration_rejected(client, db_session, seed_project):
    integration = await _make_integration(db_session, seed_project.id, enabled=False)
    res = await client.post(
        f"{INT_API}/webhooks/{integration.id}/{integration.webhook_token}",
        json={"any": "thing"},
    )
    assert res.status_code == 400


@pytest.mark.asyncio
async def test_webhook_github_pull_request(client, db_session, seed_project):
    integration = await _make_integration(db_session, seed_project.id, "github")
    await _accept_and_process_webhook(
        client, db_session, integration, {
            "action": "opened",
            "number": 7,
            "pull_request": {"title": "Add X", "html_url": "https://github.com/p/7"},
        },
    )
    event = await db_session.scalar(select(IntegrationEvent).where(
        IntegrationEvent.integration_id == integration.id,
    ))
    assert event is not None and json.loads(event.result)["pr_number"] == 7
    assert json.loads(event.result)["title"] == "Add X"


@pytest.mark.asyncio
async def test_webhook_gitlab_merge_request(client, db_session, seed_project):
    integration = await _make_integration(db_session, seed_project.id, "gitlab")
    await _accept_and_process_webhook(
        client, db_session, integration, {
            "object_kind": "merge_request",
            "merge_request": {"iid": 3, "title": "MR", "url": "https://gitlab.com/mr/3"},
        },
    )
    event = await db_session.scalar(select(IntegrationEvent).where(
        IntegrationEvent.integration_id == integration.id,
    ))
    assert event is not None and json.loads(event.result)["pr_number"] == 3


@pytest.mark.asyncio
async def test_webhook_github_push(client, db_session, seed_project):
    integration = await _make_integration(db_session, seed_project.id, "github")
    await _accept_and_process_webhook(
        client, db_session, integration, {
            "ref": "refs/heads/main",
            "after": "sha-after",
            "commits": [
                {"id": "sha-1", "message": "feat: thing", "author": {"name": "dev"}}
            ],
        },
    )
    events = (
        await db_session.execute(
            select(IntegrationEvent).where(
                IntegrationEvent.integration_id == integration.id
            )
        )
    ).scalars().all()
    assert [e.event_type for e in events] == ["push"]
    assert json.loads(events[0].result)["commits_count"] == 1


@pytest.mark.asyncio
async def test_webhook_github_actions_success(client, db_session, seed_project):
    integration = await _make_integration(db_session, seed_project.id, "github_actions")
    await _accept_and_process_webhook(
        client, db_session, integration, {
            "workflow_run": {
                "head_branch": "main",
                "head_sha": "abc",
                "conclusion": "success",
                "html_url": "https://github.com/runs/1",
            },
            "repository": {"full_name": "org/repo"},
        },
    )
    event = await db_session.scalar(select(IntegrationEvent).where(
        IntegrationEvent.integration_id == integration.id,
    ))
    assert event is not None and json.loads(event.result)["status"] == "success"


@pytest.mark.asyncio
async def test_webhook_github_actions_failure_does_not_create_an_orphan_issue(
    client, db_session, seed_project,
):
    integration = await _make_integration(db_session, seed_project.id, "github_actions")
    await _accept_and_process_webhook(
        client, db_session, integration, {
            "workflow_run": {
                "head_branch": "main",
                "head_sha": "abc",
                "conclusion": "failure",
                "html_url": "https://github.com/runs/2",
            },
            "repository": {"full_name": "org/repo"},
        },
    )
    event = await db_session.scalar(select(IntegrationEvent).where(
        IntegrationEvent.integration_id == integration.id,
    ))
    assert event is not None and json.loads(event.result)["status"] == "failure"
    # Since commit 06c9102 a CI failure only creates an Issue when it is
    # bound to a managed delivery publication and its work item
    # (see _upsert_ci_failure_issue); an unlinked webhook must not
    # create an orphan issue.
    assert await db_session.scalar(select(func.count()).select_from(Issue)) == 0


@pytest.mark.asyncio
async def test_webhook_jenkins(client, db_session, seed_project):
    integration = await _make_integration(db_session, seed_project.id, "jenkins")
    await _accept_and_process_webhook(
        client, db_session, integration, {
            "build": {
                "status": "SUCCESS",
                "full_url": "https://jenkins.example.com/job/x/1/",
                "duration": 1000,
                "scm": {"url": "https://github.com/org/repo", "branch": "main", "commit": "c1"},
            }
        },
    )
    event = await db_session.scalar(select(IntegrationEvent).where(
        IntegrationEvent.integration_id == integration.id,
    ))
    assert event is not None and json.loads(event.result)["status"] == "SUCCESS"


@pytest.mark.asyncio
async def test_webhook_im_command_recorded(client, db_session, seed_project):
    integration = await _make_integration(db_session, seed_project.id, "feishu")
    await _accept_and_process_webhook(
        client, db_session, integration, {
            "event_id": "evt-1",
            "event": {
                "message": {
                    "message_type": "text",
                    "content": json.dumps({"text": "/bug login crashes RD-9"}),
                }
            },
        },
    )
    event = await db_session.scalar(select(IntegrationEvent).where(
        IntegrationEvent.integration_id == integration.id,
    ))
    assert event is not None
    assert event.event_type == "im_command"
    assert event.external_id == "evt-1"


@pytest.mark.asyncio
async def test_webhook_plain_im_message_recorded(client, db_session, seed_project):
    integration = await _make_integration(db_session, seed_project.id, "dingtalk")
    await _accept_and_process_webhook(
        client, db_session, integration,
        {"event_id": "evt-2", "msgtype": "text", "text": {"content": "hello"}},
    )

    events = (
        await db_session.execute(
            select(IntegrationEvent).where(
                IntegrationEvent.integration_id == integration.id
            )
        )
    ).scalars().all()
    assert [e.event_type for e in events] == ["im_message"]


# ---------------------------------------------------------------------------
# CI failures need a managed PR/WorkItem binding before creating an Issue
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_unlinked_build_failure_does_not_create_an_orphan_issue(db_session, seed_project):
    integration = await _make_integration(db_session, seed_project.id, "jenkins")
    service = CIIntegrationService()
    build_event = BuildStatusEvent(
        repo="org/repo",
        branch="main",
        status="failure",
        commit="deadbeef",
        build_url="https://ci.example.com/1",
    )
    result = await service.handle_build_event(db_session, str(integration.id), build_event)
    assert result["build_status"] == "failure"
    assert result["issue_created"] is None

    from app.models.issue import Issue

    assert await db_session.scalar(select(Issue.id)) is None


@pytest.mark.asyncio
async def test_handle_build_event_failure_without_integration_no_issue(db_session):
    service = CIIntegrationService()
    build_event = BuildStatusEvent(status="failed", commit="c", repo="r", branch="b")
    result = await service.handle_build_event(
        db_session, str(uuid.uuid4()), build_event
    )
    assert result["issue_created"] is None


# ---------------------------------------------------------------------------
# IntegrationService.test_connection — dispatch + per-type tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_test_connection_github_success(monkeypatch):
    requests = _patch_httpx_get(monkeypatch, 200)
    result = await IntegrationService.test_connection(
        IntegrationType.github, {"repo_url": "https://github.com/o/r", "token": "tok"}
    )
    assert result == {"success": True, "message": "GitHub 连接成功"}
    assert requests[0]["url"] == "https://api.github.com/user"
    assert requests[0]["headers"]["Authorization"] == "token tok"


@pytest.mark.asyncio
async def test_test_connection_github_auth_failure(monkeypatch):
    _patch_httpx_get(monkeypatch, 401)
    result = await IntegrationService.test_connection(
        IntegrationType.github, {"repo_url": "https://github.com/o/r", "token": "bad"}
    )
    assert result["success"] is False
    assert "HTTP 401" in result["message"]


@pytest.mark.asyncio
async def test_test_connection_git_missing_repo_url():
    result = await IntegrationService.test_connection(IntegrationType.github, {"token": "t"})
    assert result == {"success": False, "message": "缺少 repo_url 配置"}


@pytest.mark.asyncio
async def test_test_connection_git_missing_token():
    result = await IntegrationService.test_connection(
        IntegrationType.github, {"repo_url": "https://github.com/o/r"}
    )
    assert result == {"success": False, "message": "缺少 token 配置"}


@pytest.mark.asyncio
async def test_test_connection_gitlab_success(monkeypatch):
    monkeypatch.setattr(integrations_service_module, "validate_outbound_url", _no_validate)
    requests = _patch_httpx_get(monkeypatch, 200)
    result = await IntegrationService.test_connection(
        IntegrationType.gitlab,
        {"repo_url": "r", "token": "t", "base_url": "https://gitlab.example.com/"},
    )
    assert result == {"success": True, "message": "GitLab 连接成功"}
    assert requests[0]["url"] == "https://gitlab.example.com/api/v4/user"
    assert requests[0]["headers"]["PRIVATE-TOKEN"] == "t"


@pytest.mark.asyncio
async def test_test_connection_gitlab_failure_default_base_url(monkeypatch):
    monkeypatch.setattr(integrations_service_module, "validate_outbound_url", _no_validate)
    requests = _patch_httpx_get(monkeypatch, 403)
    result = await IntegrationService.test_connection(
        IntegrationType.gitlab, {"repo_url": "r", "token": "t"}
    )
    assert result["success"] is False
    assert "HTTP 403" in result["message"]
    assert requests[0]["url"] == "https://gitlab.com/api/v4/user"


@pytest.mark.asyncio
async def test_test_git_connection_unknown_type(monkeypatch):
    result = await IntegrationService._test_git_connection(
        IntegrationType.jenkins, {"repo_url": "r", "token": "t"}
    )
    assert result == {"success": False, "message": "未知 Git 集成类型"}


@pytest.mark.asyncio
async def test_test_connection_jenkins_missing_url():
    result = await IntegrationService.test_connection(IntegrationType.jenkins, {})
    assert result == {"success": False, "message": "缺少 Jenkins URL"}


@pytest.mark.asyncio
async def test_test_connection_jenkins_success(monkeypatch):
    monkeypatch.setattr(integrations_service_module, "validate_outbound_url", _no_validate)
    requests = _patch_httpx_get(monkeypatch, 200)
    result = await IntegrationService.test_connection(
        IntegrationType.jenkins,
        {"url": "https://jenkins.example.com/", "username": "u", "token": "t"},
    )
    assert result == {"success": True, "message": "Jenkins 连接成功"}
    assert requests[0]["url"] == "https://jenkins.example.com/api/json"
    assert requests[0]["auth"] == ("u", "t")


@pytest.mark.asyncio
async def test_test_connection_jenkins_auth_failure(monkeypatch):
    monkeypatch.setattr(integrations_service_module, "validate_outbound_url", _no_validate)
    _patch_httpx_get(monkeypatch, 500)
    result = await IntegrationService.test_connection(
        IntegrationType.jenkins, {"url": "https://jenkins.example.com"}
    )
    assert result["success"] is False
    assert "HTTP 500" in result["message"]


@pytest.mark.asyncio
async def test_test_connection_github_actions_missing_token():
    result = await IntegrationService.test_connection(IntegrationType.github_actions, {})
    assert result == {"success": False, "message": "缺少 GitHub token"}


@pytest.mark.asyncio
async def test_test_connection_github_actions_success(monkeypatch):
    _patch_httpx_get(monkeypatch, 200)
    result = await IntegrationService.test_connection(
        IntegrationType.github_actions, {"token": "t"}
    )
    assert result == {"success": True, "message": "GitHub Actions 连接成功"}


@pytest.mark.asyncio
async def test_test_connection_github_actions_failure(monkeypatch):
    _patch_httpx_get(monkeypatch, 401)
    result = await IntegrationService.test_connection(
        IntegrationType.github_actions, {"token": "bad"}
    )
    assert result["success"] is False
    assert "HTTP 401" in result["message"]


@pytest.mark.asyncio
async def test_test_ci_connection_unknown_type():
    result = await IntegrationService._test_ci_connection(IntegrationType.github, {})
    assert result == {"success": False, "message": "未知 CI/CD 集成类型"}


@pytest.mark.asyncio
async def test_test_connection_im_missing_webhook():
    result = await IntegrationService.test_connection(IntegrationType.feishu, {})
    assert result == {"success": False, "message": "缺少 webhook_url 配置"}


@pytest.mark.asyncio
async def test_test_connection_slack_success(monkeypatch):
    monkeypatch.setattr(integrations_service_module, "validate_outbound_url", _no_validate)
    requests = _patch_httpx_get(monkeypatch, 200)
    result = await IntegrationService.test_connection(
        IntegrationType.slack, {"webhook_url": "https://hooks.slack.com/x"}
    )
    assert result == {"success": True, "message": "slack 连接成功"}
    assert requests[0]["url"] == "https://hooks.slack.com/x"


@pytest.mark.asyncio
async def test_test_connection_dingtalk_failure(monkeypatch):
    monkeypatch.setattr(integrations_service_module, "validate_outbound_url", _no_validate)
    _patch_httpx_get(monkeypatch, 404)
    result = await IntegrationService.test_connection(
        IntegrationType.dingtalk, {"webhook_url": "https://hook.example.com/d"}
    )
    assert result["success"] is False
    assert "dingtalk 连接失败: HTTP 404" == result["message"]


class _UnsupportedType:
    """Duck-typed stand-in for an IntegrationType value we do not support."""

    value = "jira"


@pytest.mark.asyncio
async def test_test_connection_unsupported_type():
    result = await IntegrationService.test_connection(cast(IntegrationType, _UnsupportedType()), {})
    assert result == {"success": False, "message": "不支持的集成类型: jira"}


@pytest.mark.asyncio
async def test_test_connection_exception_caught(monkeypatch):
    async def boom(integration_type, config):
        raise RuntimeError("connection exploded")

    monkeypatch.setattr(IntegrationService, "_test_git_connection", boom)
    result = await IntegrationService.test_connection(IntegrationType.github, {})
    assert result == {"success": False, "message": "connection exploded"}


@pytest.mark.asyncio
async def test_test_connection_network_exception_reported(monkeypatch):
    _patch_httpx_get(monkeypatch, exc=httpx.ConnectError("dns down"))
    result = await IntegrationService.test_connection(
        IntegrationType.github, {"repo_url": "https://github.com/o/r", "token": "t"}
    )
    assert result["success"] is False
    assert "dns down" in result["message"]


# ---------------------------------------------------------------------------
# Schema edge cases exercised through the API
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_integration_accepts_string_config_and_redacts_lists(
    client, db_session, seed_project
):
    # config given as a JSON string (validator branch) and containing a list
    res = await client.post(
        f"{INT_API}/",
        json={
            "project_id": str(seed_project.id),
            "integration_type": "generic_webhook",
            "name": "String config",
            "config": json.dumps({"servers": [{"token": "secret-1"}, "plain"]}),
        },
    )
    assert res.status_code == 201, res.text
    config = res.json()["config"]
    assert config["servers"][0]["token"] == "***"
    assert config["servers"][1] == "plain"


@pytest.mark.asyncio
async def test_update_integration_accepts_string_config(client, db_session, seed_project):
    integration = await _make_integration(db_session, seed_project.id)
    res = await client.put(
        f"{INT_API}/{integration.id}",
        json={"config": json.dumps({"password": "hunter2", "host": "h"})},
    )
    assert res.status_code == 200
    assert res.json()["config"] == {"password": "***", "host": "h"}


@pytest.mark.asyncio
async def test_events_payload_parsed_and_invalid_json_kept(client, db_session, seed_project):
    integration = await _make_integration(db_session, seed_project.id)
    db_session.add_all(
        [
            IntegrationEvent(
                integration_id=integration.id,
                event_type="custom",
                payload=json.dumps({"a": 1}),
                processed=True,
            ),
            IntegrationEvent(
                integration_id=integration.id,
                event_type="custom",
                payload="not-json{{",
                processed=False,
            ),
            IntegrationEvent(
                integration_id=integration.id,
                event_type="custom",
                payload=None,
                processed=False,
            ),
        ]
    )
    await db_session.flush()

    res = await client.get(f"{INT_API}/{integration.id}/events")
    assert res.status_code == 200
    payloads = [e["payload"] for e in res.json()]
    assert {"a": 1} in payloads
    assert "not-json{{" in payloads
    assert None in payloads
