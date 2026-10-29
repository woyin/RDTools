"""Typed intake draft: persisted PO review + governed adoption (D09/I03).

The old preview was ephemeral — adoption re-ran the model and could silently
diverge from what the user reviewed. Now the preview persists as a typed
AIDraft (kind=intake) carrying the raw text and the candidate fields;
adoption creates the formal WorkItem + IntakeSource through the governed
create use case in one transaction, WITHOUT calling the model again.
"""

from __future__ import annotations

import uuid
import hashlib
import json

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.drafts.adoption import decide_draft
from app.ai.drafts.schemas import (
    AIDraftCreate,
    AIDraftDecisionRequest,
    IntakeDraftReviewUpdate,
)
from app.core.permissions import ensure_project_permission
from app.audit_logs.service import AuditService
from app.models.ai_draft import AIDraft, AIDraftKind, AIDraftStatus
from app.models.project import Project
from app.models.component import Component, WorkItemComponent
from app.models.permission import PermissionAction, PermissionResource
from app.models.work_item import WorkItem, IntakeSource
from app.work_items.access import WorkItemPrincipal, get_visible_work_item
from app.work_items.commands import (
    create_work_item as create_work_item_command,
    update_work_item as update_work_item_command,
)
from app.work_items.schemas import WorkItemCreate, WorkItemUpdate
from app.work_items.specs import (
    ExecutableSpec,
    ExecutableSpecCreate,
    ExecutableSpecSetReplaceRequest,
    list_specs_for_work_item,
)
from app.work_items.spec_commands import read_executable_specs, replace_executable_specs


