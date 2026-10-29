"""Version-bound requirement refinement and decomposition drafts."""

from __future__ import annotations

import hashlib
import json
import uuid

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.drafts.adoption import decide_draft
from app.ai.prompt_versions import REQUIREMENT_DECOMPOSE_VERSION, REQUIREMENT_REFINE_VERSION
from app.ai.drafts.schemas import (
    AcceptanceChecklistReviewUpdate,
    AIDraftCreate,
    AIDraftDecisionRequest,
    DecompositionReviewUpdate,
    RequirementRefinementUpdate,
)
from app.core.permissions import ensure_project_permission
from app.models.ai_draft import AIDraft, AIDraftKind, AIDraftStatus
from app.models.permission import PermissionAction, PermissionResource
from app.models.work_item import WorkItem
from app.work_items.access import WorkItemPrincipal, get_visible_work_item
from app.work_items.commands import (
    create_work_item as create_work_item_command,
    update_work_item as update_work_item_command,
)
from app.work_items.dependencies import create_work_item_link
from app.work_items.schemas import AcceptanceItem, WorkItemCreate, WorkItemUpdate

_REFINEMENT_FIELDS = {
    "title", "description", "acceptance_criteria", "risk",
    "execution_constraints", "clarification_questions",
}


async def _ensure_draft_edit_access(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft: AIDraft,
) -> None:
    principal._ensure_scope_allows_project(draft.project_id)
    await ensure_project_permission(
        db,
        principal.user,
        draft.project_id,
        PermissionResource.work_items,
        PermissionAction.edit,
    )


def _snapshot(item: WorkItem) -> dict:
    return {
        "id": str(item.id),
        "revision": item.revision,
        "title": item.title,
        "description": item.description,
        "type": item.type,
        "priority": item.priority,
        "acceptance_criteria": item.acceptance_criteria,
        "risk": item.risk,
        "execution_constraints": item.execution_constraints,
        "clarification_questions": item.clarification_questions or [],
    }


