"""CI Verification and Delivery Artifact Revision Binding (P13).

Prevents delivery status drift by binding CI build/check results to the exact
code snapshot commit hash recorded on the DeliveryArtifact.

Rules:
1. head_sha must strictly match delivery_artifact.head_revision.
2. If head_sha differs, the check is marked ``stale_revision``, a drift audit
   event is recorded, and the work item CANNOT transition to ready/done.
3. If head_sha matches and CI succeeded, marked ``verified`` and eligible to
   promote the delivery item status.
"""

from __future__ import annotations

import enum
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.audit_logs.service import AuditService
from app.models.delivery_artifact import DeliveryArtifact
from app.models.user import User
from app.models.work_item import WorkItem, WorkItemStatus
from app.work_items.status import change_work_item_status


class VerificationStatus(str, enum.Enum):
    verified = "verified"
    stale_revision = "stale_revision"
    failed = "failed"
    unverified = "unverified"


@dataclass(frozen=True, slots=True)
class CICheckVerification:
    status: VerificationStatus
    head_sha: str
    expected_sha: str | None
    artifact_id: uuid.UUID | None
    can_promote_delivery: bool
    warning: str | None = None
    details: dict[str, Any] | None = None


async def verify_ci_artifact_binding(
    db: AsyncSession,
    *,
    artifact: DeliveryArtifact | None,
    ci_head_sha: str,
    ci_status: str,
    user_id: uuid.UUID | None = None,
) -> CICheckVerification:
    """Verify that CI ran against the exact commit SHA of the DeliveryArtifact."""
    if artifact is None:
        return CICheckVerification(
            status=VerificationStatus.unverified,
            head_sha=ci_head_sha,
            expected_sha=None,
            artifact_id=None,
            can_promote_delivery=False,
            warning="未关联任何交付代码快照",
        )

    expected_sha = artifact.head_revision
    norm_ci_sha = (ci_head_sha or "").strip().lower()
    norm_expected_sha = (expected_sha or "").strip().lower()

    if not norm_expected_sha or norm_ci_sha != norm_expected_sha:
        warning_msg = (
            f"CI 构建提交 ({ci_head_sha}) 与交付产物审查版本 ({expected_sha}) 不一致，判定为过期检查"
        )
        await AuditService.log_action(
            db,
            user_id=user_id,
            action="delivery.ci_verification_drift",
            entity_type="delivery_artifact",
            entity_id=str(artifact.id),
            changes={
                "expected_sha": expected_sha,
                "ci_head_sha": ci_head_sha,
                "verdict": VerificationStatus.stale_revision.value,
                "warning": warning_msg,
            },
        )
        return CICheckVerification(
            status=VerificationStatus.stale_revision,
            head_sha=ci_head_sha,
            expected_sha=expected_sha,
            artifact_id=artifact.id,
            can_promote_delivery=False,
            warning=warning_msg,
        )

    success_statuses = {"success", "passed", "succeeded", "successful"}
    if ci_status.lower() in success_statuses:
        await AuditService.log_action(
            db,
            user_id=user_id,
            action="delivery.ci_verified",
            entity_type="delivery_artifact",
            entity_id=str(artifact.id),
            changes={
                "head_sha": ci_head_sha,
                "verdict": VerificationStatus.verified.value,
            },
        )
        return CICheckVerification(
            status=VerificationStatus.verified,
            head_sha=ci_head_sha,
            expected_sha=expected_sha,
            artifact_id=artifact.id,
            can_promote_delivery=True,
        )

    await AuditService.log_action(
        db,
        user_id=user_id,
        action="delivery.ci_failed",
        entity_type="delivery_artifact",
        entity_id=str(artifact.id),
        changes={
            "head_sha": ci_head_sha,
            "verdict": VerificationStatus.failed.value,
            "ci_status": ci_status,
        },
    )
    return CICheckVerification(
        status=VerificationStatus.failed,
        head_sha=ci_head_sha,
        expected_sha=expected_sha,
        artifact_id=artifact.id,
        can_promote_delivery=False,
        warning=f"CI 构建状态为失败: {ci_status}",
    )


async def promote_delivery_with_ci_check(
    db: AsyncSession,
    *,
    user: User,
    work_item_id: uuid.UUID,
    artifact: DeliveryArtifact | None,
    ci_head_sha: str,
    ci_status: str,
) -> tuple[bool, CICheckVerification, WorkItem | None]:
    """Promote work item status only when CI verification strictly succeeds."""
    verification = await verify_ci_artifact_binding(
        db,
        artifact=artifact,
        ci_head_sha=ci_head_sha,
        ci_status=ci_status,
        user_id=user.id,
    )

    if not verification.can_promote_delivery:
        return False, verification, None

    item = await db.get(WorkItem, work_item_id)
    if item is None:
        return False, verification, None

    # Only promote if in a progress/validation stage
    promotable_statuses = {
        WorkItemStatus.needs_validation.value,
        WorkItemStatus.in_progress.value,
    }
    target_status = WorkItemStatus.done.value
    if item.status in promotable_statuses:
        updated = await change_work_item_status(
            db,
            user,
            work_item_id,
            next_status=target_status,
            expected_revision=item.revision,
            entrypoint="ci_verification",
            audit=True,
        )
        return True, verification, updated

    return False, verification, item