async def create_intake_draft(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    *,
    project_id: uuid.UUID,
    raw_text: str,
    suggestion: dict,
    source_type: str = "manual",
    source_url: str | None = None,
    source_reference: str | None = None,
    ai_generation_mode: str | None = None,
    ai_generation_model: str | None = None,
    po_draft: dict | None = None,
    source_work_item: WorkItem | None = None,
    draft_id: uuid.UUID | None = None,
    prompt_version: str = "po-agent-v2",
) -> AIDraft:
    """Persist the model-generated preview as a typed review draft.

    The raw text and provenance are stored INSIDE the draft: regeneration
    can never lose the original wording, and adoption uses exactly this
    explicitly reviewed version (no model call during edit or adoption).
    """
    po = po_draft or {}
    source_digest = None
    source_ref = None
    source_revision = None
    if source_work_item is not None:
        source_ref = f"work_item:{source_work_item.id}"
        source_revision = source_work_item.revision
        source_digest = hashlib.sha256(json.dumps(
            {
                "title": source_work_item.title,
                "description": source_work_item.description,
                "acceptance_criteria": source_work_item.acceptance_criteria,
                "revision": source_work_item.revision,
            },
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")).hexdigest()
    else:
        source_digest = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
        source_ref = f"intake_text:{source_digest}"
    proposals = []
    allowed_assertions = {
        "unit_test", "api_contract", "regex_output", "manual_observation"
    }
    for proposal in po.get("executable_specs", []):
        assertion_type = proposal.get("assertion_type", "manual_observation")
        if assertion_type not in allowed_assertions:
            assertion_type = "manual_observation"
        proposals.append({
            "rule_id": str(proposal.get("rule_id") or uuid.uuid4()),
            "given_clause": str(proposal.get("given_clause") or ""),
            "when_clause": str(proposal.get("when_clause") or ""),
            "then_clause": str(proposal.get("then_clause") or "待审阅的验收条件"),
            "assertion_type": assertion_type,
            "assertion_payload": proposal.get("assertion_payload"),
            "auto_verifiable": False,
            "verification_method": "manual",
            "origin": proposal.get("origin", po.get("mode", "llm")),
        })
    questions = [
        {
            "id": str(uuid.uuid4()),
            "question": str(question),
            "answer": None,
            "required": True,
        }
        for question in po.get("clarification_questions", [])
    ]
    payload = {
        "title": suggestion.get("title") or next(
            (line.strip()[:200] for line in raw_text.splitlines() if line.strip()),
            "未整理事项",
        ),
        "description": suggestion.get("description") or raw_text,
        "type": suggestion.get("type") or "task",
        "priority": suggestion.get("priority") or "medium",
        "acceptance_criteria": suggestion.get("acceptance_criteria"),
        "raw_text": raw_text,
        "source": {
            "type": source_type,
            "url": source_url,
            "reference": source_reference,
        },
        "degraded": False,
        "intent_summary": po.get("intent_summary") or suggestion.get("description") or raw_text,
        "clarification_questions": questions,
        "scope": [str(item) for item in po.get("scope", [])],
        "non_goals": [str(item) for item in po.get("non_goals", [])],
        "executable_specs": proposals,
        "source_rules": po.get("source_rules", []),
        "edge_cases": [str(item) for item in po.get("edge_cases", [])],
        "po_mode": po.get("mode", "llm"),
        "reviewed_revision": None,
        "labels": [str(item) for item in suggestion.get("labels", [])],
        "parent_id": suggestion.get("parent_id"),
        "owner_id": None,
        "component_ids": [],
        "component_suggestions": [str(item) for item in suggestion.get("component_suggestions", [])],
        "parent_suggestion": suggestion.get("parent_suggestion"),
        "suggestion_reason": suggestion.get("reason"),
        **({"provenance": suggestion["provenance"]} if "provenance" in suggestion else {}),
    }
    create = AIDraftCreate(
        kind=AIDraftKind.intake,
        project_id=project_id,
        payload=payload,
        source_ref=source_ref,
        source_revision=source_revision,
        source_hash=source_digest,
        generation_mode=ai_generation_mode,
        generation_model=ai_generation_model,
        prompt_version=prompt_version,
    )
    create.validate_payload()

    draft = AIDraft(
        id=draft_id or uuid.uuid4(),
        project_id=project_id,
        kind=AIDraftKind.intake.value,
        created_by=principal.user.id,
        payload_schema_version=2,
        payload=create.payload,
        source_ref=create.source_ref,
        source_revision=create.source_revision,
        source_hash=create.source_hash,
        generation_mode=ai_generation_mode,
        generation_model=ai_generation_model,
        prompt_version=create.prompt_version,
    )
    db.add(draft)
    await db.flush()
    return draft


async def update_intake_draft(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft_id: uuid.UUID,
    request: IntakeDraftReviewUpdate,
) -> AIDraft:
    """Persist a complete, explicitly reviewed draft snapshot with CAS."""
    draft = await get_intake_draft(db, principal, draft_id)
    await ensure_project_permission(
        db,
        principal.user,
        draft.project_id,
        PermissionResource.work_items,
        PermissionAction.edit,
    )
    if draft.status != AIDraftStatus.pending.value:
        raise HTTPException(status_code=409, detail="草稿已决策，不能继续编辑")

    payload = dict(draft.payload)
    review = request.model_dump(mode="json", exclude={"expected_revision"})
    prior_origins = {
        str(rule.get("rule_id")): rule.get("origin", "llm")
        for rule in payload.get("executable_specs", [])
    }
    seen_rule_ids: set[str] = set()
    proposals = []
    for rule in review["executable_specs"]:
        rule_id = str(rule.get("rule_id") or uuid.uuid4())
        if rule_id in seen_rule_ids:
            raise HTTPException(status_code=422, detail="规则列表不能重复使用 rule_id")
        seen_rule_ids.add(rule_id)
        proposal = dict(rule)
        proposal["rule_id"] = rule_id
        proposal["origin"] = prior_origins.get(rule_id, "human")
        # A proposal is never executable evidence. Verification is manual until
        # a trusted, version-bound execution receipt is recorded later.
        proposal["verification_method"] = "manual"
        proposal["auto_verifiable"] = False
        proposals.append(proposal)
    review["executable_specs"] = proposals
    if any(review.get(key) != payload.get(key) for key in ("title", "description", "acceptance_criteria")):
        from app.ai.requirement_generation import invalidate_provenance
        payload = invalidate_provenance(payload)
    payload.update(review)
    next_revision = request.expected_revision + 1
    payload["reviewed_revision"] = next_revision

    result = await db.execute(
        update(AIDraft)
        .where(
            AIDraft.id == draft_id,
            AIDraft.kind == AIDraftKind.intake.value,
            AIDraft.status == AIDraftStatus.pending.value,
            AIDraft.revision == request.expected_revision,
        )
        .values(
            payload=payload,
            payload_schema_version=2,
            revision=AIDraft.revision + 1,
        )
        .returning(AIDraft.id)
    )
    if result.scalar_one_or_none() is None:
        current = await db.get(AIDraft, draft_id)
        if current is None or current.kind != AIDraftKind.intake.value:
            raise HTTPException(status_code=404, detail="草稿不存在")
        if current.status != AIDraftStatus.pending.value:
            raise HTTPException(status_code=409, detail="草稿已决策，不能继续编辑")
        raise HTTPException(status_code=409, detail="草稿版本已更新，请刷新后重试")
    await db.flush()
    await db.refresh(draft)
    await AuditService.log_work_item_mutation(
        db,
        user_id=principal.user.id,
        action="ai_draft.review_update",
        entity_id=str(draft.id),
        entrypoint="intake_draft_review",
        from_status=draft.status,
        to_status=draft.status,
        before_revision=request.expected_revision,
        after_revision=draft.revision,
        changed_fields=["reviewed_payload"],
        extra={
            "kind": draft.kind,
            "source_revision": draft.source_revision,
            "reviewed_revision": draft.payload.get("reviewed_revision"),
        },
        actor_type=principal.user.actor_type,
    )
    return draft


async def list_intake_drafts(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    *,
    project_id: uuid.UUID | None = None,
    pending_only: bool = True,
    limit: int = 50,
) -> list[AIDraft]:
    """Pending intake drafts the caller can resume reviewing."""
    from sqlalchemy import or_, select

    from app.models.team import ProjectMember
    from app.models.user import UserRole

    user = principal.user
    conditions = [AIDraft.kind == AIDraftKind.intake.value]
    if pending_only:
        conditions.append(AIDraft.status == AIDraftStatus.pending.value)
    if project_id is not None:
        conditions.append(AIDraft.project_id == project_id)
    if user.role != UserRole.admin.value:
        member_of = select(ProjectMember.project_id).where(
            ProjectMember.user_id == user.id
        )
        owned = select(Project.id).where(Project.owner_id == user.id)
        conditions.append(
            or_(AIDraft.project_id.in_(member_of), AIDraft.project_id.in_(owned))
        )
    if principal.scopes.restricts_projects():
        conditions.append(AIDraft.project_id.in_(principal.scopes.projects))
    stmt = (
        select(AIDraft)
        .where(*conditions)
        .order_by(AIDraft.created_at.desc())
        .limit(limit)
    )
    return list((await db.execute(stmt)).scalars().all())


async def get_intake_draft(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft_id: uuid.UUID,
) -> AIDraft:
    draft = await db.get(AIDraft, draft_id)
    if draft is None or draft.kind != AIDraftKind.intake.value:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="草稿不存在")
    if principal.scopes.restricts_projects() and str(draft.project_id) not in (
        principal.scopes.projects
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="草稿不存在")
    from app.core.permissions import ensure_project_permission
    from app.models.permission import PermissionAction, PermissionResource

    await ensure_project_permission(
        db, principal.user, draft.project_id,
        PermissionResource.work_items, PermissionAction.view,
    )
    return draft


async def _locked_intake_source(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft: AIDraft,
) -> WorkItem | None:
    """Lock and re-validate the draft's source item, if the draft has one."""
    if not (draft.source_ref and draft.source_ref.startswith("work_item:")):
        return None
    try:
        source_item_id = uuid.UUID(draft.source_ref.removeprefix("work_item:"))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail="草稿来源事项无效") from exc
    source_item = await get_visible_work_item(
        db, principal, source_item_id, PermissionAction.edit
    )
    await db.execute(
        select(WorkItem.id)
        .where(WorkItem.id == source_item_id)
        .with_for_update()
    )
    await db.refresh(source_item)
    if source_item.project_id != draft.project_id:
        raise HTTPException(status_code=404, detail="草稿来源事项不存在")
    if source_item.revision != draft.source_revision:
        raise HTTPException(status_code=409, detail="来源事项已更新，需重新生成或审阅草稿")
    return source_item


