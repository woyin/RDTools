"""Immutable approval bindings for managed agent actions."""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

POLICY_VERSION = "agent-tool-approval/v1"
_APPROVAL_METADATA = frozenset({"approved_by", "approved_at"})


class ApprovalManifestError(ValueError):
    """The action cannot be bound to a verifiable approval manifest."""


def canonical_json(value: Any) -> str:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        allow_nan=False,
    )


def manifest_hash(manifest: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_json(manifest).encode("utf-8")).hexdigest()


def manifest_hash_matches(manifest: Mapping[str, Any], expected: str | None) -> bool:
    if not expected:
        return False
    try:
        return manifest_hash(manifest) == expected
    except (TypeError, ValueError):
        return False


async def workspace_tree_digest(workspace_path: str | None) -> str | None:
    """Stage the current sandbox content and return its exact Git tree id."""
    if not workspace_path:
        return None
    workspace = Path(workspace_path)
    if not workspace.is_dir():
        raise ApprovalManifestError("审批工作区不存在，无法验证文件树。")
    for args in (("add", "-A"), ("write-tree",)):
        process = await asyncio.create_subprocess_exec(
            "git", "-C", str(workspace), *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await process.communicate()
        if process.returncode != 0:
            reason = stderr.decode("utf-8", errors="replace").strip()
            raise ApprovalManifestError(reason or "无法计算审批工作区文件树。")
        if args[0] == "write-tree":
            digest = stdout.decode("ascii", errors="replace").strip()
            if not digest:
                raise ApprovalManifestError("审批工作区文件树摘要为空。")
            return digest
    return None


async def _context_bundle_hash(db: AsyncSession, run: Any) -> str | None:
    if run.context_bundle_id is None:
        return None
    from app.models.agent_run import ContextBundle

    bundle = await db.get(ContextBundle, run.context_bundle_id)
    if bundle is None or bundle.project_id != run.project_id:
        raise ApprovalManifestError("运行固定事项快照不存在或项目不匹配。")
    value = bundle.bundle
    if not isinstance(value, dict) or not isinstance(value.get("entries"), list):
        raise ApprovalManifestError("运行固定事项快照格式无效。")
    try:
        material = {
            "schema_version": value["schema_version"],
            "entries": [
                {key: entry[key] for key in ("kind", "ref", "version", "sha256")}
                for entry in value["entries"]
            ],
            "task": value["task"],
            "authorization": value["authorization"],
            "allowed_actions": value["allowed_actions"],
            "budget": value["budget"],
        }
        computed_hash = hashlib.sha256(canonical_json(material).encode("utf-8")).hexdigest()
    except (KeyError, TypeError, ValueError) as exc:
        raise ApprovalManifestError("运行固定事项快照摘要无法验证。") from exc
    if computed_hash != bundle.input_hash:
        raise ApprovalManifestError("运行固定事项快照内容与摘要不匹配。")
    return computed_hash


async def _delivery_artifact(
    db: AsyncSession, run: Any, arguments: Mapping[str, Any],
) -> dict[str, Any] | None:
    raw_coding_run_id = arguments.get("coding_agent_run_id")
    if raw_coding_run_id is None:
        return None
    try:
        coding_run_id = uuid.UUID(str(raw_coding_run_id))
    except (TypeError, ValueError) as exc:
        raise ApprovalManifestError("编码运行引用无效。") from exc

    from app.models.coding_agent_run import CodingAgentRun
    from app.models.delivery_artifact import DeliveryArtifact

    coding_run = await db.get(CodingAgentRun, coding_run_id)
    if (
        coding_run is None
        or coding_run.parent_run_id != run.id
        or coding_run.project_id != run.project_id
        or coding_run.user_id != run.user_id
        or (run.repository_id is not None and coding_run.repository_id != run.repository_id)
    ):
        raise ApprovalManifestError("编码产物不属于当前运行、项目或发起人。")
    artifact = await db.scalar(
        select(DeliveryArtifact)
        .where(
            DeliveryArtifact.run_id == coding_run.id,
            DeliveryArtifact.project_id == run.project_id,
            DeliveryArtifact.created_by == run.user_id,
            DeliveryArtifact.trust_source == "trusted_runner",
        )
        .order_by(DeliveryArtifact.attempt.desc(), DeliveryArtifact.created_at.desc())
        .limit(1)
    )
    if artifact is None:
        raise ApprovalManifestError("编码运行缺少受信任的交付产物。")
    if (
        artifact.repository_id != coding_run.repository_id
        or artifact.input_version != coding_run.input_version
    ):
        raise ApprovalManifestError("受信任交付产物与编码运行输入不匹配。")
    return {
        "id": str(artifact.id),
        "run_id": str(artifact.run_id),
        "attempt": artifact.attempt,
        "repository_id": str(artifact.repository_id) if artifact.repository_id else None,
        "input_version": artifact.input_version,
        "trust_source": artifact.trust_source,
        "kind": artifact.kind,
        "sha256": artifact.sha256,
        "target_tree": artifact.target_tree,
    }


def _target_project_id(run: Any, arguments: Mapping[str, Any]) -> str | None:
    """Project id named by the action, else the run's own project."""
    project_id = arguments.get("project_id")
    if project_id is not None:
        return str(project_id)
    return str(run.project_id) if run.project_id is not None else None


def _target_branch(arguments: Mapping[str, Any]) -> str | None:
    """First explicit branch named by the action, if any."""
    return next((
        str(arguments[key]) for key in ("target_branch", "base_branch", "branch")
        if arguments.get(key) is not None
    ), None)


async def _target_repository(
    db: AsyncSession,
    run: Any,
    payload: Mapping[str, Any],
    arguments: Mapping[str, Any],
) -> tuple[uuid.UUID | None, str | None]:
    """Resolve the target repository of the action and its default branch."""
    target_repository_id = arguments.get("repository_id")
    if target_repository_id is None:
        target_repository_id = payload.get("target_repository_id")
    if target_repository_id is None:
        target_repository_id = run.repository_id
    if target_repository_id is None:
        return None, None
    from app.models.repository import Repository

    try:
        repository_id = uuid.UUID(str(target_repository_id))
    except (TypeError, ValueError) as exc:
        raise ApprovalManifestError("目标仓库引用无效。") from exc
    repository = await db.get(Repository, repository_id)
    if repository is None or repository.project_id != run.project_id:
        raise ApprovalManifestError("目标仓库不属于当前项目。")
    return repository.id, repository.default_branch


async def _review_record_id(
    db: AsyncSession, run: Any, review_snapshot_id: Any
) -> uuid.UUID | None:
    """Resolve the review record bound to the action's snapshot reference."""
    if not review_snapshot_id or run.project_id is None:
        return None
    from app.models.agent_run import ReviewRecord

    return await db.scalar(select(ReviewRecord.id).where(
        ReviewRecord.project_id == run.project_id,
        ReviewRecord.snapshot_ref == str(review_snapshot_id),
    ).order_by(ReviewRecord.created_at.desc()).limit(1))


async def build_approval_manifest(
    db: AsyncSession,
    run: Any,
    payload: Mapping[str, Any] | None,
    *,
    tree_digest: str | None,
) -> dict[str, Any]:
    """Capture the immutable action, input, review, artifact and target."""
    if not isinstance(payload, Mapping):
        raise ApprovalManifestError("受管审批缺少结构化动作。")
    tool_name = payload.get("tool")
    arguments = payload.get("arguments")
    if not isinstance(tool_name, str) or not tool_name or not isinstance(arguments, Mapping):
        raise ApprovalManifestError("受管审批动作不完整。")

    target_project_id = _target_project_id(run, arguments)
    branch = _target_branch(arguments)
    target_repository_id, repository_default_branch = await _target_repository(
        db, run, payload, arguments
    )
    if branch is None:
        branch = repository_default_branch

    review_snapshot_id = payload.get("snapshot_id")
    review_id = await _review_record_id(db, run, review_snapshot_id)

    manifest = {
        "version": 1,
        "policy_version": POLICY_VERSION,
        "run_id": str(run.id),
        "project_id": str(run.project_id) if run.project_id is not None else None,
        "work_item_id": str(run.work_item_id) if run.work_item_id is not None else None,
        "input_version": run.input_version,
        "context_bundle_id": (
            str(run.context_bundle_id) if run.context_bundle_id is not None else None
        ),
        "context_bundle_hash": await _context_bundle_hash(db, run),
        "action": {
            "tool": tool_name,
            "arguments": dict(arguments),
        },
        "target": {
            "project_id": target_project_id,
            "repository_id": (
                str(target_repository_id) if target_repository_id is not None else None
            ),
            "branch": branch,
            "default_branch": repository_default_branch,
            # The current open_pr tool only commits inside the isolated clone.
            "remote_publish": False,
        },
        "artifact": await _delivery_artifact(db, run, arguments),
        "tree_digest": tree_digest,
        "review_id": str(review_id) if review_id is not None else None,
        "review_snapshot_id": str(review_snapshot_id) if review_snapshot_id else None,
        "approved_by": None,
        "approved_at": None,
    }
    try:
        canonical_json(manifest)
    except (TypeError, ValueError) as exc:
        raise ApprovalManifestError("审批动作包含无法固化的参数。") from exc
    return manifest


def approval_manifest_matches(
    stored: Mapping[str, Any], current: Mapping[str, Any],
) -> bool:
    """Compare immutable approval scope while ignoring decision metadata."""
    stored_immutable = {key: value for key, value in stored.items() if key not in _APPROVAL_METADATA}
    current_immutable = {key: value for key, value in current.items() if key not in _APPROVAL_METADATA}
    return canonical_json(stored_immutable) == canonical_json(current_immutable)


def approved_manifest(
    manifest: Mapping[str, Any], *, approver_id: uuid.UUID, decided_at: datetime,
) -> dict[str, Any]:
    result = dict(manifest)
    result["approved_by"] = str(approver_id)
    result["approved_at"] = decided_at.isoformat()
    return result
