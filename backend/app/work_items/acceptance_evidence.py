"""F3: human acceptance evidence for one Work Item (design §4.3).

Four kinds of evidence (pull request / commit / test result / human
conclusion) are appended by humans, each save bound to the work item
revision it was filed against. The conclusion is frozen:

  * evidence from an older revision is ``stale`` and never affects the
    conclusion;
  * a failed test or a failing human conclusion means ``not_satisfied``;
  * otherwise a passing human conclusion means ``satisfied``;
  * everything else (no evidence, pull requests, commits, passed or skipped
    tests) stays ``unknown``: a URL or SHA never claims success.

Nothing here reads executable specs, and the only audit row is the removal.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit_logs.service import AuditService
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User, UserKind, UserRole
from app.models.work_item import WorkItem
from app.models.work_item_evidence import WorkItemAcceptanceEvidence
from app.work_items.access import (
    WorkItemPrincipal,
    ensure_work_item_access,
    get_visible_work_item,
)

KIND_ORDER: tuple[str, ...] = (
    "pull_request",
    "commit",
    "test_result",
    "human_conclusion",
)

# Fields each kind accepts, and the subset it requires (§4.3 field table).
KIND_FIELDS: dict[str, tuple[str, ...]] = {
    "pull_request": ("url", "title"),
    "commit": ("sha",),
    "test_result": ("url", "test_name", "test_status"),
    "human_conclusion": ("verdict", "note"),
}
KIND_REQUIRED: dict[str, tuple[str, ...]] = {
    "pull_request": ("url",),
    "commit": ("sha",),
    "test_result": ("test_name", "test_status"),
    "human_conclusion": ("verdict", "note"),
}

# Every payload field that participates in the fingerprint, in a fixed order.
FINGERPRINT_FIELDS: tuple[str, ...] = (
    "kind",
    "url",
    "title",
    "sha",
    "test_name",
    "test_status",
    "verdict",
    "note",
)

SHA_PATTERN = re.compile(r"^[0-9a-f]{7,40}$")
URL_PATTERN = re.compile(r"^https?://[^\s]+$")
KIND_LIMIT = 50


class AcceptanceEvidenceCreate(BaseModel):
    """One evidence submission; ``expected_revision`` carries the save CAS."""

    # Unknown fields are rejected instead of silently ignored: a client that
    # invents a column must hear about it (§4.3 field table is closed).
    model_config = ConfigDict(extra="forbid")

    expected_revision: int
    kind: Literal["pull_request", "commit", "test_result", "human_conclusion"]
    url: str | None = Field(default=None, max_length=2000)
    title: str | None = Field(default=None, max_length=500)
    sha: str | None = Field(default=None, max_length=40)
    test_name: str | None = Field(default=None, max_length=200)
    test_status: Literal["passed", "failed", "skipped"] | None = None
    verdict: Literal["pass", "fail"] | None = None
    note: str | None = Field(default=None, max_length=2000)


def _blank_fields(payload: AcceptanceEvidenceCreate) -> list[str]:
    """Fields provided as empty or whitespace-only text."""
    return [
        field
        for field in FINGERPRINT_FIELDS
        if field != "kind"
        and isinstance(getattr(payload, field), str)
        and getattr(payload, field).strip() == ""
    ]


def _validate(payload: AcceptanceEvidenceCreate) -> None:
    """Reject missing required fields and fields the kind does not own."""
    kind = payload.kind
    allowed = KIND_FIELDS[kind]
    crossed = [
        field
        for field in FINGERPRINT_FIELDS
        if field != "kind" and field not in allowed and getattr(payload, field) is not None
    ]
    if crossed:
        raise HTTPException(status_code=422, detail="字段与证据类型不匹配")
    blank = _blank_fields(payload)
    if blank:
        raise HTTPException(status_code=422, detail="字段不能为空白")
    missing = [
        field for field in KIND_REQUIRED[kind] if getattr(payload, field) is None
    ]
    if missing:
        raise HTTPException(status_code=422, detail="缺少该证据类型的必填字段")
    if payload.url is not None and not URL_PATTERN.match(payload.url):
        raise HTTPException(status_code=422, detail="链接必须是 http(s) 地址")
    if payload.sha is not None and not SHA_PATTERN.match(payload.sha):
        raise HTTPException(status_code=422, detail="提交 SHA 必须是 7-40 位小写十六进制")


def _fingerprint(payload: AcceptanceEvidenceCreate, revision: int) -> str:
    """Canonical digest of the payload plus the revision it was filed against.

    The revision is part of the identity: re-confirming the same conclusion
    for a newer revision is new evidence, not a repeat of the stale row.
    """
    body = {field: getattr(payload, field) for field in FINGERPRINT_FIELDS}
    body["work_item_revision"] = revision
    canonical = json.dumps(
        body, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def _find_existing(
    db: AsyncSession, work_item_id: uuid.UUID, fingerprint: str
) -> WorkItemAcceptanceEvidence | None:
    """The idempotent hit for one (work item, fingerprint) pair."""
    return await db.scalar(
        select(WorkItemAcceptanceEvidence).where(
            WorkItemAcceptanceEvidence.work_item_id == work_item_id,
            WorkItemAcceptanceEvidence.fingerprint == fingerprint,
        )
    )


def _entry(row: WorkItemAcceptanceEvidence, revision: int) -> dict[str, Any]:
    """One serialized evidence row; ``stale`` compares to the current revision."""
    return {
        "id": str(row.id),
        "kind": row.kind,
        "url": row.url,
        "title": row.title,
        "sha": row.sha,
        "test_name": row.test_name,
        "test_status": row.test_status,
        "verdict": row.verdict,
        "note": row.note,
        "work_item_revision": row.work_item_revision,
        "stale": row.work_item_revision != revision,
        "created_by": str(row.created_by),
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _summary(rows: list[WorkItemAcceptanceEvidence], revision: int) -> dict[str, Any]:
    """The frozen three-state conclusion over the current revision's rows."""
    current = [row for row in rows if row.work_item_revision == revision]
    kinds_present = [
        kind for kind in KIND_ORDER if any(row.kind == kind for row in current)
    ]
    failed = any(
        row.test_status == "failed" or row.verdict == "fail" for row in current
    )
    passed = any(row.verdict == "pass" for row in current)
    if failed:
        conclusion = "not_satisfied"
    elif passed:
        conclusion = "satisfied"
    else:
        conclusion = "unknown"
    return {
        "conclusion": conclusion,
        "self_reported": True,
        "current_count": len(current),
        "stale_count": len(rows) - len(current),
        "kinds_present": kinds_present,
        "missing_kinds": [kind for kind in KIND_ORDER if kind not in kinds_present],
        "conflicts": (
            ["current_revision_has_conflicting_conclusions"]
            if failed and passed
            else []
        ),
    }