async def _write_intake_work_item(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft: AIDraft,
    payload: dict,
    constraints: str | None,
    *,
    source_item: WorkItem | None,
) -> WorkItem:
    """Update the source item, or create a new one, from the reviewed payload."""
    if source_item is not None:
        return await update_work_item_command(
            db,
            principal,
            source_item.id,
            WorkItemUpdate(
                title=payload["title"],
                description=payload.get("description"),
                type=payload.get("type", "task"),
                priority=payload.get("priority", "medium"),
                acceptance_criteria=payload.get("acceptance_criteria"),
                execution_constraints=constraints,
                clarification_questions=payload.get("clarification_questions", []),
                expected_revision=draft.source_revision,
            ),
            entrypoint="intake_draft",
        )
    create = WorkItemCreate(
        title=payload["title"],
        description=payload.get("description"),
        type=payload.get("type", "task"),
        priority=payload.get("priority", "medium"),
        acceptance_criteria=payload.get("acceptance_criteria"),
        execution_constraints=constraints,
        clarification_questions=payload.get("clarification_questions", []),
        project_id=draft.project_id,
        parent_id=payload.get("parent_id"),
        owner_id=payload.get("owner_id"),
        labels=payload.get("labels", []),
    )
    work_item = await create_work_item_command(
        db, principal, create, entrypoint="intake_draft"
    )
    await _attach_reviewed_components(db, draft, payload, work_item)
    return work_item


