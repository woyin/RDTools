"""Delivery artifact store (P02): immutable bytes + authorized reads.

Content is stored under a controlled directory inside the existing
persistent volume (uploads volume root by default). Artifacts are content
addressed (sha256): storing identical content twice reuses the existing
file while keeping BOTH originating links. Reads require project view
permission — cross-project reads are refused.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import ensure_project_permission
from app.models.delivery_artifact import DeliveryArtifact
from app.models.permission import PermissionAction, PermissionResource
from app.work_items.access import WorkItemPrincipal

if TYPE_CHECKING:
    from app.models.coding_agent_run import CodingAgentRun
    from app.models.work_item import WorkItem

# Storage root override for tests; production uses the persistent volume path.
STORAGE_ROOT: Path | None = None


class ArtifactIntegrityError(ValueError):
    """A content-addressed artifact does not match its persisted digest."""


def _storage_root() -> Path:
    from app.core.config import get_settings

    if STORAGE_ROOT is not None:
        return STORAGE_ROOT.expanduser().resolve()
    return Path(get_settings().delivery.artifact_storage_root).expanduser().resolve()


def _storage_path(root: Path, sha256: str) -> Path:
    """Fan out two levels to avoid huge flat directories."""
    return root / sha256[:2] / sha256[2:4] / sha256


def _file_digest(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65_536), b""):
            size += len(chunk)
            digest.update(chunk)
    return digest.hexdigest(), size


def _verify_content(path: Path, expected_sha256: str, expected_size: int) -> None:
    if not path.is_file():
        raise ArtifactIntegrityError("产物内容已丢失")
    actual_sha256, actual_size = _file_digest(path)
    if actual_sha256 != expected_sha256 or actual_size != expected_size:
        raise ArtifactIntegrityError("产物内容与保存的摘要不一致")


def _publish_content(path: Path, content: bytes, expected_sha256: str) -> None:
    """Publish bytes without shared temp names or replacing corrupt content."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        _verify_content(path, expected_sha256, len(content))
        return

    fd, temp_name = tempfile.mkstemp(
        prefix=f".{expected_sha256}.", suffix=".tmp", dir=path.parent,
    )
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            # The hard-link publish is atomic and cannot overwrite an object
            # published by another writer for the same content digest.
            os.link(temp_path, path)
            directory_fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except FileExistsError:
            _verify_content(path, expected_sha256, len(content))
    finally:
        temp_path.unlink(missing_ok=True)


def _request_fingerprint(
    *, project_id: uuid.UUID, work_item_id: uuid.UUID | None,
    repository_id: uuid.UUID | None, run_id: uuid.UUID | None,
    attempt_id: uuid.UUID | None, attempt: int, input_version: str | None,
    kind: str, trust_source: str, base_revision: str | None,
    head_revision: str | None, target_tree: str | None, sha256: str,
    size_bytes: int, manifest: dict[str, Any] | None,
) -> str:
    material = {
        "project_id": str(project_id),
        "work_item_id": str(work_item_id) if work_item_id else None,
        "repository_id": str(repository_id) if repository_id else None,
        "run_id": str(run_id) if run_id else None,
        "attempt_id": str(attempt_id) if attempt_id else None,
        "attempt": attempt,
        "input_version": input_version,
        "kind": kind,
        "trust_source": trust_source,
        "base_revision": base_revision,
        "head_revision": head_revision,
        "target_tree": target_tree,
        "sha256": sha256,
        "size_bytes": size_bytes,
        "manifest": manifest,
    }
    try:
        encoded = json.dumps(
            material, ensure_ascii=False, sort_keys=True,
            separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="产物元数据不是有效 JSON") from exc
    return hashlib.sha256(encoded).hexdigest()


