"""CI Verification and Delivery Artifact Revision Binding (P13).

Prevents delivery status drift by binding CI build/check results to the exact
code snapshot commit hash recorded on the DeliveryArtifact.

Rules:
1. head_sha must strictly match delivery_artifact.head_revision.
2. If head_sha differs, the check is marked ``stale_revision``, a drift audit
   event is recorded, and the work item CANNOT transition to ready/done.
3. A matching successful CI check is ``check_passed`` only. The required
   check-set aggregator decides whether the publication is verified.
"""

from __future__ import annotations

import enum
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit_logs.service import AuditService
from app.ci_integration.schemas import (
    BuildStatusEvent,
    PublicationCheckState,
    PublicationCheckSummary,
    RequiredCheckResult,
    RequiredCheckState,
)
from app.models.delivery_check import DeliveryCheckAttempt, DeliveryCheckStatus
from app.models.delivery_artifact import DeliveryArtifact
from app.models.delivery_publication import DeliveryPublicationIntent
from app.models.integration import Integration
from app.models.repository import Repository
from app.models.user import User
from app.models.work_item import WorkItem, WorkItemStatus
from app.work_items.commands import assign_backlog_tail_rank
from app.work_items.keys import allocate_work_item_number, record_key_alias
from app.work_items.status import change_work_item_status