async def _attach_reviewed_components(
    db: AsyncSession,
    draft: AIDraft,
    payload: dict,
    work_item: WorkItem,
) -> None:
    """Attach the reviewed component ids, all of which must belong to the project."""
    component_ids = [uuid.UUID(str(value)) for value in payload.get("component_ids", [])]
    if not component_ids:
        return
    components = list((await db.scalars(
        select(Component).where(
            Component.id.in_(component_ids), Component.project_id == draft.project_id
        )
    )).all())
    if len(components) != len(set(component_ids)):
        raise HTTPException(status_code=422, detail="组件必须属于当前项目")
    db.add_all(
        WorkItemComponent(work_item_id=work_item.id, component_id=component.id)
        for component in components
    )


async def _reviewed_executable_specs(
    db: AsyncSession,
    payload: dict,
    work_item_id: uuid.UUID,
    *,
    source_item: WorkItem | None,
) -> list[ExecutableSpecCreate]:
    """Merge the reviewed rule proposals with the item's existing rules."""
    proposals_by_id = {
        str(proposal["rule_id"]): proposal
        for proposal in payload.get("executable_specs", [])
    }
    proposed_specs: list[ExecutableSpecCreate] = []
    if source_item is not None:
        for current in await list_specs_for_work_item(db, work_item_id):
            proposal = proposals_by_id.pop(str(current.rule_id), None)
            if proposal is None:
                proposed_specs.append(_existing_rule_as_create(current))
                continue
            proposed_specs.append(_proposal_as_rule(proposal))
    proposed_specs.extend(
        _proposal_as_rule(proposal)
        for proposal in proposals_by_id.values()
    )
    return proposed_specs


def _existing_rule_as_create(current: ExecutableSpec) -> ExecutableSpecCreate:
    """Carry an untouched existing rule over into the replace-all write."""
    return ExecutableSpecCreate.model_validate({
        "rule_id": current.rule_id,
        "given_clause": current.given_clause,
        "when_clause": current.when_clause,
        "then_clause": current.then_clause,
        "assertion_type": current.assertion_type,
        "assertion_payload": current.assertion_payload,
        "auto_verifiable": current.auto_verifiable,
        "verification_method": current.verification_method,
    })