async def _resolve_lineage(
    db: AsyncSession,
    *, project_id: uuid.UUID, work_item_id: uuid.UUID | None,
    repository_id: uuid.UUID | None, run_id: uuid.UUID | None,
    attempt_id: uuid.UUID | None, attempt: int, input_version: str | None,
) -> tuple[uuid.UUID | None, uuid.UUID | None, str | None]:
    """Resolve and validate the work item, repository, run and attempt lineage."""
    if work_item_id is not None:
        item = await _project_work_item(
            db, work_item_id, project_id, "交付产物事项与项目不匹配",
        )
        repository_id = _item_repository(item, repository_id)
    if run_id is not None:
        work_item_id, repository_id, input_version = await _resolve_run_lineage(
            db, project_id=project_id, run_id=run_id, work_item_id=work_item_id,
            repository_id=repository_id, input_version=input_version,
        )
    elif attempt_id is not None:
        raise HTTPException(status_code=422, detail="attempt_id 必须关联编码运行")
    await _require_project_repository(db, repository_id, project_id)
    await _require_attempt_lineage(
        db, attempt_id=attempt_id, attempt=attempt, run_id=run_id,
    )
    return work_item_id, repository_id, input_version


async def _project_work_item(
    db: AsyncSession, work_item_id: uuid.UUID, project_id: uuid.UUID, mismatch_detail: str,
) -> WorkItem:
    """Load a work item and require that it belongs to the project."""
    from app.models.work_item import WorkItem

    item = await db.get(WorkItem, work_item_id)
    if item is None or item.project_id != project_id:
        raise HTTPException(status_code=409, detail=mismatch_detail)
    return item


def _item_repository(item: WorkItem, repository_id: uuid.UUID | None) -> uuid.UUID | None:
    """Apply the item's target repository, rejecting a conflicting explicit one."""
    if item.target_repository_id is None:
        return repository_id
    if repository_id is not None and repository_id != item.target_repository_id:
        raise HTTPException(status_code=409, detail="交付产物仓库与事项不匹配")
    return item.target_repository_id


async def _resolve_run_lineage(
    db: AsyncSession,
    *, project_id: uuid.UUID, run_id: uuid.UUID, work_item_id: uuid.UUID | None,
    repository_id: uuid.UUID | None, input_version: str | None,
) -> tuple[uuid.UUID | None, uuid.UUID | None, str | None]:
    """Resolve the work item, repository and input version implied by a run."""
    from app.models.coding_agent_run import CodingAgentRun

    run = await db.get(CodingAgentRun, run_id)
    if run is None or run.project_id != project_id:
        raise HTTPException(status_code=409, detail="交付产物运行与项目不匹配")
    work_item_id, repository_id = await _run_work_item_lineage(
        db, project_id=project_id, run=run, work_item_id=work_item_id,
        repository_id=repository_id,
    )
    repository_id = _run_repository_lineage(run, repository_id)
    input_version = _run_input_version(run, input_version)
    return work_item_id, repository_id, input_version


async def _run_work_item_lineage(
    db: AsyncSession, *, project_id: uuid.UUID, run: CodingAgentRun,
    work_item_id: uuid.UUID | None, repository_id: uuid.UUID | None,
) -> tuple[uuid.UUID | None, uuid.UUID | None]:
    """Apply the work item bound to the run, rejecting conflicting bindings."""
    if run.work_item_id is None:
        if work_item_id is not None:
            raise HTTPException(status_code=409, detail="交付产物事项未绑定到该运行")
        return work_item_id, repository_id
    if work_item_id is not None and work_item_id != run.work_item_id:
        raise HTTPException(status_code=409, detail="交付产物运行与事项不匹配")
    item = await _project_work_item(
        db, run.work_item_id, project_id, "交付产物运行事项与项目不匹配",
    )
    return run.work_item_id, _item_repository(item, repository_id)


def _run_repository_lineage(
    run: CodingAgentRun, repository_id: uuid.UUID | None,
) -> uuid.UUID | None:
    """Apply the repository bound to the run, rejecting conflicting bindings."""
    if run.repository_id is None:
        if repository_id is not None:
            raise HTTPException(status_code=409, detail="交付产物仓库未绑定到该运行")
        return repository_id
    if repository_id is not None and repository_id != run.repository_id:
        raise HTTPException(status_code=409, detail="交付产物运行与仓库不匹配")
    return run.repository_id