async def list_acceptance_evidence(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    work_item_id: uuid.UUID,
) -> dict[str, Any]:
    """List the item's evidence plus the conclusion for its current revision."""
    item = await get_visible_work_item(db, principal, work_item_id)
    rows = (
        await db.execute(
            select(WorkItemAcceptanceEvidence)
            .where(WorkItemAcceptanceEvidence.work_item_id == item.id)
            .order_by(
                WorkItemAcceptanceEvidence.created_at,
                WorkItemAcceptanceEvidence.id,
            )
        )
    ).scalars().all()
    # Frozen total order: filing time, then the kind order above, then id —
    # created_at can tie at one-second resolution, so the last two keys make
    # the list deterministic for both implementations.
    ordered = sorted(
        rows, key=lambda row: (row.created_at, KIND_ORDER.index(row.kind), str(row.id))
    )
    return {
        "work_item_revision": item.revision,
        "items": [_entry(row, item.revision) for row in ordered],
        "summary": _summary(ordered, item.revision),
    }


async def create_acceptance_evidence(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    work_item_id: uuid.UUID,
    payload: AcceptanceEvidenceCreate,
) -> tuple[WorkItemAcceptanceEvidence, bool]:
    """Store one evidence row; the bool reports whether a row was created."""
    item = await get_visible_work_item(
        db, principal, work_item_id, PermissionAction.edit
    )
    if principal.user.user_kind != UserKind.human.value:
        raise HTTPException(status_code=403, detail="自动化身份不能提交人工验收证据")
    _validate(payload)
    if item.project_id is None:
        raise HTTPException(status_code=422, detail="事项没有所属项目，不能保存验收证据")

    # The CAS answer comes from the locked row, not from the earlier read: a
    # concurrent writer that bumps the revision must block here and win the
    # check instead of letting this save through against a stale revision.
    current_revision = await db.scalar(
        select(WorkItem.revision).where(WorkItem.id == item.id).with_for_update()
    )
    if current_revision is None:
        raise HTTPException(status_code=404, detail="事项不存在")
    if payload.expected_revision != current_revision:
        raise HTTPException(
            status_code=409, detail="事项已更新，请刷新后确认当前版本"
        )

    fingerprint = _fingerprint(payload, current_revision)
    existing = await _find_existing(db, item.id, fingerprint)
    if existing is not None:
        return existing, False

    stored = await db.scalar(
        select(func.count())
        .select_from(WorkItemAcceptanceEvidence)
        .where(
            WorkItemAcceptanceEvidence.work_item_id == item.id,
            WorkItemAcceptanceEvidence.kind == payload.kind,
        )
    )
    if (stored or 0) >= KIND_LIMIT:
        raise HTTPException(status_code=422, detail="该类验收证据已达上限")

    row = WorkItemAcceptanceEvidence(
        project_id=item.project_id,
        work_item_id=item.id,
        work_item_revision=current_revision,
        created_by=principal.user.id,
        fingerprint=fingerprint,
        **{field: getattr(payload, field) for field in FINGERPRINT_FIELDS},
    )
    # A racing identical save can commit between the lookup above and this
    # insert. The unique constraint decides the winner; the loser returns the
    # winner's row instead of surfacing a 500.
    try:
        async with db.begin_nested():
            db.add(row)
            await db.flush()
    except IntegrityError:
        existing = await _find_existing(db, item.id, fingerprint)
        if existing is None:
            raise
        return existing, False
    await db.refresh(row)
    return row, True


