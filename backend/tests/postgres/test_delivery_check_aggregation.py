"""Independent PostgreSQL sessions serialize duplicate provider attempts."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.ci_integration.schemas import BuildStatusEvent
from app.delivery.publication import create_publication_intent
from app.delivery.publication_schemas import PublicationIntentCreate
from app.delivery.verification import (
    record_provider_check_event,
    summarize_publication_checks,
)
from app.models.delivery_check import DeliveryCheckAttempt
from app.models.delivery_artifact import DeliveryArtifact
from app.models.integration import Integration
from app.models.project import Project
from app.models.repository import Repository
from app.models.user import User
from app.models.work_item import WorkItem
from app.work_items.access import WorkItemPrincipal
from tests.fixtures.publication import create_approved_publication_source


@pytest.mark.asyncio
@pytest.mark.ai_native_ci
async def test_concurrent_provider_receipts_keep_one_authoritative_postgres_attempt(
    pg_session,
    pg_session_factory,
):
    user = User(
        username=f"ci-{uuid.uuid4().hex[:8]}",
        email=f"ci-{uuid.uuid4().hex[:8]}@example.test",
    )
    pg_session.add(user)
    await pg_session.flush()
    project = Project(
        name="Concurrent CI attempts",
        key=f"C{uuid.uuid4().hex[:7].upper()}",
        owner_id=user.id,
    )
    pg_session.add(project)
    await pg_session.flush()
    source = await create_approved_publication_source(pg_session, user, project)
    intent = await create_publication_intent(
        pg_session,
        WorkItemPrincipal(user),
        PublicationIntentCreate(
            operation_id=f"ci-{uuid.uuid4().hex}",
            project_id=uuid.UUID(source["project_id"]),
            repository_id=uuid.UUID(source["repository_id"]),
            artifact_id=uuid.UUID(source["artifact_id"]),
            approval_id=uuid.UUID(source["approval_id"]),
            target_branch=source["target_branch"],
        ),
    )
    intent.provider_pr_id = "42"
    intent.provider_pr_url = "https://github.com/example/publication-repo/pull/42"
    repository = await pg_session.get(Repository, intent.repository_id)
    assert repository is not None
    integration = Integration(
        project_id=project.id,
        integration_type="github_actions",
        name="GitHub Actions",
        config=json.dumps(
            {
                "repo_url": repository.url,
                "token": "test-token",
                "required_checks": ["Build"],
            }
        ),
        webhook_token=f"ci-{uuid.uuid4().hex}",
    )
    pg_session.add(integration)
    await pg_session.commit()

    event = BuildStatusEvent(
        repo="example/publication-repo",
        status="success",
        commit="head-v1",
        build_url="https://github.com/example/publication-repo/actions/runs/7001",
        check_name="Build",
        provider_run_id="7001",
        attempt_number=1,
        pull_request_numbers=[42],
        check_status="completed",
        conclusion="success",
        provider_created_at=datetime.now(UTC),
        provider_updated_at=datetime.now(UTC),
        completed_at=datetime.now(UTC),
    )

    async def deliver(delivery_id: str):
        async with pg_session_factory() as db:
            current_integration = await db.get(Integration, integration.id)
            assert current_integration is not None
            await record_provider_check_event(
                db,
                integration=current_integration,
                event=event,
                delivery_id=delivery_id,
            )
            await db.commit()

    await asyncio.gather(deliver("ci-pg-delivery-a"), deliver("ci-pg-delivery-b"))

    async with pg_session_factory() as reader:
        assert await reader.scalar(select(func.count()).select_from(DeliveryCheckAttempt)) == 1
        summary = await summarize_publication_checks(reader, intent.id)
        assert summary.state.value == "verified"


@pytest.mark.asyncio
@pytest.mark.ai_native_ci
async def test_concurrent_failed_attempts_create_one_work_item_issue(
    pg_session,
    pg_session_factory,
):
    user = User(
        username=f"ci-fail-{uuid.uuid4().hex[:8]}",
        email=f"ci-fail-{uuid.uuid4().hex[:8]}@example.test",
    )
    pg_session.add(user)
    await pg_session.flush()
    project = Project(
        name="Concurrent CI failure issues",
        key=f"F{uuid.uuid4().hex[:7].upper()}",
        owner_id=user.id,
    )
    pg_session.add(project)
    await pg_session.flush()
    work_item = WorkItem(
        project_id=project.id,
        reporter_id=user.id,
        owner_id=user.id,
        title="Resolve the failed CI check",
        status="needs_validation",
        revision=1,
    )
    pg_session.add(work_item)
    await pg_session.flush()
    source = await create_approved_publication_source(pg_session, user, project)
    intent = await create_publication_intent(
        pg_session,
        WorkItemPrincipal(user),
        PublicationIntentCreate(
            operation_id=f"ci-failure-{uuid.uuid4().hex}",
            project_id=uuid.UUID(source["project_id"]),
            repository_id=uuid.UUID(source["repository_id"]),
            artifact_id=uuid.UUID(source["artifact_id"]),
            approval_id=uuid.UUID(source["approval_id"]),
            target_branch=source["target_branch"],
        ),
    )
    intent.provider_pr_id = "42"
    intent.provider_pr_url = "https://github.com/example/publication-repo/pull/42"
    artifact = await pg_session.get(DeliveryArtifact, intent.artifact_id)
    assert artifact is not None
    artifact.work_item_id = work_item.id
    repository = await pg_session.get(Repository, intent.repository_id)
    assert repository is not None
    integration = Integration(
        project_id=project.id,
        integration_type="github_actions",
        name="GitHub Actions",
        config=json.dumps(
            {
                "repo_url": repository.url,
                "token": "test-token",
                "required_checks": ["Build"],
            }
        ),
        webhook_token=f"ci-{uuid.uuid4().hex}",
    )
    pg_session.add(integration)
    await pg_session.commit()

    async def deliver(attempt_number: int):
        event_time = datetime.now(UTC) + timedelta(seconds=attempt_number)
        event = BuildStatusEvent(
            repo="example/publication-repo",
            status="failure",
            commit="head-v1",
            build_url=f"https://github.com/example/publication-repo/actions/runs/{attempt_number}",
            check_name="Build",
            provider_run_id="7001",
            attempt_number=attempt_number,
            pull_request_numbers=[42],
            check_status="completed",
            conclusion="failure",
            provider_created_at=event_time,
            provider_updated_at=event_time,
            completed_at=event_time,
        )
        async with pg_session_factory() as db:
            current_integration = await db.get(Integration, integration.id)
            assert current_integration is not None
            await record_provider_check_event(
                db,
                integration=current_integration,
                event=event,
                delivery_id=f"ci-fail-{attempt_number}",
            )
            await db.commit()

    await asyncio.gather(deliver(1), deliver(2))

    async with pg_session_factory() as reader:
        # JR-M06: the CI failure unit is a bug-type work item keyed by source_key.
        bugs = list(
            await reader.scalars(
                select(WorkItem).where(
                    WorkItem.type == "bug",
                    WorkItem.source_key.like(f"ci:{intent.id}:%"),
                )
            )
        )
        assert len(bugs) == 1
        assert bugs[0].source_key.startswith(f"ci:{intent.id}:")