def _run_input_version(run: CodingAgentRun, input_version: str | None) -> str | None:
    """Return the run input version, rejecting a conflicting explicit one."""
    if input_version is not None and run.input_version != input_version:
        raise HTTPException(status_code=409, detail="交付产物运行输入版本不匹配")
    return run.input_version


async def _require_project_repository(
    db: AsyncSession, repository_id: uuid.UUID | None, project_id: uuid.UUID,
) -> None:
    """Require an explicit repository to belong to the project."""
    if repository_id is None:
        return
    from app.models.repository import Repository

    repository = await db.get(Repository, repository_id)
    if repository is None or repository.project_id != project_id:
        raise HTTPException(status_code=409, detail="交付产物仓库与项目不匹配")


async def _require_attempt_lineage(
    db: AsyncSession, *, attempt_id: uuid.UUID | None, attempt: int,
    run_id: uuid.UUID | None,
) -> None:
    """Require a supplied attempt to belong to the run and attempt number."""
    if attempt_id is None:
        return
    from app.models.execution_job import ExecutionAttempt, ExecutionJob

    attempt_row = await db.get(ExecutionAttempt, attempt_id)
    if attempt_row is None or attempt_row.attempt != attempt:
        raise HTTPException(status_code=409, detail="交付产物执行尝试不匹配")
    job = await db.get(ExecutionJob, attempt_row.job_id)
    if job is None or job.coding_run_id != run_id:
        raise HTTPException(status_code=409, detail="交付产物尝试不属于该编码运行")


async def store_artifact(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    *,
    project_id: uuid.UUID,
    content: bytes,
    kind: str,
    run_id: uuid.UUID | None = None,
    attempt_id: uuid.UUID | None = None,
    attempt: int = 1,
    work_item_id: uuid.UUID | None = None,
    repository_id: uuid.UUID | None = None,
    input_version: str | None = None,
    trust_source: str = "self_reported",
    operation_id: str | None = None,
    base_revision: str | None = None,
    head_revision: str | None = None,
    target_tree: str | None = None,
    manifest: dict[str, Any] | None = None,
) -> DeliveryArtifact:
    """Persist immutable evidence content and its metadata.

    Content-addressed: identical bytes reuse the stored file, but a new
    metadata row preserves THIS run/snapshot as a source.
    """
    _require_artifact_scope(principal, project_id)
    await ensure_project_permission(
        db, principal.user, project_id,
        PermissionResource.code_agent, PermissionAction.create,
    )
    operation_id = _validate_artifact_options(attempt, trust_source, operation_id)

    work_item_id, repository_id, input_version = await _resolve_lineage(
        db, project_id=project_id, work_item_id=work_item_id,
        repository_id=repository_id, run_id=run_id, attempt_id=attempt_id,
        attempt=attempt, input_version=input_version,
    )
    sha256 = hashlib.sha256(content).hexdigest()
    request_hash = _request_fingerprint(
        project_id=project_id, work_item_id=work_item_id,
        repository_id=repository_id, run_id=run_id, attempt_id=attempt_id,
        attempt=attempt, input_version=input_version, kind=kind,
        trust_source=trust_source, base_revision=base_revision,
        head_revision=head_revision, target_tree=target_tree, sha256=sha256,
        size_bytes=len(content), manifest=manifest,
    )
    if operation_id is not None:
        existing = await _find_operation_artifact(db, principal.user.id, operation_id)
        if existing is not None:
            return _resume_existing_artifact(existing, request_hash)

    path = _publish_artifact_content(content, sha256)

    artifact = DeliveryArtifact(
        project_id=project_id,
        run_id=run_id,
        attempt_id=attempt_id,
        attempt=attempt,
        work_item_id=work_item_id,
        repository_id=repository_id,
        input_version=input_version,
        created_by=principal.user.id,
        trust_source=trust_source,
        operation_id=operation_id,
        request_hash=request_hash,
        kind=kind,
        base_revision=base_revision,
        head_revision=head_revision,
        target_tree=target_tree,
        sha256=sha256,
        size_bytes=len(content),
        storage_path=str(path),
        manifest=manifest,
    )
    try:
        async with db.begin_nested():
            db.add(artifact)
            await db.flush()
    except IntegrityError:
        if operation_id is None:
            raise
        return await _requery_operation_artifact(
            db, principal.user.id, operation_id, request_hash,
        )
    return artifact