class VerificationStatus(str, enum.Enum):
    verified = "verified"
    check_passed = "check_passed"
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
        warning_msg = f"CI 构建提交 ({ci_head_sha}) 与交付产物审查版本 ({expected_sha}) 不一致，判定为过期检查"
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
            action="delivery.ci_check_passed",
            entity_type="delivery_artifact",
            entity_id=str(artifact.id),
            changes={
                "head_sha": ci_head_sha,
                "verdict": VerificationStatus.check_passed.value,
            },
        )
        return CICheckVerification(
            status=VerificationStatus.check_passed,
            head_sha=ci_head_sha,
            expected_sha=expected_sha,
            artifact_id=artifact.id,
            can_promote_delivery=False,
            warning="单个 CI 检查通过不能代替必需检查全集验证",
            details={"required_check_aggregation": "not_evaluated"},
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


def _normalised_repository(value: str) -> str:
    candidate = value.strip()
    if candidate.startswith("git@") and ":" in candidate:
        candidate = candidate.split(":", 1)[1]
    elif "://" in candidate:
        candidate = urlsplit(candidate).path
    candidate = candidate.split("?", 1)[0].split("#", 1)[0].strip("/").lower()
    return candidate[:-4] if candidate.endswith(".git") else candidate


def required_check_names(integration: Integration) -> list[str]:
    """Read a strict, stable required-check policy from integration config."""
    try:
        config = json.loads(integration.config or "{}")
    except json.JSONDecodeError, TypeError:
        raise ValueError("ci_integration_config_invalid") from None
    if not isinstance(config, dict):
        raise ValueError("ci_integration_config_invalid")
    if "required_checks" not in config:
        return []
    raw_names = config["required_checks"]
    if not isinstance(raw_names, list) or not 1 <= len(raw_names) <= 100:
        raise ValueError("required_checks_invalid")
    names = [name.strip() for name in raw_names if isinstance(name, str)]
    if (
        len(names) != len(raw_names)
        or any(not name or len(name) > 255 for name in names)
        or len(set(names)) != len(names)
    ):
        raise ValueError("required_checks_invalid")
    return names


def _provider_time(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(UTC).replace(tzinfo=None)
    return value


def _publication_pr_number(intent: DeliveryPublicationIntent) -> int | None:
    if intent.provider_pr_url:
        segments = [part for part in urlsplit(intent.provider_pr_url).path.split("/") if part]
        if segments and segments[-1].isdigit():
            return int(segments[-1])
    if intent.provider_pr_id and intent.provider_pr_id.isdigit():
        return int(intent.provider_pr_id)
    return None


def _latest_attempt_key(
    attempt: DeliveryCheckAttempt,
) -> tuple[datetime, int, datetime, datetime, str]:
    earliest = datetime.min
    return (
        attempt.provider_created_at or earliest,
        attempt.attempt_number,
        attempt.provider_updated_at or earliest,
        attempt.created_at or earliest,
        attempt.provider_run_id,
    )


async def _repository_for_check_event(
    db: AsyncSession,
    integration: Integration,
    event: BuildStatusEvent,
) -> Repository:
    repository_key = _normalised_repository(event.repo)
    if not repository_key:
        raise ValueError("ci_repository_missing")
    try:
        config = json.loads(integration.config or "{}")
    except json.JSONDecodeError, TypeError:
        raise ValueError("ci_integration_config_invalid") from None
    configured_url = (
        config.get("repo_url") or config.get("repository") if isinstance(config, dict) else None
    )
    if isinstance(configured_url, dict):
        configured_url = configured_url.get("full_name") or configured_url.get("url")
    if isinstance(configured_url, str) and _normalised_repository(configured_url) != repository_key:
        raise ValueError("ci_repository_mismatch")

    repositories = await db.scalars(
        select(Repository).where(Repository.project_id == integration.project_id)
    )
    for repository in repositories:
        if _normalised_repository(repository.url) == repository_key:
            return repository
    raise ValueError("ci_repository_not_registered")


async def _publication_for_check(
    db: AsyncSession,
    repository_id: uuid.UUID,
    pull_request_number: int,
    head_sha: str | None = None,
) -> DeliveryPublicationIntent | None:
    publications = list(
        await db.scalars(
            select(DeliveryPublicationIntent)
            .where(DeliveryPublicationIntent.repository_id == repository_id)
            .order_by(DeliveryPublicationIntent.created_at.desc())
        )
    )
    matching = [
        intent for intent in publications if _publication_pr_number(intent) == pull_request_number
    ]
    if head_sha is not None:
        exact = [
            intent
            for intent in matching
            if (intent.head_revision or "").lower() == head_sha.lower()
        ]
        if exact:
            return exact[0]
    return matching[0] if matching else None


async def _upsert_check_attempt(
    db: AsyncSession,
    *,
    integration: Integration,
    repository: Repository,
    publication: DeliveryPublicationIntent | None,
    pull_request_number: int,
    event: BuildStatusEvent,
    delivery_id: str,
) -> DeliveryCheckAttempt:
    if (
        not event.check_name
        or not event.provider_run_id
        or not event.commit
        or len(event.commit) > 64
        or event.attempt_number < 1
        or not delivery_id
        or len(delivery_id) > 255
    ):
        raise ValueError("ci_check_identity_invalid")
    state = (event.check_status or "completed").lower()
    if state in {"requested", "queued", "waiting", "pending"}:
        state = DeliveryCheckStatus.queued.value
    elif state in {"in_progress", "in-progress"}:
        state = DeliveryCheckStatus.in_progress.value
    elif state in {"completed", "success", "failure", "failed"}:
        state = DeliveryCheckStatus.completed.value
    else:
        raise ValueError("ci_check_status_invalid")

    where = (
        DeliveryCheckAttempt.integration_id == integration.id,
        DeliveryCheckAttempt.repository_id == repository.id,
        DeliveryCheckAttempt.pull_request_number == pull_request_number,
        DeliveryCheckAttempt.head_sha == event.commit.lower(),
        DeliveryCheckAttempt.check_name == event.check_name,
        DeliveryCheckAttempt.provider_run_id == event.provider_run_id,
        DeliveryCheckAttempt.attempt_number == event.attempt_number,
    )
    row = await db.scalar(select(DeliveryCheckAttempt).where(*where))
    if row is None:
        row = DeliveryCheckAttempt(
            integration_id=integration.id,
            repository_id=repository.id,
            publication_intent_id=publication.id if publication else None,
            pull_request_number=pull_request_number,
            head_sha=event.commit.lower(),
            check_name=event.check_name,
            provider_run_id=event.provider_run_id,
            attempt_number=event.attempt_number,
            delivery_id=delivery_id,
            check_status=state,
            conclusion=event.conclusion.lower() if event.conclusion else None,
            details_url=event.build_url[:1000] if event.build_url else None,
            provider_created_at=_provider_time(event.provider_created_at),
            provider_updated_at=_provider_time(event.provider_updated_at),
            completed_at=_provider_time(event.completed_at),
        )
        try:
            async with db.begin_nested():
                db.add(row)
                await db.flush()
        except IntegrityError:
            row = await db.scalar(select(DeliveryCheckAttempt).where(*where))
            if row is None:
                raise
            _apply_check_update(row, event, delivery_id, state)
    else:
        _apply_check_update(row, event, delivery_id, state)
    if publication is not None:
        row.publication_intent_id = publication.id
    return row


def _apply_check_update(
    row: DeliveryCheckAttempt,
    event: BuildStatusEvent,
    delivery_id: str,
    state: str,
) -> None:
    incoming_update = _provider_time(event.provider_updated_at)
    if incoming_update is None and row.provider_updated_at is not None:
        return
    if (
        incoming_update is not None
        and row.provider_updated_at is not None
        and incoming_update < row.provider_updated_at
    ):
        return
    if (
        row.check_status == DeliveryCheckStatus.completed.value
        and state != DeliveryCheckStatus.completed.value
    ):
        return
    row.delivery_id = delivery_id
    row.check_status = state
    row.conclusion = event.conclusion.lower() if event.conclusion else None
    row.details_url = event.build_url[:1000] if event.build_url else None
    row.provider_created_at = _provider_time(event.provider_created_at) or row.provider_created_at
    row.provider_updated_at = incoming_update or row.provider_updated_at
    row.completed_at = _provider_time(event.completed_at) or row.completed_at


async def _latest_check_for_identity(
    db: AsyncSession,
    *,
    integration_id: uuid.UUID,
    repository_id: uuid.UUID,
    pull_request_number: int,
    head_sha: str,
    check_name: str,
) -> DeliveryCheckAttempt | None:
    rows = await db.scalars(
        select(DeliveryCheckAttempt).where(
            DeliveryCheckAttempt.integration_id == integration_id,
            DeliveryCheckAttempt.repository_id == repository_id,
            DeliveryCheckAttempt.pull_request_number == pull_request_number,
            DeliveryCheckAttempt.head_sha == head_sha,
            DeliveryCheckAttempt.check_name == check_name,
        )
    )
    return max(rows, key=_latest_attempt_key, default=None)


async def _upsert_ci_failure_issue(
    db: AsyncSession,
    *,
    publication: DeliveryPublicationIntent,
    check: DeliveryCheckAttempt,
) -> uuid.UUID | None:
    artifact = await db.get(DeliveryArtifact, publication.artifact_id)
    if (
        artifact is None
        or not artifact.work_item_id
        or check.head_sha != (publication.head_revision or "").lower()
    ):
        return None
    item = await db.get(WorkItem, artifact.work_item_id)
    if item is None or item.project_id != publication.project_id:
        return None
    source_key = f"ci:{publication.id}:{uuid.uuid5(publication.id, check.check_name).hex}"
    # JR-M06: CI 失败单是 type=bug 的工作事项，按 source_key 在
    # work_items 上查重。
    issue = await db.scalar(select(WorkItem).where(WorkItem.source_key == source_key))
    failed = check.check_status == DeliveryCheckStatus.completed.value and check.conclusion in {
        "failure",
        "failed",
        "timed_out",
        "action_required",
    }
    if not failed:
        passed = (
            check.check_status == DeliveryCheckStatus.completed.value
            and check.conclusion == "success"
        )
        if (
            passed
            and issue is not None
            and issue.status
            not in {
                WorkItemStatus.closed.value,
                WorkItemStatus.done.value,
            }
        ):
            issue.status = WorkItemStatus.done.value  # 原 resolved（M05 映射）
        return issue.id if issue else None

    latest = await _latest_check_for_identity(
        db,
        integration_id=check.integration_id,
        repository_id=check.repository_id,
        pull_request_number=check.pull_request_number,
        head_sha=check.head_sha,
        check_name=check.check_name,
    )
    if latest is not None and latest.id != check.id:
        return issue.id if issue else None
    description = (
        f"必需 CI 检查失败。\n"
        f"Work Item: {item.id}\n"
        f"PR: {check.pull_request_number}\n"
        f"Head SHA: {check.head_sha}\n"
        f"检查: {check.check_name}\n"
        f"Attempt: {check.attempt_number}\n"
        f"详情: {check.details_url or 'provider 未提供链接'}"
    )
    if issue is not None:
        issue.title = f"CI 检查失败: {check.check_name}"[:500]
        issue.description = description
        if issue.status in {WorkItemStatus.closed.value, WorkItemStatus.done.value}:
            issue.status = WorkItemStatus.needs_triage.value  # 原 reopened（M05 映射）
        return issue.id

    issue = WorkItem(
        project_id=publication.project_id,
        number=await allocate_work_item_number(db, publication.project_id),
        type="bug",
        title=f"CI 检查失败: {check.check_name}"[:500],
        description=description,
        status=WorkItemStatus.needs_triage.value,
        priority="high",
        severity="major",
        reporter_id=item.reporter_id,
        source_key=source_key,
    )
    ci_key = f"CI-{uuid.uuid4().hex[:12].upper()}"
    try:
        async with db.begin_nested():
            db.add(issue)
            await db.flush()
            await assign_backlog_tail_rank(db, issue, publication.project_id)
            await record_key_alias(db, issue.id, ci_key)
    except IntegrityError:
        existing = await db.scalar(select(WorkItem).where(WorkItem.source_key == source_key))
        if existing is None:
            raise
        existing.description = description
        issue = existing
    return issue.id


async def record_provider_check_event(
    db: AsyncSession,
    *,
    integration: Integration,
    event: BuildStatusEvent,
    delivery_id: str,
) -> list[DeliveryCheckAttempt]:
    """Persist provider attempts by repo/PR/head/check and update linked issue."""
    repository = await _repository_for_check_event(db, integration, event)
    names = required_check_names(integration)
    attempts: list[DeliveryCheckAttempt] = []
    for pull_request_number in event.pull_request_numbers:
        publication = await _publication_for_check(
            db,
            repository.id,
            pull_request_number,
            head_sha=event.commit,
        )
        attempt = await _upsert_check_attempt(
            db,
            integration=integration,
            repository=repository,
            publication=publication,
            pull_request_number=pull_request_number,
            event=event,
            delivery_id=delivery_id,
        )
        attempts.append(attempt)
        if (
            publication is not None
            and event.check_name in names
            and attempt.head_sha == (publication.head_revision or "").lower()
        ):
            await _upsert_ci_failure_issue(db, publication=publication, check=attempt)
    return attempts


async def record_provider_pull_request_head(
    db: AsyncSession,
    *,
    integration: Integration,
    payload: dict[str, Any],
) -> bool:
    """Save authoritative GitHub PR head changes without letting old hooks rewind."""
    action = payload.get("action")
    pull_request = payload.get("pull_request")
    if action not in {"opened", "reopened", "synchronize"} or not isinstance(pull_request, dict):
        return False
    sha = _pull_request_head_sha(pull_request)
    pull_request_number = _pull_request_number(pull_request)
    if sha is None or pull_request_number is None:
        return False
    repository_data = payload.get("repository")
    if not isinstance(repository_data, dict):
        return False
    event = BuildStatusEvent(
        repo=str(repository_data.get("full_name") or ""),
        commit=sha,
        check_name="pull_request_head",
        provider_run_id=f"pull-request-{pull_request_number}",
        pull_request_numbers=[pull_request_number],
        provider_updated_at=pull_request.get("updated_at"),
    )
    repository = await _repository_for_check_event(db, integration, event)
    publication = await _publication_for_check(
        db,
        repository.id,
        pull_request_number,
        head_sha=sha,
    )
    if publication is None:
        return False
    return _record_observed_head(publication, event.provider_updated_at, sha)


def _pull_request_head_sha(pull_request: dict[str, Any]) -> str | None:
    """Return a plausible head commit SHA from a pull request payload."""
    head = pull_request.get("head")
    if not isinstance(head, dict):
        return None
    sha = head.get("sha")
    if not isinstance(sha, str) or not sha.strip() or len(sha) > 64:
        return None
    return sha


def _pull_request_number(pull_request: dict[str, Any]) -> int | None:
    """Return a valid pull request number from a payload."""
    number = pull_request.get("number")
    if isinstance(number, bool) or not isinstance(number, (str, int)):
        return None
    try:
        pull_request_number = int(number)
    except TypeError, ValueError:
        return None
    return pull_request_number if pull_request_number >= 1 else None


def _record_observed_head(
    publication: DeliveryPublicationIntent,
    provider_updated_at: datetime | None,
    sha: str,
) -> bool:
    """Store a newer observed head and refuse to rewind an existing one."""
    observed_at = _provider_time(provider_updated_at)
    if observed_at is None:
        observed_at = datetime.now(UTC).replace(tzinfo=None)
    if (
        publication.provider_head_observed_at is not None
        and observed_at < publication.provider_head_observed_at
    ):
        return False
    publication.provider_head_sha = sha.lower()
    publication.provider_head_observed_at = observed_at
    return True


async def _find_ci_integration(
    db: AsyncSession,
    publication: DeliveryPublicationIntent,
    repository: Repository,
) -> Integration | None:
    integrations = await db.scalars(
        select(Integration).where(
            Integration.project_id == publication.project_id,
            Integration.enabled.is_(True),
            Integration.integration_type.in_(["github", "github_actions"]),
        )
    )
    for integration in integrations:
        try:
            config = json.loads(integration.config or "{}")
        except json.JSONDecodeError, TypeError:
            continue
        if not isinstance(config, dict):
            continue
        configured = config.get("repo_url") or config.get("repository")
        if isinstance(configured, dict):
            configured = configured.get("full_name") or configured.get("url")
        if isinstance(configured, str) and (
            _normalised_repository(configured) == _normalised_repository(repository.url)
        ):
            return integration
    return None


async def summarize_publication_checks(
    db: AsyncSession,
    publication_id: uuid.UUID,
    *,
    now: datetime | None = None,
    missing_after: timedelta = timedelta(minutes=30),
) -> PublicationCheckSummary:
    """Aggregate only the required checks for the publication's exact PR head."""
    publication = await db.get(DeliveryPublicationIntent, publication_id)
    if publication is None:
        raise HTTPException(status_code=404, detail="发布意图不存在")
    repository = await db.get(Repository, publication.repository_id)
    if repository is None:
        raise HTTPException(status_code=409, detail="发布意图仓库不存在")
    integration = await _find_ci_integration(db, publication, repository)
    required = _required_checks(integration)
    pull_request_number = _publication_pr_number(publication)
    expected_sha = (publication.head_revision or "").lower() or None
    current_time = _provider_time(now or datetime.now(UTC)) or datetime.now(UTC).replace(
        tzinfo=None
    )
    attempts = await _publication_attempts(db, repository, integration, pull_request_number)
    observed_head_sha = _observed_head_sha(attempts, publication)
    buckets = _classify_required_checks(attempts, required, expected_sha)
    result_state = _publication_check_state(
        publication=publication,
        buckets=buckets,
        required=required,
        expected_sha=expected_sha,
        pull_request_number=pull_request_number,
        observed_head_sha=observed_head_sha,
        current_time=current_time,
        missing_after=missing_after,
    )
    return PublicationCheckSummary(
        publication_id=publication.id,
        repository_id=publication.repository_id,
        pull_request_number=pull_request_number,
        expected_head_sha=expected_sha,
        observed_head_sha=observed_head_sha,
        state=result_state,
        required_checks=required,
        checks=buckets.summaries,
        missing_checks=buckets.missing,
        pending_checks=buckets.pending,
        failed_checks=buckets.failed,
        unknown_checks=buckets.unknown,
        updated_at=_summary_updated_at(buckets.latest_updates, publication),
    )


@dataclass
class _CheckBuckets:
    """Per-state names of the required checks plus their per-check summaries."""

    summaries: list[RequiredCheckResult]
    missing: list[str]
    pending: list[str]
    failed: list[str]
    unknown: list[str]
    latest_updates: list[datetime]


def _required_checks(integration: Integration | None) -> list[str]:
    """Read the integration's required check names, mapping bad config to 409."""
    try:
        return required_check_names(integration) if integration else []
    except ValueError as exc:
        raise HTTPException(status_code=409, detail="CI required_checks 配置无效") from exc


async def _publication_attempts(
    db: AsyncSession,
    repository: Repository,
    integration: Integration | None,
    pull_request_number: int | None,
) -> list[DeliveryCheckAttempt]:
    """Load the stored check attempts for the publication's pull request."""
    if pull_request_number is None or integration is None:
        return []
    return list(
        await db.scalars(
            select(DeliveryCheckAttempt).where(
                DeliveryCheckAttempt.integration_id == integration.id,
                DeliveryCheckAttempt.repository_id == repository.id,
                DeliveryCheckAttempt.pull_request_number == pull_request_number,
            )
        )
    )


def _latest_observation_key(attempt: DeliveryCheckAttempt) -> tuple[datetime, datetime]:
    """Order attempts by provider time, then by creation time."""
    return (
        attempt.provider_updated_at
        or attempt.provider_created_at
        or attempt.created_at
        or datetime.min,
        attempt.created_at or datetime.min,
    )


def _observed_head_sha(
    attempts: list[DeliveryCheckAttempt], publication: DeliveryPublicationIntent,
) -> str | None:
    """Return the recorded provider head, else the newest attempt head."""
    latest_observation = max(attempts, key=_latest_observation_key, default=None)
    if publication.provider_head_sha is not None:
        return publication.provider_head_sha
    return latest_observation.head_sha if latest_observation is not None else None


def _latest_attempt(
    attempts: list[DeliveryCheckAttempt], name: str, expected_sha: str | None,
) -> DeliveryCheckAttempt | None:
    """Return the newest attempt for one required check at the expected head."""
    candidates = [
        row for row in attempts if row.check_name == name and row.head_sha == expected_sha
    ]
    return max(candidates, key=_latest_attempt_key, default=None)


def _classify_required_check(
    latest: DeliveryCheckAttempt | None,
) -> tuple[RequiredCheckState, str | None]:
    """Return the required-check state and the bucket name that collects it."""
    if latest is None:
        return RequiredCheckState.missing, "missing"
    if latest.check_status != DeliveryCheckStatus.completed.value:
        return RequiredCheckState.pending, "pending"
    if latest.conclusion == "success":
        return RequiredCheckState.passed, None
    if latest.conclusion in {"failure", "failed", "timed_out", "action_required"}:
        return RequiredCheckState.failed, "failed"
    return RequiredCheckState.unknown, "unknown"


def _required_check_result(
    name: str, latest: DeliveryCheckAttempt | None, state: RequiredCheckState,
) -> RequiredCheckResult:
    """Build one required-check summary, or a placeholder when no attempt exists."""
    if latest is None:
        return RequiredCheckResult(name=name, state=state)
    return RequiredCheckResult(
        name=name,
        state=state,
        attempt_number=latest.attempt_number,
        head_sha=latest.head_sha,
        conclusion=latest.conclusion,
        details_url=latest.details_url,
        completed_at=latest.completed_at,
    )


def _classify_required_checks(
    attempts: list[DeliveryCheckAttempt], required: list[str], expected_sha: str | None,
) -> _CheckBuckets:
    """Classify every required check and collect its state bucket and summary."""
    buckets = _CheckBuckets(
        summaries=[], missing=[], pending=[], failed=[], unknown=[], latest_updates=[],
    )
    names = {
        "missing": buckets.missing,
        "pending": buckets.pending,
        "failed": buckets.failed,
        "unknown": buckets.unknown,
    }
    for name in required:
        latest = _latest_attempt(attempts, name, expected_sha)
        state, bucket_name = _classify_required_check(latest)
        if bucket_name is not None:
            names[bucket_name].append(name)
        if latest is not None and latest.provider_updated_at is not None:
            buckets.latest_updates.append(latest.provider_updated_at)
        buckets.summaries.append(_required_check_result(name, latest, state))
    return buckets


def _checks_are_aggregatable(
    required: list[str], expected_sha: str | None, pull_request_number: int | None,
) -> bool:
    """Return True when the required checks can decide the aggregate state."""
    return bool(required) and expected_sha is not None and pull_request_number is not None


def _publication_check_state(
    *,
    publication: DeliveryPublicationIntent,
    buckets: _CheckBuckets,
    required: list[str],
    expected_sha: str | None,
    pull_request_number: int | None,
    observed_head_sha: str | None,
    current_time: datetime,
    missing_after: timedelta,
) -> PublicationCheckState:
    """Derive the aggregate state from the exact-head required check results."""
    if not _checks_are_aggregatable(required, expected_sha, pull_request_number):
        return PublicationCheckState.unknown
    if observed_head_sha is not None and observed_head_sha != expected_sha:
        return PublicationCheckState.stale
    if buckets.failed:
        return PublicationCheckState.failed
    if buckets.unknown:
        return PublicationCheckState.unknown
    if buckets.pending:
        return PublicationCheckState.pending
    if not buckets.missing:
        return PublicationCheckState.verified
    last_activity = max(buckets.latest_updates, default=publication.created_at)
    if last_activity is not None and current_time - last_activity > missing_after:
        return PublicationCheckState.unknown
    return PublicationCheckState.pending


def _summary_updated_at(
    latest_updates: list[datetime], publication: DeliveryPublicationIntent,
) -> datetime | None:
    """Return the newest check observation or provider-head observation time."""
    if publication.provider_head_observed_at is None:
        return max(latest_updates, default=None)
    return max([*latest_updates, publication.provider_head_observed_at], default=None)
