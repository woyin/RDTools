"""Versions router: project version CRUD and work item linkage."""

import uuid
from datetime import UTC, datetime
from typing import Any, cast

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission, get_project_role
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.models.version import ProjectVersion, VersionStatus, WorkItemVersion
from app.models.work_item import WorkItem, WorkItemStatus
from app.versions.schemas import (
    VersionCreate,
    VersionReleaseRequest,
    VersionResponse,
    VersionUpdate,
    WorkItemVersionAdd,
    WorkItemVersionResponse,
)

from app.work_items.access import WorkItemPrincipal, get_visible_work_item

router = APIRouter(prefix="/versions", tags=["versions"])


def _to_response(v: ProjectVersion, affects: int = 0, fix: int = 0) -> VersionResponse:
    return VersionResponse(
        id=v.id,
        project_id=v.project_id,
        name=v.name,
        description=v.description,
        release_date=v.release_date,
        status=v.status,
        released_by=v.released_by,
        released_by_name=(v.releaser.full_name or v.releaser.username) if v.releaser else None,
        affects_count=affects,
        fix_count=fix,
        created_at=v.created_at,
        updated_at=v.updated_at,
    )


async def _get_counts(db: AsyncSession, version_ids: list[uuid.UUID]) -> dict[uuid.UUID, tuple[int, int]]:
    """Get (affects_count, fix_count) for each version."""
    if not version_ids:
        return {}
    result = await db.execute(
        select(
            WorkItemVersion.version_id,
            WorkItemVersion.version_type,
            func.count(WorkItemVersion.id),
        )
        .where(WorkItemVersion.version_id.in_(version_ids))
        .group_by(WorkItemVersion.version_id, WorkItemVersion.version_type)
    )
    counts: dict[uuid.UUID, dict[str, int]] = {}
    for vid, vtype, cnt in result.all():
        counts.setdefault(vid, {"affects": 0, "fix": 0})
        counts[vid][vtype] = cnt
    return {vid: (c.get("affects", 0), c.get("fix", 0)) for vid, c in counts.items()}