def _require_artifact_scope(principal: WorkItemPrincipal, project_id: uuid.UUID) -> None:
    """Require the principal's project scope to include the target project."""
    if principal.scopes.restricts_projects() and str(project_id) not in principal.scopes.projects:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="产物不存在")


def _validate_artifact_options(
    attempt: int, trust_source: str, operation_id: str | None,
) -> str | None:
    """Validate attempt, trust source and operation id; return the normalized id."""
    if attempt < 1:
        raise HTTPException(status_code=422, detail="attempt 必须大于等于 1")
    if trust_source not in {"self_reported", "trusted_runner", "trusted_provider"}:
        raise HTTPException(status_code=422, detail="产物来源信任类型无效")
    if operation_id is None:
        return None
    normalized = operation_id.strip()
    if not normalized or len(normalized) > 100:
        raise HTTPException(status_code=422, detail="operation_id 长度无效")
    return normalized


async def _find_operation_artifact(
    db: AsyncSession, user_id: uuid.UUID, operation_id: str,
) -> DeliveryArtifact | None:
    """Return the artifact already stored for this caller's operation id."""
    return await db.scalar(select(DeliveryArtifact).where(
        DeliveryArtifact.created_by == user_id,
        DeliveryArtifact.operation_id == operation_id,
    ))


def _resume_existing_artifact(
    existing: DeliveryArtifact, request_hash: str,
) -> DeliveryArtifact:
    """Reuse a stored artifact only when the repeated request is identical."""
    if existing.request_hash != request_hash:
        raise HTTPException(status_code=409, detail="operation_id 已用于不同的交付产物")
    try:
        _verify_content(Path(existing.storage_path), existing.sha256, existing.size_bytes)
    except ArtifactIntegrityError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return existing


async def _requery_operation_artifact(
    db: AsyncSession, user_id: uuid.UUID, operation_id: str, request_hash: str,
) -> DeliveryArtifact:
    """Reload the artifact after a concurrent insert won the operation id."""
    existing = await _find_operation_artifact(db, user_id, operation_id)
    if existing is None:
        raise HTTPException(status_code=409, detail="operation_id 已用于不同的交付产物")
    return _resume_existing_artifact(existing, request_hash)


def _publish_artifact_content(content: bytes, sha256: str) -> Path:
    """Store content at its content-addressed path; map integrity errors to 409."""
    path = _storage_path(_storage_root(), sha256)
    try:
        _publish_content(path, content, sha256)
    except ArtifactIntegrityError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return path


async def read_artifact(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    artifact_id: uuid.UUID,
) -> tuple[DeliveryArtifact, bytes]:
    """Authorized read: project view permission + same-project scope."""
    artifact = await db.get(DeliveryArtifact, artifact_id)
    if artifact is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="产物不存在")
    if principal.scopes.restricts_projects() and str(artifact.project_id) not in (
        principal.scopes.projects
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="产物不存在")
    await ensure_project_permission(
        db, principal.user, artifact.project_id,
        PermissionResource.code_agent, PermissionAction.view,
    )
    path = Path(artifact.storage_path)
    try:
        _verify_content(path, artifact.sha256, artifact.size_bytes)
        content = path.read_bytes()
    except ArtifactIntegrityError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return artifact, content


def content_tree_digest(entries: list[dict[str, Any]]) -> str | None:
    """Digest over the normalized final file tree (path + content digest)."""
    if not entries:
        return None
    lines = sorted(
        f"{e['path']}:{e['sha256']}" for e in entries if e.get("sha256")
    )
    blob = "\n".join(lines).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()
