"""Governed, versioned commands for executable work-item specifications."""

from __future__ import annotations

import hashlib
import json
import uuid

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit_logs.service import AuditService
from app.models.executable_spec import ExecutableSpec
from app.models.permission import PermissionAction
from app.models.user import UserKind
from app.models.work_item import WorkItem
from app.models.work_item_spec_operation import WorkItemSpecOperation
from app.work_items.access import WorkItemPrincipal, get_visible_work_item
from app.work_items.specs import (
    ExecutableSpecCreate,
    ExecutableSpecResponse,
    ExecutableSpecSetReplaceRequest,
    ExecutableSpecSetResponse,
    ManualSpecVerificationRequest,
    build_spec,
    executable_spec_set_hash,
    list_specs_for_work_item,
    replace_specs_for_work_item,
    verify_spec,
)
from app.work_items.status import WorkItemStatusConflict


class SpecMutationConflict(RuntimeError):
    """The operation key or expected versions no longer match the request."""


def _canonical_hash(value: dict) -> str:
    serialized = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _response(
    item: WorkItem, specs: list[ExecutableSpec], operation_id: str | None = None
) -> ExecutableSpecSetResponse:
    return ExecutableSpecSetResponse(
        work_item_id=item.id,
        work_item_revision=item.revision,
        rule_set_hash=executable_spec_set_hash(specs),
        legacy_acceptance_criteria=item.acceptance_criteria,
        specs=[
            ExecutableSpecResponse.model_validate(spec)
            for spec in sorted(specs, key=lambda spec: str(spec.rule_id))
        ],
        operation_id=operation_id,
    )


async def read_executable_specs(
    db: AsyncSession, principal: WorkItemPrincipal, work_item_id: uuid.UUID
) -> ExecutableSpecSetResponse:
    item = await get_visible_work_item(db, principal, work_item_id)
    specs = await list_specs_for_work_item(db, item.id)
    return _response(item, specs)


async def _lock_work_item(db: AsyncSession, item: WorkItem) -> None:
    locked_id = (
        await db.execute(
            select(WorkItem.id).where(WorkItem.id == item.id).with_for_update()
        )
    ).scalar_one_or_none()
    if locked_id is None:
        raise HTTPException(status_code=404, detail="事项不存在")
    await db.refresh(item)


async def _operation_replay(
    db: AsyncSession,
    *,
    work_item_id: uuid.UUID,
    operation_id: str,
    request_hash: str,
) -> ExecutableSpecSetResponse | None:
    receipt = (
        await db.execute(
            select(WorkItemSpecOperation).where(
                WorkItemSpecOperation.work_item_id == work_item_id,
                WorkItemSpecOperation.operation_id == operation_id,
            )
        )
    ).scalar_one_or_none()
    if receipt is None:
        return None
    if receipt.request_hash != request_hash:
        raise SpecMutationConflict("operation_id 已用于不同请求")
    return ExecutableSpecSetResponse.model_validate(receipt.response_payload)


async def _store_operation(
    db: AsyncSession,
    *,
    work_item_id: uuid.UUID,
    operation_id: str,
    request_hash: str,
    response: ExecutableSpecSetResponse,
) -> ExecutableSpecSetResponse:
    db.add(
        WorkItemSpecOperation(
            work_item_id=work_item_id,
            operation_id=operation_id,
            request_hash=request_hash,
            response_payload=response.model_dump(mode="json"),
        )
    )
    await db.flush()
    return response


async def _advance_revision(
    db: AsyncSession, *, item: WorkItem, expected_revision: int
) -> int:
    result = await db.execute(
        update(WorkItem)
        .where(WorkItem.id == item.id, WorkItem.revision == expected_revision)
        .values(revision=WorkItem.revision + 1)
        .returning(WorkItem.revision)
    )
    next_revision = result.scalar_one_or_none()
    if next_revision is None:
        raise WorkItemStatusConflict(item.id)
    item.revision = next_revision
    return next_revision


def _normalized_specs(specs: list[ExecutableSpecCreate], work_item_id: uuid.UUID):
    normalized: list[ExecutableSpecCreate] = []
    seen: set[uuid.UUID] = set()
    candidates: list[ExecutableSpec] = []
    for spec in specs:
        stable_id = spec.rule_id or uuid.uuid4()
        if stable_id in seen:
            raise ValueError("同一规则集不能重复使用 rule_id")
        seen.add(stable_id)
        current = spec.model_copy(update={"rule_id": stable_id})
        normalized.append(current)
        candidates.append(build_spec(work_item_id, current))
    return normalized, candidates


def _same_rule_content(
    current: list[ExecutableSpec], proposed: list[ExecutableSpec]
) -> bool:
    if len(current) != len(proposed) or any(spec.content_hash is None for spec in current):
        return False
    current_by_id = {spec.rule_id: spec.content_hash for spec in current}
    proposed_by_id = {spec.rule_id: spec.content_hash for spec in proposed}
    return current_by_id == proposed_by_id


