"""Delivery artifact store (P02): immutable bytes + authorized reads.

Content is stored under a controlled directory inside the existing
persistent volume (uploads volume root by default). Artifacts are content
addressed (sha256): storing identical content twice reuses the existing
file while keeping BOTH originating links. Reads require project view
permission — cross-project reads are refused.
"""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import ensure_project_permission
from app.models.delivery_artifact import DeliveryArtifact
from app.models.permission import PermissionAction, PermissionResource
from app.work_items.access import WorkItemPrincipal

# Storage root override for tests; production uses the persistent volume path.
STORAGE_ROOT: Path | None = None


def _storage_root() -> Path:
    from app.core.config import get_settings

    if STORAGE_ROOT is not None:
        return STORAGE_ROOT
    root = Path(get_settings().code_agent.workspace_root or "./code_agent_workspaces")
    return root.parent / "delivery_artifacts"


def _storage_path(root: Path, sha256: str) -> Path:
    """Fan out two levels to avoid huge flat directories."""
    return root / sha256[:2] / sha256[2:4] / sha256


async def store_artifact(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    *,
    project_id: uuid.UUID,
    content: bytes,
    kind: str,
    run_id: uuid.UUID | None = None,
    attempt: int = 1,
    base_revision: str | None = None,
    head_revision: str | None = None,
    target_tree: str | None = None,
    manifest: dict[str, Any] | None = None,
) -> DeliveryArtifact:
    """Persist immutable evidence content and its metadata.

    Content-addressed: identical bytes reuse the stored file, but a new
    metadata row preserves THIS run/snapshot as a source.
    """
    await ensure_project_permission(
        db, principal.user, project_id,
        PermissionResource.code_agent, PermissionAction.create,
    )
    sha256 = hashlib.sha256(content).hexdigest()
    root = _storage_root()
    path = _storage_path(root, sha256)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(content)
        tmp.replace(path)  # atomic publish

    artifact = DeliveryArtifact(
        project_id=project_id,
        run_id=run_id,
        attempt=attempt,
        created_by=principal.user.id,
        kind=kind,
        base_revision=base_revision,
        head_revision=head_revision,
        target_tree=target_tree,
        sha256=sha256,
        size_bytes=len(content),
        storage_path=str(path),
        manifest=manifest,
    )
    db.add(artifact)
    await db.flush()
    return artifact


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
    if not path.exists():
        # Workspace/volume cleanup must not break audit reads of live files;
        # a missing file is reported, never silently re-created.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="产物内容已丢失")
    return artifact, path.read_bytes()


def content_tree_digest(entries: list[dict[str, Any]]) -> str | None:
    """Digest over the normalized final file tree (path + content digest)."""
    if not entries:
        return None
    lines = sorted(
        f"{e['path']}:{e['sha256']}" for e in entries if e.get("sha256")
    )
    blob = "\n".join(lines).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()