def _hash_snapshot(snapshot: dict) -> str:
    return hashlib.sha256(json.dumps(
        snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")).hexdigest()


async def ensure_generation_source_current(db, principal, item_id, project_id, source, feature):
    """Recheck trusted state before spending a second content call."""
    from app.ai.features import ensure_ai_feature_enabled
    await ensure_ai_feature_enabled(db, project_id, feature)
    item = await get_visible_work_item(db, principal, item_id, PermissionAction.view)
    await db.refresh(item)
    if item.project_id != project_id or item.revision != source["revision"] or _hash_snapshot(_snapshot(item)) != _hash_snapshot(source):
        raise HTTPException(409, "事项已更新，停止修复并请重新生成")
    await ensure_project_permission(db, principal.user, project_id, PermissionResource.work_items, PermissionAction.create)


async def create_refinement_draft(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    item_id: uuid.UUID,
    *,
    ai_service,
    generation_model: str | None,
) -> AIDraft:
    item = await get_visible_work_item(db, principal, item_id, PermissionAction.view)
    if item.project_id is None:
        raise HTTPException(status_code=422, detail="AI 需求草稿需要项目内事项")
    await ensure_project_permission(
        db, principal.user, item.project_id,
        PermissionResource.work_items, PermissionAction.create,
    )
    source = _snapshot(item)
    source_project_id = item.project_id
    async def before_repair():
        await ensure_generation_source_current(db, principal, item_id, source_project_id, source, "requirement.refine")
    generated = await ai_service.refine_work_item(source, before_repair=before_repair)
    suggestions = generated.get("suggestions")
    if not isinstance(suggestions, dict) or not suggestions:
        raise HTTPException(status_code=502, detail={"code": "ai_invalid_draft_response"})
    invalid = set(suggestions) - _REFINEMENT_FIELDS
    if invalid:
        raise HTTPException(status_code=502, detail={"code": "ai_invalid_draft_response"})
    for field_name, candidate in suggestions.items():
        if not isinstance(candidate, dict) or "value" not in candidate:
            raise HTTPException(status_code=502, detail={"code": "ai_invalid_draft_response"})
        if candidate.get("certainty") not in {"fact", "assumption", "question"}:
            raise HTTPException(status_code=502, detail={"code": "ai_invalid_draft_response"})
        if field_name != "clarification_questions" and candidate["value"] is not None and not isinstance(candidate["value"], str):
            raise HTTPException(status_code=502, detail={"code": "ai_invalid_draft_response"})
    create = AIDraftCreate(
        kind=AIDraftKind.requirement_refinement,
        project_id=item.project_id,
        payload={
            "suggestions": suggestions,
            "clarification_questions": generated.get("clarification_questions", []),
            "original_values": source,
            **({"generation": generated["_generation"]} if "_generation" in generated else {}),
        },
        source_ref=f"work_item:{item.id}",
        source_revision=item.revision,
        source_hash=_hash_snapshot(source),
        generation_mode="llm",
        generation_model=generation_model,
        prompt_version=REQUIREMENT_REFINE_VERSION,
    )
    create.validate_payload()
    draft = AIDraft(
        project_id=create.project_id,
        kind=create.kind.value,
        created_by=principal.user.id,
        payload_schema_version=2 if generated.get("protocol_version") == 2 else 1,
        payload=create.payload,
        source_ref=create.source_ref,
        source_revision=create.source_revision,
        source_hash=create.source_hash,
        generation_mode=create.generation_mode,
        generation_model=create.generation_model,
        prompt_version=create.prompt_version,
    )
    db.add(draft)
    await db.flush()
    return draft


async def update_refinement_draft(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft_id: uuid.UUID,
    request: RequirementRefinementUpdate,
) -> AIDraft:
    draft = await db.get(AIDraft, draft_id)
    if draft is None or draft.kind != AIDraftKind.requirement_refinement.value:
        raise HTTPException(status_code=404, detail="草稿不存在")
    await _ensure_draft_edit_access(db, principal, draft)
    if draft.status != AIDraftStatus.pending.value:
        raise HTTPException(status_code=409, detail="草稿已决策，不能继续编辑")
    if set(request.suggestions) - _REFINEMENT_FIELDS:
        raise HTTPException(status_code=422, detail="草稿包含不支持的字段")
    payload = dict(draft.payload)
    reviewed = {key: value.model_dump(mode="json") for key, value in request.suggestions.items()}
    for key, value in reviewed.items():
        prior = draft.payload.get("suggestions", {}).get(key, {})
        if prior.get("provenance"):
            value["provenance"] = prior["provenance"]
            if value.get("value") != prior.get("value"):
                from app.ai.requirement_generation import invalidate_provenance
                value = invalidate_provenance(value)
                reviewed[key] = value
    payload["suggestions"] = reviewed
    payload["clarification_questions"] = request.clarification_questions
    result = await db.execute(
        update(AIDraft)
        .where(
            AIDraft.id == draft_id,
            AIDraft.kind == AIDraftKind.requirement_refinement.value,
            AIDraft.status == AIDraftStatus.pending.value,
            AIDraft.revision == request.expected_revision,
        )
        .values(payload=payload, revision=AIDraft.revision + 1)
        .returning(AIDraft.id)
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=409, detail="草稿版本已更新，请刷新后重试")
    await db.flush()
    await db.refresh(draft)
    return draft


async def _locked_source(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft: AIDraft,
) -> WorkItem:
    prefix, _, raw_id = (draft.source_ref or "").partition(":")
    if prefix != "work_item":
        raise HTTPException(status_code=409, detail="草稿来源事项无效")
    try:
        item_id = uuid.UUID(raw_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail="草稿来源事项无效") from exc
    item = await get_visible_work_item(db, principal, item_id, PermissionAction.edit)
    await db.execute(select(WorkItem.id).where(WorkItem.id == item_id).with_for_update())
    await db.refresh(item)
    if item.project_id != draft.project_id or item.revision != draft.source_revision:
        raise HTTPException(status_code=409, detail="事项已更新，当前草稿已失效")
    if _hash_snapshot(_snapshot(item)) != draft.source_hash:
        raise HTTPException(status_code=409, detail="事项内容已更新，当前草稿已失效")
    return item


async def adopt_refinement_draft(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft_id: uuid.UUID,
    request: AIDraftDecisionRequest,
) -> dict:
    draft = await db.get(AIDraft, draft_id)
    if draft is None or draft.kind != AIDraftKind.requirement_refinement.value:
        raise HTTPException(status_code=404, detail="草稿不存在")
    await _ensure_draft_edit_access(db, principal, draft)

    async def writer(db, principal, draft, decision):
        item = await _locked_source(db, principal, draft)
        suggestions = draft.payload.get("suggestions", {})
        selected = decision.selected_fields
        if not selected or len(selected) != len(set(selected)):
            raise HTTPException(status_code=422, detail="请选择至少一个不同的建议字段")
        if set(selected) - set(suggestions) or set(selected) - _REFINEMENT_FIELDS:
            raise HTTPException(status_code=422, detail="选择了草稿中不存在的字段")
        if any(suggestions[key].get("certainty") == "question" for key in selected if key != "clarification_questions"):
            raise HTTPException(status_code=422, detail="待确认问题不能作为已确认字段采纳")
        values = {key: suggestions[key].get("value") for key in selected}
        if "clarification_questions" in values:
            questions = values["clarification_questions"]
            if not isinstance(questions, list):
                raise HTTPException(status_code=422, detail="澄清问题格式无效")
            values["clarification_questions"] = [
                question if isinstance(question, dict) else {
                    "id": uuid.uuid4().hex,
                    "question": str(question),
                    "answer": None,
                    "required": True,
                }
                for question in questions
            ]
        await update_work_item_command(
            db,
            principal,
            item.id,
            WorkItemUpdate(**values, expected_revision=draft.source_revision),
            entrypoint="ai_requirement_refinement",
        )
        return [{"id": str(item.id), "kind": "work_item"}]

    result = await decide_draft(
        db, principal, draft_id, request, formal_writer=writer,
    )
    result["work_item_id"] = (draft.source_ref or "").removeprefix("work_item:")
    return result


def _has_dependency_cycle(items: list[dict]) -> bool:
    graph = {item["id"]: set(item.get("depends_on", [])) for item in items}
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str) -> bool:
        if node in visiting:
            return True
        if node in visited:
            return False
        visiting.add(node)
        if any(visit(child) for child in graph.get(node, ())):
            return True
        visiting.remove(node)
        visited.add(node)
        return False

    return any(visit(node) for node in graph)


def _raw_decomposition_candidates(generated: dict) -> list:
    """The model's item list, bounded to the accepted size."""
    candidates = generated.get("items")
    if not isinstance(candidates, list) or not candidates or len(candidates) > 50:
        raise HTTPException(status_code=502, detail={"code": "ai_invalid_draft_response"})
    return candidates


def _dependencies_invalid(items: list[dict]) -> bool:
    """Reject duplicate ids, self/unknown dependencies, and dependency cycles."""
    ids = [row["id"] for row in items]
    id_set = set(ids)
    if len(id_set) != len(ids):
        return True
    if any(
        dependency == row["id"] or dependency not in id_set
        for row in items
        for dependency in row.get("depends_on", [])
    ):
        return True
    return _has_dependency_cycle(items)


async def _decomposition_payload(
    db: AsyncSession,
    generated: dict,
    mode: str,
    item: WorkItem,
    project_id: uuid.UUID,
) -> tuple[list[dict], AIDraftKind, str]:
    """Validate the model output and build the payload items for the mode."""
    candidates = _raw_decomposition_candidates(generated)
    if mode == "children":
        return (
            await _validated_child_items(db, candidates, item, project_id),
            AIDraftKind.work_item_decomposition,
            REQUIREMENT_DECOMPOSE_VERSION,
        )
    if mode == "acceptance":
        return (
            _acceptance_payload_items(candidates),
            AIDraftKind.work_item_decomposition,
            "requirement.acceptance-items.v1",
        )
    raise HTTPException(status_code=422, detail="未知草稿类型")


async def _validated_child_items(
    db: AsyncSession,
    candidates: list,
    item: WorkItem,
    project_id: uuid.UUID,
) -> list[dict]:
    """Normalize, dependency-check, review-parse and hierarchy-check children."""
    normalized: list[dict] = []
    for index, candidate in enumerate(candidates):
        if not isinstance(candidate, dict):
            raise HTTPException(status_code=502, detail={"code": "ai_invalid_draft_response"})
        normalized.append({**candidate, "id": str(candidate.get("id") or f"item-{index + 1}")})
    if _dependencies_invalid(normalized):
        raise HTTPException(status_code=502, detail={"code": "ai_invalid_draft_dependencies"})
    provenance_by_id = {row["id"]: row.get("provenance") for row in normalized}
    try:
        reviewed = [
            DecompositionReviewUpdate.model_validate({
                "expected_revision": 1,
                "items": normalized,
            }).items
        ][0]
    except Exception as exc:
        raise HTTPException(status_code=502, detail={"code": "ai_invalid_draft_response"}) from exc
    from app.work_items.hierarchy import validate_type_hierarchy

    for row in reviewed:
        try:
            await validate_type_hierarchy(
                db,
                item_type=row.type.value,
                parent_id=item.id,
                project_id=project_id,
            )
        except HTTPException as exc:
            raise HTTPException(
                status_code=502,
                detail={"code": "ai_invalid_draft_hierarchy"},
            ) from exc
    return [
        {
            **row.model_dump(mode="json"),
            **(
                {"provenance": provenance_by_id[row.id]}
                if provenance_by_id.get(row.id)
                else {}
            ),
        }
        for row in reviewed
    ]


def _acceptance_payload_items(candidates: list) -> list[dict]:
    """Normalize the model's acceptance criteria into review payload items."""
    payload_items: list[dict] = []
    for index, candidate in enumerate(candidates):
        if (
            not isinstance(candidate, dict)
            or not isinstance(candidate.get("text"), str)
            or not candidate["text"].strip()
        ):
            raise HTTPException(status_code=502, detail={"code": "ai_invalid_draft_response"})
        payload_items.append({
            "id": str(candidate.get("id") or f"criterion-{index + 1}"),
            "text": candidate["text"].strip(),
        })
    if len({row["id"] for row in payload_items}) != len(payload_items):
        raise HTTPException(status_code=502, detail={"code": "ai_invalid_draft_response"})
    return payload_items


async def create_decomposition_draft(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    item_id: uuid.UUID,
    *,
    ai_service,
    generation_model: str | None,
    mode: str,
) -> AIDraft:
    item = await get_visible_work_item(db, principal, item_id, PermissionAction.view)
    if item.project_id is None:
        raise HTTPException(status_code=422, detail="AI 子项草稿需要项目内事项")
    project_id = item.project_id
    await ensure_project_permission(
        db, principal.user, item.project_id,
        PermissionResource.work_items, PermissionAction.create,
    )
    if mode == "children" and item.type == "subtask":
        raise HTTPException(status_code=422, detail="subtask 不能继续拆分层级")
    source = _snapshot(item)
    async def before_repair():
        await ensure_generation_source_current(db, principal, item_id, project_id, source, "requirement.decompose")
    generated = await ai_service.decompose_work_item(source, mode=mode, before_repair=before_repair)
    payload_items, kind, prompt_version = await _decomposition_payload(
        db, generated, mode, item, project_id
    )
    create = AIDraftCreate(
        kind=kind,
        project_id=project_id,
        payload={
            "mode": mode,
            "items": payload_items,
            "clarification_questions": generated.get("clarification_questions", []),
            "assumptions": generated.get("assumptions", []),
            **({"generation": generated["_generation"]} if "_generation" in generated else {}),
        },
        source_ref=f"work_item:{item.id}",
        source_revision=item.revision,
        source_hash=_hash_snapshot(source),
        generation_mode="llm",
        generation_model=generation_model,
        prompt_version=prompt_version,
    )
    create.validate_payload()
    draft = AIDraft(
        project_id=create.project_id,
        kind=create.kind.value,
        created_by=principal.user.id,
        payload_schema_version=2 if generated.get("protocol_version") == 2 else 1,
        payload=create.payload,
        source_ref=create.source_ref,
        source_revision=create.source_revision,
        source_hash=create.source_hash,
        generation_mode=create.generation_mode,
        generation_model=create.generation_model,
        prompt_version=create.prompt_version,
    )
    db.add(draft)
    await db.flush()
    return draft


async def update_decomposition_draft(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft_id: uuid.UUID,
    request: DecompositionReviewUpdate,
) -> AIDraft:
    draft = await db.get(AIDraft, draft_id)
    if draft is None or draft.kind != AIDraftKind.work_item_decomposition.value:
        raise HTTPException(status_code=404, detail="草稿不存在")
    await _ensure_draft_edit_access(db, principal, draft)
    if draft.status != AIDraftStatus.pending.value or draft.payload.get("mode") != "children":
        raise HTTPException(status_code=409, detail="此草稿不能按子项清单编辑")
    items = [item.model_dump(mode="json") for item in request.items]
    _ensure_reviewed_dependencies(items)
    parent = await _reviewed_draft_parent(db, draft)
    await _ensure_reviewed_hierarchy(db, request.items, parent, draft.project_id)
    payload = dict(draft.payload)
    _carry_over_provenance(payload, items)
    payload["items"] = items
    result = await db.execute(
        update(AIDraft)
        .where(
            AIDraft.id == draft_id,
            AIDraft.status == AIDraftStatus.pending.value,
            AIDraft.revision == request.expected_revision,
        )
        .values(payload=payload, revision=AIDraft.revision + 1)
        .returning(AIDraft.id)
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=409, detail="草稿版本已更新，请刷新后重试")
    await db.flush()
    await db.refresh(draft)
    return draft


def _ensure_reviewed_dependencies(items: list[dict]) -> None:
    """Reviewed child dependencies must reference known siblings without cycles."""
    ids = {item["id"] for item in items}
    if len(ids) != len(items) or any(
        dep == item["id"] or dep not in ids
        for item in items for dep in item["depends_on"]
    ) or _has_dependency_cycle(items):
        raise HTTPException(status_code=422, detail="子项依赖必须有效且无环")


async def _reviewed_draft_parent(db: AsyncSession, draft: AIDraft) -> WorkItem:
    """Load the decomposition draft's source item as the reviewed parent."""
    prefix, _, raw_parent_id = (draft.source_ref or "").partition(":")
    try:
        parent_id = uuid.UUID(raw_parent_id) if prefix == "work_item" else None
    except ValueError as exc:
        raise HTTPException(status_code=409, detail="草稿来源事项无效") from exc
    parent = await db.get(WorkItem, parent_id) if parent_id is not None else None
    if parent is None or parent.project_id != draft.project_id:
        raise HTTPException(status_code=409, detail="草稿来源事项无效")
    return parent


async def _ensure_reviewed_hierarchy(
    db: AsyncSession,
    reviewed_items: list,
    parent: WorkItem,
    project_id: uuid.UUID,
) -> None:
    """Every reviewed child type must be a legal direct child of the parent."""
    from app.work_items.hierarchy import validate_type_hierarchy

    for item in reviewed_items:
        try:
            await validate_type_hierarchy(
                db,
                item_type=item.type.value,
                parent_id=parent.id,
                project_id=project_id,
            )
        except HTTPException as exc:
            raise HTTPException(status_code=422, detail="子项类型与父事项层级不兼容") from exc


def _carry_over_provenance(payload: dict, items: list[dict]) -> None:
    """Keep prior provenance, invalidating it when the reviewed text changed."""
    for reviewed in items:
        prior = next((row for row in payload["items"] if row["id"] == reviewed["id"]), {})
        if not prior.get("provenance"):
            continue
        reviewed["provenance"] = prior["provenance"]
        if any(
            reviewed.get(field) != prior.get(field)
            for field in ("title", "description", "acceptance_criteria")
        ):
            from app.ai.requirement_generation import invalidate_provenance

            reviewed.update(invalidate_provenance(reviewed))


async def update_acceptance_draft(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft_id: uuid.UUID,
    request: AcceptanceChecklistReviewUpdate,
) -> AIDraft:
    draft = await db.get(AIDraft, draft_id)
    if draft is None or draft.kind != AIDraftKind.work_item_decomposition.value:
        raise HTTPException(status_code=404, detail="草稿不存在")
    await _ensure_draft_edit_access(db, principal, draft)
    if draft.status != AIDraftStatus.pending.value or draft.payload.get("mode") != "acceptance":
        raise HTTPException(status_code=409, detail="此草稿不是验收清单")
    items = [item.model_dump() for item in request.items]
    payload = dict(draft.payload)
    payload["items"] = items
    result = await db.execute(
        update(AIDraft)
        .where(AIDraft.id == draft_id, AIDraft.status == AIDraftStatus.pending.value,
               AIDraft.revision == request.expected_revision)
        .values(payload=payload, revision=AIDraft.revision + 1)
        .returning(AIDraft.id)
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=409, detail="草稿版本已更新，请刷新后重试")
    await db.flush()
    await db.refresh(draft)
    return draft


async def adopt_decomposition_draft(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft_id: uuid.UUID,
    request: AIDraftDecisionRequest,
) -> dict:
    draft = await db.get(AIDraft, draft_id)
    if draft is None or draft.kind != AIDraftKind.work_item_decomposition.value:
        raise HTTPException(status_code=404, detail="草稿不存在")
    await _ensure_draft_edit_access(db, principal, draft)
    return await decide_draft(
        db, principal, draft_id, request, formal_writer=_decomposition_formal_writer
    )


async def _decomposition_formal_writer(
    db: AsyncSession, principal: WorkItemPrincipal, draft: AIDraft, decision
) -> list[dict]:
    """Adopt either the reviewed acceptance checklist or the reviewed children."""
    parent = await _locked_source(db, principal, draft)
    if parent.project_id is None:
        raise HTTPException(status_code=409, detail="父事项已不属于项目")
    items = draft.payload.get("items", [])
    selected = decision.selected_fields
    item_map = {item["id"]: item for item in items}
    if not selected or len(selected) != len(set(selected)) or set(selected) - item_map.keys():
        raise HTTPException(status_code=422, detail="请选择草稿中的子项或验收条件")
    if draft.payload.get("mode") == "acceptance":
        return await _adopt_acceptance_checklist(db, principal, draft, parent, items, selected)
    return await _adopt_selected_children(db, principal, parent, item_map, selected)


async def _adopt_acceptance_checklist(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft: AIDraft,
    parent: WorkItem,
    items: list,
    selected: list[str],
) -> list[dict]:
    """Write the reviewed acceptance checklist onto the parent item."""
    checklist = [item for item in items if item["id"] in set(selected)]
    await update_work_item_command(
        db, principal, parent.id,
        WorkItemUpdate(
            acceptance_items=checklist,
            expected_revision=draft.source_revision,
        ),
        entrypoint="ai_acceptance_draft",
    )
    return [{"id": str(parent.id), "kind": "work_item"}]


async def _adopt_selected_children(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    parent: WorkItem,
    item_map: dict[str, dict],
    selected: list[str],
) -> list[dict]:
    """Create the reviewed children, then link their reviewed dependencies."""
    selected_items = [item_map[item_id] for item_id in selected]
    for item in selected_items:
        if any(dependency not in set(selected) for dependency in item.get("depends_on", [])):
            raise HTTPException(status_code=422, detail="所选子项缺少其依赖子项")
    created: dict[str, WorkItem] = {}
    for item in selected_items:
        created[item["id"]] = await _create_reviewed_child(db, principal, parent, item)
    for item in selected_items:
        for dependency in item.get("depends_on", []):
            await create_work_item_link(
                db,
                created[dependency],
                created[item["id"]],
                "blocks",
            )
    return [{"id": str(child.id), "kind": "work_item"} for child in created.values()]


async def _create_reviewed_child(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    parent: WorkItem,
    item: dict,
) -> WorkItem:
    """Create one reviewed child item under the locked parent."""
    criteria = item.get("acceptance_criteria", [])
    return await create_work_item_command(
        db,
        principal,
        WorkItemCreate(
            project_id=parent.project_id,
            parent_id=parent.id,
            title=item["title"],
            description=item.get("description"),
            type=item["type"],
            story_points=item.get("story_points"),
            source_summary=item.get("estimate_basis"),
            acceptance_criteria="\n".join(criteria) if criteria else None,
            acceptance_items=[AcceptanceItem(text=text) for text in criteria] if criteria else None,
        ),
        entrypoint="ai_decomposition_draft",
    )