async def replace_executable_specs(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    work_item_id: uuid.UUID,
    request: ExecutableSpecSetReplaceRequest,
    *,
    entrypoint: str,
) -> ExecutableSpecSetResponse:
    item = await get_visible_work_item(
        db, principal, work_item_id, PermissionAction.edit
    )
    request_hash = _canonical_hash({
        "action": "replace",
        **request.model_dump(mode="json", exclude={"operation_id"}),
    })
    await _lock_work_item(db, item)

    replay = await _operation_replay(
        db,
        work_item_id=item.id,
        operation_id=request.operation_id,
        request_hash=request_hash,
    )
    if replay is not None:
        return replay

    current = await list_specs_for_work_item(db, item.id)
    if (
        item.revision != request.expected_work_item_revision
        or executable_spec_set_hash(current) != request.expected_rule_set_hash
    ):
        raise WorkItemStatusConflict(item.id)

    normalized, candidates = _normalized_specs(request.specs, item.id)
    if _same_rule_content(current, candidates):
        return await _store_operation(
            db,
            work_item_id=item.id,
            operation_id=request.operation_id,
            request_hash=request_hash,
            response=_response(item, current, request.operation_id),
        )

    before_revision = item.revision
    await _advance_revision(
        db, item=item, expected_revision=request.expected_work_item_revision
    )
    updated = await replace_specs_for_work_item(db, item.id, normalized)
    after = _response(item, updated, request.operation_id)
    await AuditService.log_work_item_mutation(
        db,
        user_id=principal.user.id,
        action="work_item.specs_replace",
        entity_id=str(item.id),
        entrypoint=entrypoint,
        from_status=item.status,
        to_status=item.status,
        before_revision=before_revision,
        after_revision=item.revision,
        changed_fields=["executable_specs"],
        extra={
            "operation_id": request.operation_id,
            "rule_set_hash": after.rule_set_hash,
            "rule_count": len(updated),
        },
        actor_type=principal.user.actor_type,
    )
    return await _store_operation(
        db,
        work_item_id=item.id,
        operation_id=request.operation_id,
        request_hash=request_hash,
        response=after,
    )


async def confirm_manual_spec(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    work_item_id: uuid.UUID,
    rule_id: uuid.UUID,
    request: ManualSpecVerificationRequest,
    *,
    entrypoint: str,
) -> ExecutableSpecSetResponse:
    item = await get_visible_work_item(
        db, principal, work_item_id, PermissionAction.edit
    )
    if principal.user.user_kind != UserKind.human.value:
        raise HTTPException(status_code=403, detail="自动化身份不能提交人工规约确认")
    request_hash = _canonical_hash({
        "action": "manual_verification",
        "rule_id": str(rule_id),
        **request.model_dump(mode="json", exclude={"operation_id"}),
    })
    await _lock_work_item(db, item)

    replay = await _operation_replay(
        db,
        work_item_id=item.id,
        operation_id=request.operation_id,
        request_hash=request_hash,
    )
    if replay is not None:
        return replay

    current = await list_specs_for_work_item(db, item.id)
    if (
        item.revision != request.expected_work_item_revision
        or executable_spec_set_hash(current) != request.expected_rule_set_hash
    ):
        raise WorkItemStatusConflict(item.id)
    spec = next((candidate for candidate in current if candidate.rule_id == rule_id), None)
    if spec is None:
        raise HTTPException(status_code=404, detail="规约规则不存在")
    if spec.verification_method != "manual":
        raise HTTPException(
            status_code=422,
            detail="自动规约必须由绑定规则版本的执行回执验证",
        )
    if not spec.content_hash:
        raise HTTPException(status_code=422, detail="旧版规约须先重新版本化")

    before_revision = item.revision
    await _advance_revision(
        db, item=item, expected_revision=request.expected_work_item_revision
    )
    verified = await verify_spec(db, spec.id, passed=request.passed)
    if verified is None:
        raise HTTPException(status_code=404, detail="规约规则不存在")
    after = _response(item, current, request.operation_id)
    await AuditService.log_work_item_mutation(
        db,
        user_id=principal.user.id,
        action="work_item.spec.manual_verification",
        entity_id=str(item.id),
        entrypoint=entrypoint,
        from_status=item.status,
        to_status=item.status,
        before_revision=before_revision,
        after_revision=item.revision,
        changed_fields=[f"executable_specs.{rule_id}.status"],
        extra={
            "operation_id": request.operation_id,
            "rule_id": str(rule_id),
            "rule_version": verified.rule_version,
            "passed": request.passed,
            "rule_set_hash": after.rule_set_hash,
        },
        actor_type=principal.user.actor_type,
    )
    return await _store_operation(
        db,
        work_item_id=item.id,
        operation_id=request.operation_id,
        request_hash=request_hash,
        response=after,
    )