@router.get("/projects/{project_id}", response_model=list[VersionResponse])
async def list_versions(
    project_id: uuid.UUID,
    status_filter: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all versions for a project."""
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.view
    )
    q = select(ProjectVersion).where(ProjectVersion.project_id == project_id)
    if status_filter:
        q = q.where(ProjectVersion.status == status_filter)
    q = q.order_by(ProjectVersion.release_date.desc().nullslast(), ProjectVersion.name)

    result = await db.execute(q)
    versions = list(result.scalars().all())

    counts = await _get_counts(db, [v.id for v in versions])
    return [
        _to_response(v, *counts.get(v.id, (0, 0)))
        for v in versions
    ]


@router.post(
    "/projects/{project_id}",
    response_model=VersionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_version(
    project_id: uuid.UUID,
    data: VersionCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new version."""
    role = await get_project_role(db, current_user, project_id)
    if role not in ("owner", "admin"):
        raise HTTPException(status_code=403, detail="需要管理员权限")

    version = ProjectVersion(
        project_id=project_id,
        name=data.name,
        description=data.description,
        release_date=data.release_date,
    )
    db.add(version)
    await db.flush()
    await db.refresh(version)
    return _to_response(version)


@router.get("/{version_id}", response_model=VersionResponse)
async def get_version(
    version_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a single version."""
    result = await db.execute(
        select(ProjectVersion).where(ProjectVersion.id == version_id)
    )
    version = result.scalar_one_or_none()
    if not version:
        raise HTTPException(status_code=404, detail="版本不存在")
    await ensure_project_permission(
        db, current_user, version.project_id, PermissionResource.projects, PermissionAction.view
    )

    counts = await _get_counts(db, [version_id])
    return _to_response(version, *counts.get(version_id, (0, 0)))


@router.put("/{version_id}", response_model=VersionResponse)
async def update_version(
    version_id: uuid.UUID,
    data: VersionUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a version."""
    result = await db.execute(
        select(ProjectVersion).where(ProjectVersion.id == version_id)
    )
    version = result.scalar_one_or_none()
    if not version:
        raise HTTPException(status_code=404, detail="版本不存在")

    role = await get_project_role(db, current_user, version.project_id)
    if role not in ("owner", "admin"):
        raise HTTPException(status_code=403, detail="需要管理员权限")

    if data.name is not None:
        version.name = data.name
    if data.description is not None:
        version.description = data.description
    if data.release_date is not None:
        version.release_date = data.release_date
    if data.status is not None:
        version.status = data.status

    await db.flush()
    await db.refresh(version)
    counts = await _get_counts(db, [version_id])
    return _to_response(version, *counts.get(version_id, (0, 0)))


@router.post("/{version_id}/release", response_model=VersionResponse)
async def release_version(
    version_id: uuid.UUID,
    data: VersionReleaseRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Release a version. Optionally auto-close linked work items."""
    result = await db.execute(
        select(ProjectVersion).where(ProjectVersion.id == version_id)
    )
    version = result.scalar_one_or_none()
    if not version:
        raise HTTPException(status_code=404, detail="版本不存在")

    role = await get_project_role(db, current_user, version.project_id)
    if role not in ("owner", "admin"):
        raise HTTPException(status_code=403, detail="需要管理员权限")

    version.status = VersionStatus.released.value
    version.release_date = datetime.now(UTC).date()
    version.released_by = current_user.id

    if data.auto_close_work_items:
        # Close all work items that have this as fix version and are in "done" status
        fix_links = await db.execute(
            select(WorkItemVersion.work_item_id).where(
                WorkItemVersion.version_id == version_id,
                WorkItemVersion.version_type == "fix",
            )
        )
        wi_ids = [row[0] for row in fix_links.all()]
        if wi_ids:
            await db.execute(
                update(WorkItem)
                .where(
                    WorkItem.id.in_(wi_ids),
                    WorkItem.status.in_([WorkItemStatus.done.value, WorkItemStatus.needs_validation.value]),
                )
                .values(status=WorkItemStatus.closed.value)
            )

    await db.flush()
    await db.refresh(version)
    counts = await _get_counts(db, [version_id])
    return _to_response(version, *counts.get(version_id, (0, 0)))


@router.delete("/{version_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_version(
    version_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a version (and its work item links)."""
    result = await db.execute(
        select(ProjectVersion).where(ProjectVersion.id == version_id)
    )
    version = result.scalar_one_or_none()
    if not version:
        raise HTTPException(status_code=404, detail="版本不存在")

    role = await get_project_role(db, current_user, version.project_id)
    if role not in ("owner", "admin"):
        raise HTTPException(status_code=403, detail="需要管理员权限")

    await db.execute(
        delete(WorkItemVersion).where(WorkItemVersion.version_id == version_id)
    )
    await db.delete(version)
    await db.flush()


# ---------- Work Item <-> Version linkage ----------


@router.get(
    "/work-items/{work_item_id}",
    response_model=list[WorkItemVersionResponse],
)
async def list_work_item_versions(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List versions linked to a work item (both affects and fix)."""
    await get_visible_work_item(db, WorkItemPrincipal.from_request(current_user), work_item_id)
    result = await db.execute(
        select(WorkItemVersion).where(WorkItemVersion.work_item_id == work_item_id)
    )
    links = result.scalars().all()
    return [
        WorkItemVersionResponse(
            id=lnk.id,
            work_item_id=lnk.work_item_id,
            version_id=lnk.version_id,
            version_name=lnk.version.name if lnk.version else None,
            version_type=lnk.version_type,
            created_at=lnk.created_at,
        )
        for lnk in links
    ]


@router.post(
    "/work-items/{work_item_id}",
    response_model=WorkItemVersionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_work_item_version(
    work_item_id: uuid.UUID,
    data: WorkItemVersionAdd,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Link a version to a work item (as affects or fix version)."""
    item = await get_visible_work_item(
        db, WorkItemPrincipal.from_request(current_user), work_item_id, PermissionAction.edit,
    )
    if data.version_type not in ("affects", "fix"):
        raise HTTPException(status_code=400, detail="version_type 必须是 'affects' 或 'fix'")

    # Check version exists
    ver_result = await db.execute(
        select(ProjectVersion).where(ProjectVersion.id == data.version_id)
    )
    version = ver_result.scalar_one_or_none()
    if not version:
        raise HTTPException(status_code=404, detail="版本不存在")

    if version.project_id != item.project_id:
        raise HTTPException(status_code=422, detail="版本必须属于事项所在项目")

    # Check not already linked with same type
    existing = await db.execute(
        select(WorkItemVersion).where(
            WorkItemVersion.work_item_id == work_item_id,
            WorkItemVersion.version_id == data.version_id,
            WorkItemVersion.version_type == data.version_type,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="工作项已关联此版本")

    link = WorkItemVersion(
        work_item_id=work_item_id,
        version_id=data.version_id,
        version_type=data.version_type,
    )
    db.add(link)
    await db.flush()
    await db.refresh(link)
    return WorkItemVersionResponse(
        id=link.id,
        work_item_id=link.work_item_id,
        version_id=link.version_id,
        version_name=version.name,
        version_type=link.version_type,
        created_at=link.created_at,
    )


@router.delete(
    "/work-items/{work_item_id}/{link_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_work_item_version(
    work_item_id: uuid.UUID,
    link_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Unlink a version from a work item."""
    await get_visible_work_item(
        db, WorkItemPrincipal.from_request(current_user), work_item_id, PermissionAction.edit,
    )
    result = cast(CursorResult[Any], await db.execute(
        delete(WorkItemVersion).where(
            WorkItemVersion.id == link_id,
            WorkItemVersion.work_item_id == work_item_id,
        )
    ))
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="工作项未关联此版本")


@router.get(
    "/projects/{project_id}/report",
    response_model=list[dict],
)
async def version_report(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Version report: for each version, show completion status of linked work items.
    Useful for release planning.
    Useful for release planning.

    Loads all versions, then computes per-version work-item status breakdown
    in a single grouped query instead of one query per version (avoids N+1).
    """
    result = await db.execute(
        select(ProjectVersion)
        .where(ProjectVersion.project_id == project_id)
        .order_by(ProjectVersion.release_date.desc().nullslast())
    )
    versions = list(result.scalars().all())

    # Single grouped query: (version_id, status) -> count of fix-version items.
    version_ids = [v.id for v in versions]
    breakdown_by_version: dict[str, dict[str, int]] = {}
    if version_ids:
        grouped = (
            await db.execute(
                select(
                    WorkItemVersion.version_id,
                    WorkItem.status,
                    func.count(WorkItem.id),
                )
                .join(WorkItemVersion, WorkItemVersion.work_item_id == WorkItem.id)
                .where(
                    WorkItemVersion.version_id.in_(version_ids),
                    WorkItemVersion.version_type == "fix",
                )
                .group_by(WorkItemVersion.version_id, WorkItem.status)
            )
        ).all()
        for vid, status, cnt in grouped:
            breakdown_by_version.setdefault(str(vid), {})[status] = cnt

    report = []
    for v in versions:
        status_breakdown = breakdown_by_version.get(str(v.id), {})

        total_fix = sum(status_breakdown.values())
        done_fix = status_breakdown.get(WorkItemStatus.done.value, 0) + status_breakdown.get(WorkItemStatus.closed.value, 0)

        report.append({
            "version_id": str(v.id),
            "version_name": v.name,
            "status": v.status,
            "release_date": str(v.release_date) if v.release_date else None,
            "total_fix_items": total_fix,
            "completed_fix_items": done_fix,
            "completion_pct": round(done_fix / total_fix * 100, 1) if total_fix > 0 else 0,
            "status_breakdown": status_breakdown,
        })

    return report
