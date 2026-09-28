"""Tests for CI Verification and Delivery Artifact Revision Binding (P13)."""

import uuid
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.delivery.verification import (
    VerificationStatus,
    promote_delivery_with_ci_check,
    verify_ci_artifact_binding,
)
from app.models.audit_log import AuditLog
from app.models.delivery_artifact import DeliveryArtifact
from app.models.project import Project
from app.models.team import MemberRole, ProjectMember
from app.models.user import User
from app.models.work_item import WorkItem, WorkItemStatus


async def _setup_delivery_env(db_session: AsyncSession):
    user = User(
        username=f"ci-user-{uuid.uuid4().hex[:8]}",
        email=f"ci-{uuid.uuid4().hex[:8]}@example.com",
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()

    project = Project(
        name=f"CI Project {uuid.uuid4().hex[:6]}",
        key=f"CP{uuid.uuid4().hex[:4].upper()}",
        owner_id=user.id,
    )
    db_session.add(project)
    await db_session.flush()

    member = ProjectMember(
        project_id=project.id,
        user_id=user.id,
        role=MemberRole.owner.value,
    )
    db_session.add(member)

    artifact = DeliveryArtifact(
        project_id=project.id,
        created_by=user.id,
        kind="change_snapshot",
        head_revision="a1b2c3d4e5f67890",
        base_revision="0987654321fedcba",
        sha256="11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff",
        size_bytes=1024,
        storage_path="/tmp/fake_storage/artifact.bin",
    )
    db_session.add(artifact)

    work_item = WorkItem(
        project_id=project.id,
        reporter_id=user.id,
        owner_id=user.id,
        title="Payment webhook integration",
        status=WorkItemStatus.needs_validation.value,
        revision=1,
    )
    db_session.add(work_item)
    await db_session.commit()
    await db_session.refresh(user)
    await db_session.refresh(project)
    await db_session.refresh(artifact)
    await db_session.refresh(work_item)

    return user, project, artifact, work_item


@pytest.mark.asyncio
async def test_ci_sha_match_and_success_verifies(db_session):
    user, project, artifact, work_item = await _setup_delivery_env(db_session)

    verdict = await verify_ci_artifact_binding(
        db_session,
        artifact=artifact,
        ci_head_sha="a1b2c3d4e5f67890",
        ci_status="success",
        user_id=user.id,
    )

    assert verdict.status == VerificationStatus.check_passed
    assert verdict.can_promote_delivery is False
    assert verdict.details == {"required_check_aggregation": "not_evaluated"}
    assert verdict.expected_sha == "a1b2c3d4e5f67890"

    logs = (
        await db_session.execute(
            select(AuditLog).where(
                AuditLog.action == "delivery.ci_check_passed",
                AuditLog.entity_id == str(artifact.id),
            )
        )
    ).scalars().all()
    assert len(logs) == 1


@pytest.mark.asyncio
async def test_ci_sha_mismatch_flags_stale_revision_and_blocks_promotion(db_session):
    user, project, artifact, work_item = await _setup_delivery_env(db_session)

    verdict = await verify_ci_artifact_binding(
        db_session,
        artifact=artifact,
        ci_head_sha="ffffffffffffffff",  # Stale / divergent commit
        ci_status="success",
        user_id=user.id,
    )

    assert verdict.status == VerificationStatus.stale_revision
    assert verdict.can_promote_delivery is False
    assert "过期检查" in (verdict.warning or "")

    # Drift warning is recorded in audit logs
    logs = (
        await db_session.execute(
            select(AuditLog).where(
                AuditLog.action == "delivery.ci_verification_drift",
                AuditLog.entity_id == str(artifact.id),
            )
        )
    ).scalars().all()
    assert len(logs) == 1
    assert "stale_revision" in logs[0].changes

    # Attempting promotion fails and does not alter work item
    promoted, ver_result, updated_item = await promote_delivery_with_ci_check(
        db_session,
        user=user,
        work_item_id=work_item.id,
        artifact=artifact,
        ci_head_sha="ffffffffffffffff",
        ci_status="success",
    )
    assert promoted is False
    assert ver_result.status == VerificationStatus.stale_revision
    assert updated_item is None

    await db_session.refresh(work_item)
    assert work_item.status == WorkItemStatus.needs_validation.value


@pytest.mark.asyncio
async def test_ci_failure_blocks_promotion_even_if_sha_matches(db_session):
    user, project, artifact, work_item = await _setup_delivery_env(db_session)

    verdict = await verify_ci_artifact_binding(
        db_session,
        artifact=artifact,
        ci_head_sha="a1b2c3d4e5f67890",
        ci_status="failed",
        user_id=user.id,
    )

    assert verdict.status == VerificationStatus.failed
    assert verdict.can_promote_delivery is False

    promoted, _, _ = await promote_delivery_with_ci_check(
        db_session,
        user=user,
        work_item_id=work_item.id,
        artifact=artifact,
        ci_head_sha="a1b2c3d4e5f67890",
        ci_status="failed",
    )
    assert promoted is False
    await db_session.refresh(work_item)
    assert work_item.status == WorkItemStatus.needs_validation.value


@pytest.mark.asyncio
async def test_missing_artifact_reports_unverified(db_session):
    user, project, _, work_item = await _setup_delivery_env(db_session)

    verdict = await verify_ci_artifact_binding(
        db_session,
        artifact=None,
        ci_head_sha="a1b2c3d4e5f67890",
        ci_status="success",
        user_id=user.id,
    )

    assert verdict.status == VerificationStatus.unverified
    assert verdict.can_promote_delivery is False


@pytest.mark.asyncio
async def test_promote_delivery_updates_work_item_when_valid(db_session):
    user, project, artifact, work_item = await _setup_delivery_env(db_session)

    promoted, verdict, updated_item = await promote_delivery_with_ci_check(
        db_session,
        user=user,
        work_item_id=work_item.id,
        artifact=artifact,
        ci_head_sha="a1b2c3d4e5f67890",
        ci_status="success",
    )

    assert promoted is False
    assert verdict.status == VerificationStatus.check_passed
    assert updated_item is None
    await db_session.refresh(work_item)
    assert work_item.status == WorkItemStatus.needs_validation.value
    assert work_item.revision == 1
