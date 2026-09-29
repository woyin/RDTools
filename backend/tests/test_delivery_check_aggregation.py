"""Repeatable acceptance cases for exact-revision required CI checks."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.ci_integration.service import CIIntegrationService
from app.ci_integration.service import GitHubCheckRunsProvider
from app.ci_integration.schemas import BuildStatusEvent
from app.delivery.publication import create_publication_intent
from app.delivery.publication_schemas import PublicationIntentCreate
from app.delivery.verification import (
    record_provider_pull_request_head,
    summarize_publication_checks,
)
from app.models.integration import Integration
from app.models.project import Project
from app.models.repository import Repository
from app.models.user import User
from app.models.work_item import WorkItem
from app.work_items.access import WorkItemPrincipal
from app.execution.worker import run_worker_poll_once
from app.integrations.schemas import IntegrationCreate, IntegrationUpdate
from tests.fixtures.publication import create_approved_publication_source

_STARTED_AT = datetime.now(UTC).replace(microsecond=0)


@pytest.mark.ai_native_ci
@pytest.mark.parametrize(
    "config",
    [
        {"required_checks": "Build"},
        {"required_checks": []},
        {"required_checks": [""]},
        {"required_checks": ["Build", "Build"]},
        {"required_checks": ["x" * 256]},
        {"required_checks": ["Build", *[f"Check {index}" for index in range(100)]]},
    ],
)
def test_integration_schemas_reject_invalid_required_check_policies(config):
    with pytest.raises(ValueError):
        IntegrationCreate(
            project_id=uuid.uuid4(),
            integration_type="github_actions",
            name="CI",
            config=config,
        )
    with pytest.raises(ValueError):
        IntegrationUpdate(config=config)


@pytest.mark.ai_native_ci
def test_integration_schemas_normalize_required_check_names():
    create = IntegrationCreate(
        project_id=uuid.uuid4(),
        integration_type="github_actions",
        name="CI",
        config={"required_checks": [" Build ", "Tests"]},
    )
    update = IntegrationUpdate(config={"required_checks": [" Tests "]})

    assert create.config == {"required_checks": ["Build", "Tests"]}
    assert update.config == {"required_checks": ["Tests"]}


def _event_time(minutes: int) -> str:
    return (_STARTED_AT + timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")


async def _publication_with_ci_policy(db, user: User, project: Project):
    source = await create_approved_publication_source(db, user, project)
    intent = await create_publication_intent(
        db,
        WorkItemPrincipal(user),
        PublicationIntentCreate(
            operation_id=f"ci-publication-{uuid.uuid4().hex}",
            project_id=uuid.UUID(source["project_id"]),
            repository_id=uuid.UUID(source["repository_id"]),
            artifact_id=uuid.UUID(source["artifact_id"]),
            approval_id=uuid.UUID(source["approval_id"]),
            target_branch=source["target_branch"],
        ),
    )
    intent.provider_pr_id = "42"
    intent.provider_pr_url = "https://github.com/example/publication-repo/pull/42"
    repository = await db.get(Repository, intent.repository_id)
    assert repository is not None
    integration = Integration(
        project_id=project.id,
        integration_type="github_actions",
        name="CI checks",
        config=json.dumps(
            {
                "repo_url": repository.url,
                "token": "test-read-only-token",
                "required_checks": ["Build", "Tests"],
            }
        ),
        webhook_token=f"ci-{uuid.uuid4().hex}",
    )
    db.add(integration)
    await db.flush()
    return intent, integration


def _workflow_run(
    *,
    identity: str,
    attempt: int,
    status: str,
    conclusion: str | None,
    updated_at: str,
    head_sha: str = "head-v1",
    repo: str = "example/publication-repo",
) -> dict:
    return {
        "repository": {"full_name": repo},
        "workflow_run": {
            "id": 7001 if identity == "Build" else 7002,
            "name": identity,
            "run_attempt": attempt,
            "head_sha": head_sha,
            "head_branch": "rdtools/publish/42",
            "status": status,
            "conclusion": conclusion,
            "pull_requests": [{"number": 42}],
            "created_at": "2026-09-28T08:00:00Z",
            "run_started_at": "2026-09-28T08:00:00Z",
            "updated_at": updated_at,
            "html_url": f"https://github.com/example/publication-repo/actions/runs/{identity}",
        },
    }


async def _record(db, integration: Integration, payload: dict, delivery_id: str) -> None:
    await CIIntegrationService().handle_provider_check_event(
        db,
        integration,
        event_type="workflow_run",
        payload=payload,
        delivery_id=delivery_id,
    )


@pytest.mark.asyncio
@pytest.mark.ai_native_ci
async def test_every_required_check_for_exact_pr_revision_and_current_attempt_must_pass(
    db_session,
    seed_user: User,
    seed_project: Project,
):
    intent, integration = await _publication_with_ci_policy(
        db_session,
        seed_user,
        seed_project,
    )

    await _record(
        db_session,
        integration,
        _workflow_run(
            identity="Build",
            attempt=1,
            status="completed",
            conclusion="success",
            updated_at=_event_time(5),
        ),
        "build-success-1",
    )
    summary = await summarize_publication_checks(db_session, intent.id)
    assert summary.state == "pending"
    assert summary.missing_checks == ["Tests"]

    await _record(
        db_session,
        integration,
        _workflow_run(
            identity="Tests",
            attempt=1,
            status="completed",
            conclusion="failure",
            updated_at=_event_time(6),
        ),
        "tests-failure-1",
    )
    summary = await summarize_publication_checks(db_session, intent.id)
    assert summary.state == "failed"
    assert summary.failed_checks == ["Tests"]

    await _record(
        db_session,
        integration,
        _workflow_run(
            identity="Tests",
            attempt=2,
            status="in_progress",
            conclusion=None,
            updated_at=_event_time(9),
        ),
        "tests-running-2",
    )
    summary = await summarize_publication_checks(db_session, intent.id)
    assert summary.state == "pending"

    await _record(
        db_session,
        integration,
        _workflow_run(
            identity="Tests",
            attempt=2,
            status="completed",
            conclusion="success",
            updated_at=_event_time(10),
        ),
        "tests-success-2",
    )
    await _record(
        db_session,
        integration,
        _workflow_run(
            identity="Tests",
            attempt=1,
            status="completed",
            conclusion="failure",
            updated_at=_event_time(6),
        ),
        "tests-late-failure-1",
    )

    summary = await summarize_publication_checks(db_session, intent.id)
    assert summary.state == "verified"
    assert {check.name: check.attempt_number for check in summary.checks} == {
        "Build": 1,
        "Tests": 2,
    }


@pytest.mark.asyncio
@pytest.mark.ai_native_ci
async def test_wrong_repository_and_new_head_cannot_reuse_old_check_set(
    db_session,
    seed_user: User,
    seed_project: Project,
):
    intent, integration = await _publication_with_ci_policy(
        db_session,
        seed_user,
        seed_project,
    )
    service = CIIntegrationService()

    with pytest.raises(ValueError, match="repository"):
        await service.handle_provider_check_event(
            db_session,
            integration,
            event_type="workflow_run",
            payload=_workflow_run(
                identity="Build",
                attempt=1,
                status="completed",
                conclusion="success",
                updated_at=_event_time(5),
                repo="attacker/other",
            ),
            delivery_id="wrong-repository",
        )

    await _record(
        db_session,
        integration,
        _workflow_run(
            identity="Build",
            attempt=1,
            status="completed",
            conclusion="success",
            updated_at=_event_time(5),
            head_sha="head-v1",
        ),
        "build-old-head",
    )
    assert await record_provider_pull_request_head(
        db_session,
        integration=integration,
        payload={
            "action": "synchronize",
            "repository": {"full_name": "example/publication-repo"},
            "pull_request": {
                "number": 42,
                "updated_at": _event_time(15),
                "head": {"sha": "head-v2"},
            },
        },
    )

    summary = await summarize_publication_checks(db_session, intent.id)
    assert summary.state == "stale"
    assert summary.expected_head_sha == "head-v1"
    assert summary.observed_head_sha == "head-v2"


@pytest.mark.asyncio
@pytest.mark.ai_native_ci
async def test_reconciliation_refuses_checks_when_provider_head_moved(
    db_session,
    seed_user: User,
    seed_project: Project,
):
    from app.ci_integration.service import reconcile_publication_checks

    intent, _integration = await _publication_with_ci_policy(
        db_session,
        seed_user,
        seed_project,
    )

    class ProviderStub:
        check_query_called = False

        async def get_pull_request_head(self, **_kwargs):
            return "head-v2", _STARTED_AT + timedelta(minutes=20)

        async def list_latest_checks(self, **_kwargs):
            self.check_query_called = True
            raise AssertionError("must not read checks for an unapproved head")

    provider = ProviderStub()
    summary = await reconcile_publication_checks(
        db_session,
        intent.id,
        provider=provider,
    )

    assert summary.state == "stale"
    assert summary.expected_head_sha == "head-v1"
    assert summary.observed_head_sha == "head-v2"
    assert provider.check_query_called is False


@pytest.mark.asyncio
@pytest.mark.ai_native_ci
async def test_failure_issue_is_linked_to_work_item_and_deduplicated_across_attempts(
    db_session,
    seed_user: User,
    seed_project: Project,
):
    from app.models.delivery_artifact import DeliveryArtifact

    work_item = WorkItem(
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        owner_id=seed_user.id,
        title="Track the failing CI delivery",
        status="needs_validation",
        revision=1,
    )
    db_session.add(work_item)
    await db_session.flush()
    intent, integration = await _publication_with_ci_policy(
        db_session,
        seed_user,
        seed_project,
    )
    artifact = await db_session.get(DeliveryArtifact, intent.artifact_id)
    assert artifact is not None
    artifact.work_item_id = work_item.id

    for attempt, delivery in ((1, "tests-fail-1"), (2, "tests-fail-2")):
        await _record(
            db_session,
            integration,
            _workflow_run(
                identity="Tests",
                attempt=attempt,
                status="completed",
                conclusion="failure",
                updated_at=_event_time(attempt),
            ),
            delivery,
        )

    # JR-M06: the CI failure unit is a bug-type work item, keyed by
    # source_key (ci:{publication}:{check-digest}) instead of related_work_item_id.
    bug = await db_session.scalar(
        select(WorkItem).where(
            WorkItem.type == "bug",
            WorkItem.source_key.like(f"ci:{intent.id}:%"),
        )
    )
    assert bug is not None
    assert bug.source_key.startswith(f"ci:{intent.id}:")
    assert (
        await db_session.scalar(
            select(func.count())
            .select_from(WorkItem)
            .where(
                WorkItem.type == "bug",
                WorkItem.source_key.like(f"ci:{intent.id}:%"),
            )
        )
        == 1
    )


@pytest.mark.asyncio
@pytest.mark.ai_native_ci
async def test_durable_github_workflow_webhook_updates_the_publication_check_api(
    db_session,
    app_client,
    seed_user: User,
    seed_project: Project,
):
    intent, integration = await _publication_with_ci_policy(
        db_session,
        seed_user,
        seed_project,
    )
    await db_session.commit()
    sessions = async_sessionmaker(db_session.bind, expire_on_commit=False)
    payload = _workflow_run(
        identity="Build",
        attempt=1,
        status="completed",
        conclusion="success",
        updated_at=_event_time(5),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client),
        base_url="http://testserver",
    ) as client:
        received = await client.post(
            f"/api/v1/integrations/webhooks/{integration.id}/{integration.webhook_token}",
            headers={
                "x-github-delivery": "d07-workflow-delivery-1",
                "x-github-event": "workflow_run",
            },
            json=payload,
        )
    assert received.status_code == 200, received.text
    assert received.json()["delivery_status"] == "received"
    assert await run_worker_poll_once(sessions, "d07-ci-worker") == 1

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_client),
        base_url="http://testserver",
    ) as client:
        summary = await client.get(f"/api/v1/delivery/publications/{intent.id}/checks")

    assert summary.status_code == 200, summary.text
    assert summary.json()["state"] == "pending"
    assert summary.json()["missing_checks"] == ["Tests"]
    assert summary.json()["checks"][0]["name"] == "Build"
    assert summary.json()["checks"][0]["state"] == "passed"


@pytest.mark.asyncio
@pytest.mark.ai_native_ci
async def test_missing_webhook_events_can_be_reconciled_from_provider_latest_checks(
    db_session,
    seed_user: User,
    seed_project: Project,
):
    from app.ci_integration.service import reconcile_publication_checks

    intent, integration = await _publication_with_ci_policy(
        db_session,
        seed_user,
        seed_project,
    )

    class ProviderStub:
        calls: list[dict] = []

        async def get_pull_request_head(self, **kwargs):
            self.calls.append({"head": kwargs})
            return "head-v1", _STARTED_AT

        async def list_latest_checks(self, **kwargs):
            self.calls.append({"checks": kwargs})
            return [
                BuildStatusEvent(
                    repo="example/publication-repo",
                    status="success",
                    commit="head-v1",
                    build_url="https://github.com/example/publication-repo/actions/runs/1",
                    check_name=name,
                    provider_run_id=f"run-{name}",
                    attempt_number=1,
                    pull_request_numbers=[42],
                    check_status="completed",
                    conclusion="success",
                    provider_created_at=_STARTED_AT,
                    provider_updated_at=_STARTED_AT + timedelta(minutes=2),
                    completed_at=_STARTED_AT + timedelta(minutes=2),
                )
                for name in ("Build", "Tests")
            ]

    provider = ProviderStub()
    summary = await reconcile_publication_checks(
        db_session,
        intent.id,
        provider=provider,
    )

    assert provider.calls == [
        {
            "head": {
                "repository_url": "https://github.com/example/publication-repo.git",
                "pull_request_number": 42,
            }
        },
        {
            "checks": {
                "repository_url": "https://github.com/example/publication-repo.git",
                "head_sha": "head-v1",
                "pull_request_number": 42,
            }
        },
    ]
    assert summary.state == "verified"
    assert summary.missing_checks == []


@pytest.mark.asyncio
@pytest.mark.ai_native_ci
async def test_github_provider_adapter_reads_only_latest_check_runs(
    monkeypatch,
):
    from app.ci_integration import service as ci_service

    calls: list[dict] = []

    class Response:
        status_code = 200

        def __init__(self, body):
            self.body = body

        def json(self):
            return self.body

    class Client:
        def __init__(self, **kwargs):
            calls.append({"client_options": kwargs})

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url, *, headers, params=None):
            calls.append({"url": url, "headers": headers, "params": params})
            if "/pulls/" in url:
                return Response(
                    {
                        "head": {"sha": "head-v1"},
                        "updated_at": _event_time(2),
                    }
                )
            return Response(
                {
                    "total_count": 1,
                    "check_runs": [
                        {
                            "id": 7001,
                            "name": "Build",
                            "head_sha": "head-v1",
                            "status": "completed",
                            "conclusion": "success",
                            "started_at": _event_time(1),
                            "completed_at": _event_time(2),
                            "html_url": "https://github.com/example/publication-repo/actions/runs/7001",
                        }
                    ],
                }
            )

    async def no_network_validation(_url):
        return None

    monkeypatch.setattr(ci_service.httpx, "AsyncClient", Client)
    monkeypatch.setattr(ci_service, "validate_outbound_url", no_network_validation)
    provider = GitHubCheckRunsProvider("read-only-token")
    head_sha, _updated_at = await provider.get_pull_request_head(
        repository_url="https://github.com/example/publication-repo.git",
        pull_request_number=42,
    )
    events = await provider.list_latest_checks(
        repository_url="https://github.com/example/publication-repo.git",
        head_sha="head-v1",
        pull_request_number=42,
    )

    assert head_sha == "head-v1"
    assert len(events) == 1
    assert events[0].check_name == "Build"
    assert events[0].pull_request_numbers == [42]
    request = calls[3]
    assert request["url"] == (
        "https://api.github.com/repos/example/publication-repo/commits/head-v1/check-runs"
    )
    assert request["params"]["filter"] == "latest"
    assert request["headers"]["Authorization"] == "Bearer read-only-token"
    assert calls[0]["client_options"]["follow_redirects"] is False
    assert calls[2]["client_options"]["follow_redirects"] is False