async def adopt_intake_draft(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft_id: uuid.UUID,
    request: AIDraftDecisionRequest,
) -> dict:
    """Adopt a reviewed intake draft through the shared decision protocol.

    The formal writer creates or updates the WorkItem and its executable rules
    in the same transaction — with the exact reviewed payload and no model call.
    """
    draft = await db.get(AIDraft, draft_id)
    if draft is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="草稿不存在")
    if draft.kind != AIDraftKind.intake.value:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="不是 Intake 草稿")
    principal._ensure_scope_allows_project(draft.project_id)

    from app.core.permissions import ensure_project_permission
    from app.models.permission import PermissionAction, PermissionResource

    updating_source = bool(
        draft.source_ref and draft.source_ref.startswith("work_item:")
    )
    if draft.project_id is not None:
        await ensure_project_permission(
            db,
            principal.user,
            draft.project_id,
            PermissionResource.work_items,
            PermissionAction.view if updating_source else PermissionAction.create,
        )

    if (
        draft.status == AIDraftStatus.pending.value
        and draft.payload.get("reviewed_revision") != request.expected_revision
    ):
        raise HTTPException(
            status_code=409,
            detail="草稿尚未审阅；请先保存当前版本的审阅结果",
        )

    async def _formal_writer(db, principal, draft, request):
        payload = dict(draft.payload)
        constraints = _review_constraints(payload)
        source_item = await _locked_intake_source(db, principal, draft)
        work_item = await _write_intake_work_item(
            db, principal, draft, payload, constraints, source_item=source_item
        )

        current_set = await read_executable_specs(db, principal, work_item.id)
        proposed_specs = await _reviewed_executable_specs(
            db,
            payload,
            work_item.id,
            source_item=source_item,
        )
        await replace_executable_specs(
            db,
            principal,
            work_item.id,
            ExecutableSpecSetReplaceRequest(
                expected_work_item_revision=current_set.work_item_revision,
                expected_rule_set_hash=current_set.rule_set_hash,
                operation_id=f"intake-{draft.id}-{request.expected_revision}",
                specs=proposed_specs,
            ),
            entrypoint="intake_draft",
        )

        # Provenance travels with the item, same transaction as its brief,
        # executable rules, and the shared adoption receipt.
        source = payload.get("source") or {}
        db.add(IntakeSource(
            work_item=work_item,
            source_type=source.get("type", "manual"),
            raw_text=payload.get("raw_text", ""),
            source_url=source.get("url"),
            source_reference=source.get("reference"),
            created_by_id=principal.user.id,
        ))
        await db.flush()
        return [{"id": str(work_item.id), "kind": "work_item"}]

    outcome = await decide_draft(db, principal, draft_id, request, formal_writer=_formal_writer)

    # Provenance: link the draft to the created work item so the source
    # association stays traceable from either side. Replays return plain
    # id strings — nothing new to link.
    created = outcome.get("created") or []
    if created and isinstance(created[0], dict):
        work_item_id = uuid.UUID(created[0]["id"])
        draft.source_ref = f"work_item:{work_item_id}"
        await db.flush()
        outcome["work_item_id"] = str(work_item_id)
    elif created:
        outcome["work_item_id"] = str(created[0])
    else:
        outcome["work_item_id"] = None
    return outcome


def _review_constraints(payload: dict) -> str | None:
    sections: list[str] = []
    if payload.get("scope"):
        sections.append("范围：\n" + "\n".join(f"- {item}" for item in payload["scope"]))
    if payload.get("non_goals"):
        sections.append("非目标：\n" + "\n".join(f"- {item}" for item in payload["non_goals"]))
    answered = [
        f"- {item['question']} 答：{item.get('answer') or '未回答'}"
        for item in payload.get("clarification_questions", [])
    ]
    if answered:
        sections.append("澄清：\n" + "\n".join(answered))
    return "\n\n".join(sections) or None


def _proposal_as_rule(proposal: dict) -> ExecutableSpecCreate:
    return ExecutableSpecCreate.model_validate({
        "rule_id": proposal["rule_id"],
        "given_clause": proposal.get("given_clause", ""),
        "when_clause": proposal.get("when_clause", ""),
        "then_clause": proposal["then_clause"],
        "assertion_type": proposal.get("assertion_type", "manual_observation"),
        "assertion_payload": proposal.get("assertion_payload"),
        "auto_verifiable": False,
        "verification_method": "manual",
    })