async def _may_administer_evidence(
    db: AsyncSession, user: User, project_id: uuid.UUID | None
) -> bool:
    """Deletion guard: work_items.edit AND project settings.administer."""
    if user.role == UserRole.admin.value:
        return True
    if project_id is None:
        return False
    try:
        await ensure_project_permission(
            db, user, project_id, PermissionResource.work_items, PermissionAction.edit
        )
        await ensure_project_permission(
            db, user, project_id, PermissionResource.settings, PermissionAction.administer
        )
    except HTTPException:
        return False
    return True


async def delete_acceptance_evidence(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    work_item_id: uuid.UUID,
    evidence_id: uuid.UUID,
) -> None:
    """Delete one row: its author, or an editor who also administers settings."""
    item = await get_visible_work_item(db, principal, work_item_id)
    # Deleting human evidence is a human write on the work item (§4.3): the
    # author needs the same edit permission a save needs, and automation is
    # refused even when it happens to hold edit.
    if principal.user.user_kind != UserKind.human.value:
        raise HTTPException(status_code=403, detail="自动化身份不能删除人工验收证据")
    await ensure_work_item_access(db, principal, item, PermissionAction.edit)
    row = await db.scalar(
        select(WorkItemAcceptanceEvidence).where(
            WorkItemAcceptanceEvidence.id == evidence_id,
            WorkItemAcceptanceEvidence.work_item_id == item.id,
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="验收证据不存在")
    if row.created_by != principal.user.id and not await _may_administer_evidence(
        db, principal.user, item.project_id
    ):
        raise HTTPException(
            status_code=403, detail="只有作者或项目管理员可以删除该证据"
        )

    removed = {"kind": row.kind, "evidence_id": str(row.id), "fingerprint": row.fingerprint}
    await db.delete(row)
    await db.flush()
    await AuditService.log_work_item_mutation(
        db,
        user_id=principal.user.id,
        action="work_item.acceptance_evidence.remove",
        entity_id=str(item.id),
        entrypoint="acceptance_evidence",
        extra=removed,
    )
    await db.flush()
