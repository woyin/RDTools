"""Authorized creation, claiming, and receipt recording for publication intents.

This module persists external-write intent and provider receipts. It does not
perform Git pushes or provider API calls; those belong to the later publisher.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import SplitResult, urlsplit

from fastapi import HTTPException, status
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.approvals.manifest import POLICY_VERSION, manifest_hash_matches
from app.core.permissions import ensure_project_permission, invalidate_permission_cache
from app.delivery.publication_schemas import PublicationIntentCreate
from app.models.agent_run import AgentRun, AgentRunStatus
from app.models.approval import ApprovalEntityType, ApprovalRequest, ApprovalStatus
from app.models.coding_agent_run import CodingAgentRun
from app.models.delivery_artifact import DeliveryArtifact
from app.models.delivery_publication import (
    DeliveryPublicationIntent,
    DeliveryPublicationStatus,
)
from app.models.permission import PermissionAction, PermissionResource
from app.models.repository import Repository
from app.models.user import User
from app.work_items.access import WorkItemPrincipal


def _request_hash(request: PublicationIntentCreate) -> str:
    material = {
        "project_id": str(request.project_id),
        "repository_id": str(request.repository_id),
        "artifact_id": str(request.artifact_id),
        "approval_id": str(request.approval_id),
        "target_branch": request.target_branch,
    }
    encoded = json.dumps(
        material,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _provider_host(repository_url: str) -> str:
    if repository_url.startswith("git@") and ":" in repository_url:
        host = repository_url.split("@", 1)[1].split(":", 1)[0]
    else:
        host = urlsplit(repository_url).hostname or ""
    if not host:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="仓库地址无法确定发布目标 provider",
        )
    return host.lower()


def _require_project_scope(principal: WorkItemPrincipal, project_id: uuid.UUID) -> None:
    if principal.scopes.restricts_projects() and str(project_id) not in principal.scopes.projects:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="发布意图不存在",
        )


async def _validate_publication_source(
    db: AsyncSession,
    request: PublicationIntentCreate,
) -> tuple[Repository, DeliveryArtifact, ApprovalRequest, AgentRun]:
    repository = await db.scalar(
        select(Repository).where(
            Repository.id == request.repository_id,
            Repository.project_id == request.project_id,
        )
    )
    artifact = await db.scalar(
        select(DeliveryArtifact).where(
            DeliveryArtifact.id == request.artifact_id,
            DeliveryArtifact.project_id == request.project_id,
        )
    )
    approval = await db.scalar(
        select(ApprovalRequest).where(
            ApprovalRequest.id == request.approval_id,
            ApprovalRequest.project_id == request.project_id,
        )
    )
    if repository is None or artifact is None or approval is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="发布意图引用的项目、仓库、产物或审批不匹配",
        )

    manifest = approval.approval_manifest
    payload = approval.payload
    manifest_action = manifest.get("action") if isinstance(manifest, dict) else None
    action_arguments = (
        manifest_action.get("arguments") if isinstance(manifest_action, dict) else None
    )
    action_is_authorized_open_pr = (
        isinstance(manifest_action, dict)
        and manifest_action.get("tool") == "open_pr"
        and isinstance(action_arguments, dict)
        and action_arguments.get("project_id") == str(request.project_id)
    )
    if (
        approval.status != ApprovalStatus.approved.value
        or approval.entity_type != ApprovalEntityType.custom.value
        or approval.entity_id is None
        or approval.requester_id != artifact.created_by
        or approval.approver_id is None
        or approval.decided_at is None
        or manifest is None
        or not manifest_hash_matches(manifest, approval.approval_manifest_hash)
        or manifest.get("policy_version") != POLICY_VERSION
        or manifest.get("approved_by") != str(approval.approver_id)
        or manifest.get("approved_at") != approval.decided_at.isoformat()
        or not isinstance(payload, dict)
        or not action_is_authorized_open_pr
        or manifest_action
        != {
            "tool": payload.get("tool"),
            "arguments": payload.get("arguments"),
        }
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="审批未批准或其精确动作清单无效",
        )
    assert isinstance(manifest_action, dict)
    assert isinstance(action_arguments, dict)

    target = manifest.get("target")
    artifact_binding = manifest.get("artifact")
    if (
        not isinstance(target, dict)
        or target.get("remote_publish") is not True
        or target.get("project_id") != str(request.project_id)
        or target.get("repository_id") != str(repository.id)
        or target.get("branch") != request.target_branch
        or not isinstance(artifact_binding, dict)
        or artifact_binding.get("id") != str(artifact.id)
        or artifact_binding.get("kind") != artifact.kind
        or artifact_binding.get("attempt") != artifact.attempt
        or artifact_binding.get("sha256") != artifact.sha256
        or artifact_binding.get("trust_source") != "trusted_runner"
        or artifact_binding.get("repository_id") != str(repository.id)
        or artifact_binding.get("input_version") != artifact.input_version
        or artifact_binding.get("target_tree") != artifact.target_tree
        or artifact_binding.get("run_id") != str(artifact.run_id)
        or manifest.get("tree_digest") is None
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="批准动作未授权此仓库、目标分支或精确交付产物",
        )

    run = await db.get(AgentRun, approval.entity_id)
    coding_run = await db.get(CodingAgentRun, artifact.run_id)
    approver = await db.get(User, approval.approver_id, populate_existing=True)
    if (
        run is None
        or run.approval_request_id != approval.id
        or run.project_id != request.project_id
        or run.user_id != approval.requester_id
        or run.status != AgentRunStatus.completed.value
        or manifest.get("run_id") != str(run.id)
        or manifest.get("project_id") != str(run.project_id)
        or manifest.get("input_version") != run.input_version
        or artifact.input_version != run.input_version
        or artifact.trust_source != "trusted_runner"
        or artifact.repository_id != repository.id
        or artifact.created_by != run.user_id
        or artifact.run_id is None
        or coding_run is None
        or coding_run.parent_run_id != run.id
        or coding_run.project_id != run.project_id
        or coding_run.user_id != run.user_id
        or coding_run.repository_id != repository.id
        or coding_run.input_version != run.input_version
        or coding_run.status != "completed"
        or action_arguments.get("coding_agent_run_id") != str(coding_run.id)
        or (
            action_arguments.get("repository_id") is not None
            and action_arguments.get("repository_id") != str(repository.id)
        )
        or artifact.target_tree is None
        or not artifact.head_revision
        or target.get("default_branch") != repository.default_branch
        or approver is None
        or not approver.is_active
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="交付产物来源、审批运行或仓库版本不匹配",
        )
    invalidate_permission_cache(db)
    await ensure_project_permission(
        db,
        approver,
        request.project_id,
        PermissionResource.approvals,
        PermissionAction.approve,
    )
    return repository, artifact, approval, run


async def create_publication_intent(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    request: PublicationIntentCreate,
) -> DeliveryPublicationIntent:
    """Create one immutable intent or replay its prior receipt by operation id."""
    await ensure_project_permission(
        db,
        principal.user,
        request.project_id,
        PermissionResource.approvals,
        PermissionAction.approve,
    )
    _require_project_scope(principal, request.project_id)
    fingerprint = _request_hash(request)
    existing = await db.scalar(
        select(DeliveryPublicationIntent).where(
            DeliveryPublicationIntent.created_by == principal.user.id,
            DeliveryPublicationIntent.operation_id == request.operation_id,
        )
    )
    if existing is not None:
        if existing.request_hash != fingerprint:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="operation_id 已用于不同的发布意图",
            )
        return existing

    repository, artifact, approval, _run = await _validate_publication_source(db, request)
    manifest = approval.approval_manifest
    assert manifest is not None  # Guaranteed by _validate_publication_source.
    intent_id = uuid.uuid4()
    intent = DeliveryPublicationIntent(
        id=intent_id,
        project_id=request.project_id,
        repository_id=repository.id,
        artifact_id=artifact.id,
        approval_id=approval.id,
        created_by=principal.user.id,
        operation_id=request.operation_id,
        request_hash=fingerprint,
        external_marker=f"rdtools-publication:{intent_id}",
        provider=_provider_host(repository.url),
        target_branch=request.target_branch,
        publication_branch=f"rdtools/publish/{intent_id.hex}",
        head_revision=artifact.head_revision,
        target_tree=artifact.target_tree,
        artifact_sha256=artifact.sha256,
        workspace_tree_digest=str(manifest["tree_digest"]),
    )
    try:
        async with db.begin_nested():
            db.add(intent)
            await db.flush()
    except IntegrityError:
        existing = await db.scalar(
            select(DeliveryPublicationIntent).where(
                DeliveryPublicationIntent.created_by == principal.user.id,
                DeliveryPublicationIntent.operation_id == request.operation_id,
            )
        )
        if existing is None or existing.request_hash != fingerprint:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="operation_id 已用于不同的发布意图",
            ) from None
        return existing
    return intent


async def list_publication_intents(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    *,
    project_id: uuid.UUID,
    status_filter: DeliveryPublicationStatus | None = None,
    limit: int = 100,
) -> list[DeliveryPublicationIntent]:
    _require_project_scope(principal, project_id)
    await ensure_project_permission(
        db,
        principal.user,
        project_id,
        PermissionResource.approvals,
        PermissionAction.view,
    )
    statement = select(DeliveryPublicationIntent).where(
        DeliveryPublicationIntent.project_id == project_id,
    )
    if status_filter is not None:
        statement = statement.where(
            DeliveryPublicationIntent.status == status_filter.value,
        )
    return list(
        await db.scalars(
            statement.order_by(DeliveryPublicationIntent.created_at.desc()).limit(
                max(1, min(limit, 200))
            )
        )
    )


async def get_publication_intent(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    intent_id: uuid.UUID,
) -> DeliveryPublicationIntent:
    intent = await db.get(DeliveryPublicationIntent, intent_id)
    if intent is None:
        raise HTTPException(status_code=404, detail="发布意图不存在")
    _require_project_scope(principal, intent.project_id)
    await ensure_project_permission(
        db,
        principal.user,
        intent.project_id,
        PermissionResource.approvals,
        PermissionAction.view,
    )
    return intent


async def claim_publication_intent(
    db: AsyncSession,
    *,
    intent_id: uuid.UUID,
    worker_id: str,
    lease_seconds: int = 300,
) -> DeliveryPublicationIntent | None:
    """Atomically claim a pending or unknown intent for publish/reconciliation."""
    worker_id = worker_id.strip()
    if not worker_id or len(worker_id) > 100 or lease_seconds < 1 or lease_seconds > 3600:
        raise HTTPException(status_code=422, detail="发布 worker 租约参数无效")
    now = datetime.now(UTC).replace(tzinfo=None)
    token = uuid.uuid4()
    claimed = await db.scalar(
        update(DeliveryPublicationIntent)
        .where(
            DeliveryPublicationIntent.id == intent_id,
            DeliveryPublicationIntent.status.in_(
                [
                    DeliveryPublicationStatus.pending.value,
                    DeliveryPublicationStatus.unknown.value,
                ]
            ),
            or_(
                DeliveryPublicationIntent.lease_expires_at.is_(None),
                DeliveryPublicationIntent.lease_expires_at <= now,
            ),
        )
        .values(
            lease_token=token,
            claimed_by=worker_id,
            lease_expires_at=now + timedelta(seconds=lease_seconds),
            last_attempt_at=now,
            attempt_count=DeliveryPublicationIntent.attempt_count + 1,
        )
        .returning(DeliveryPublicationIntent.id)
    )
    if claimed is None:
        return None
    return await db.get(DeliveryPublicationIntent, claimed, populate_existing=True)


async def record_publication_outcome(
    db: AsyncSession,
    *,
    intent_id: uuid.UUID,
    lease_token: uuid.UUID,
    outcome: DeliveryPublicationStatus,
    provider_pr_id: str | None = None,
    provider_pr_url: str | None = None,
    error_code: str | None = None,
) -> DeliveryPublicationIntent:
    """Record a provider result only for the active claim that performed it."""
    _require_recordable_outcome(outcome)
    intent = await db.get(DeliveryPublicationIntent, intent_id, populate_existing=True)
    now = datetime.now(UTC).replace(tzinfo=None)
    intent = _require_active_claim(intent, lease_token, now)
    _validate_provider_pr_url(provider_pr_url, intent.provider)
    _validate_provider_pr_id(provider_pr_id)
    _validate_outcome_fields(
        outcome, provider_pr_id=provider_pr_id,
        provider_pr_url=provider_pr_url, error_code=error_code,
    )
    return await _apply_publication_outcome(
        db,
        intent_id=intent_id,
        lease_token=lease_token,
        outcome=outcome,
        provider_pr_id=provider_pr_id,
        provider_pr_url=provider_pr_url,
        error_code=error_code,
        now=now,
    )


def _require_recordable_outcome(outcome: DeliveryPublicationStatus) -> None:
    """Reject outcomes that no provider result may set."""
    if outcome not in {
        DeliveryPublicationStatus.succeeded,
        DeliveryPublicationStatus.unknown,
        DeliveryPublicationStatus.failed,
    }:
        raise HTTPException(status_code=422, detail="发布结果状态无效")


def _require_active_claim(
    intent: DeliveryPublicationIntent | None,
    lease_token: uuid.UUID,
    now: datetime,
) -> DeliveryPublicationIntent:
    """Return the intent only while this caller still holds a valid claim."""
    if (
        intent is None
        or intent.lease_token != lease_token
        or intent.status
        not in {
            DeliveryPublicationStatus.pending.value,
            DeliveryPublicationStatus.unknown.value,
        }
        or intent.lease_expires_at is None
        or intent.lease_expires_at <= now
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="发布领取已失效或结果已记录",
        )
    return intent


def _validate_provider_pr_url(provider_pr_url: str | None, provider: str) -> None:
    """Reject a provider PR URL that does not target the repository provider."""
    if not provider_pr_url:
        return
    parsed_url = urlsplit(provider_pr_url)
    try:
        port = parsed_url.port
    except ValueError:
        port = -1
    if not _provider_url_matches(parsed_url, provider, port):
        raise HTTPException(
            status_code=422,
            detail="provider PR URL 必须使用仓库对应的 HTTPS host",
        )
    if not _provider_url_text_is_clean(provider_pr_url):
        raise HTTPException(
            status_code=422,
            detail="provider PR URL 必须使用仓库对应的 HTTPS host",
        )


def _provider_url_matches(parsed_url: SplitResult, provider: str, port: int | None) -> bool:
    """Check the parsed PR URL scheme, host, credentials, port and path parts."""
    hostname = parsed_url.hostname
    return (
        parsed_url.scheme == "https"
        and bool(hostname)
        and (hostname or "").lower() == provider
        and parsed_url.username is None
        and parsed_url.password is None
        and port in (None, 443)
        and bool(parsed_url.path)
        and parsed_url.path != "/"
        and not parsed_url.fragment
    )


def _provider_url_text_is_clean(provider_pr_url: str) -> bool:
    """Check the raw PR URL length, surrounding whitespace and control characters."""
    if len(provider_pr_url) > 1000 or provider_pr_url != provider_pr_url.strip():
        return False
    return not any(ord(char) < 32 or ord(char) == 127 for char in provider_pr_url)


def _validate_provider_pr_id(provider_pr_id: str | None) -> None:
    """Reject a provider PR ID that is blank, padded or too long."""
    if provider_pr_id is not None and (
        not provider_pr_id.strip()
        or len(provider_pr_id) > 100
        or provider_pr_id != provider_pr_id.strip()
    ):
        raise HTTPException(status_code=422, detail="provider PR ID 无效")


def _validate_outcome_fields(
    outcome: DeliveryPublicationStatus,
    *,
    provider_pr_id: str | None,
    provider_pr_url: str | None,
    error_code: str | None,
) -> None:
    """Require the provider fields that each successful or failed result carries."""
    if outcome == DeliveryPublicationStatus.succeeded and (
        not provider_pr_id or not provider_pr_url or error_code is not None
    ):
        raise HTTPException(
            status_code=422,
            detail="成功回执必须包含 provider PR ID 和 HTTPS URL，且不能携带错误码",
        )
    if outcome == DeliveryPublicationStatus.failed and (
        not error_code
        or len(error_code) > 100
        or not re.fullmatch(r"[A-Za-z0-9_.:-]+", error_code)
        or provider_pr_id is not None
        or provider_pr_url is not None
    ):
        raise HTTPException(status_code=422, detail="失败回执必须包含 error_code")


async def _apply_publication_outcome(
    db: AsyncSession,
    *,
    intent_id: uuid.UUID,
    lease_token: uuid.UUID,
    outcome: DeliveryPublicationStatus,
    provider_pr_id: str | None,
    provider_pr_url: str | None,
    error_code: str | None,
    now: datetime,
) -> DeliveryPublicationIntent:
    """Write the result and return the reloaded intent."""
    result = await db.scalar(
        update(DeliveryPublicationIntent)
        .where(
            DeliveryPublicationIntent.id == intent_id,
            DeliveryPublicationIntent.lease_token == lease_token,
            DeliveryPublicationIntent.lease_expires_at > now,
            DeliveryPublicationIntent.status.in_(
                [
                    DeliveryPublicationStatus.pending.value,
                    DeliveryPublicationStatus.unknown.value,
                ]
            ),
        )
        .values(
            status=outcome.value,
            provider_pr_id=provider_pr_id,
            provider_pr_url=provider_pr_url,
            error_code=error_code,
            lease_token=None,
            claimed_by=None,
            lease_expires_at=None,
        )
        .returning(DeliveryPublicationIntent.id)
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="发布领取已失效或结果已记录",
        )
    updated = await db.get(DeliveryPublicationIntent, result, populate_existing=True)
    if updated is None:  # The row was atomically updated above.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="发布回执写入后无法读取",
        )
    return updated
