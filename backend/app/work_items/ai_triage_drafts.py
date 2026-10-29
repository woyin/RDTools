"""Project-scoped, version-bound work item triage drafts."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from typing import Any

from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.drafts.adoption import decide_draft
from app.ai.drafts.schemas import AIDraftCreate, AIDraftDecisionRequest, TriageReviewUpdate
from app.ai.providers.base import call_with_transient_retry
from app.core.permissions import ensure_project_permission
from app.models.ai_draft import AIDraft, AIDraftKind, AIDraftStatus
from app.models.component import Component, WorkItemComponent
from app.models.label import Label
from app.models.permission import PermissionAction, PermissionResource
from app.models.project import Project
from app.models.team import ProjectMember, ProjectTeam, TeamMember
from app.models.user import User, UserKind, UserRole
from app.models.work_item import WorkItem, WorkItemPriority, WorkItemType
from app.work_items.access import WorkItemPrincipal, ensure_work_item_owner, get_visible_work_item
from app.work_items.commands import update_work_item as update_work_item_command
from app.work_items.hierarchy import allowed_direct_child_types
from app.work_items.schemas import WorkItemUpdate

_TRIAGE_KIND = AIDraftKind.work_item_triage.value
_TRIAGE_FIELDS = {"owner_id", "type", "priority", "component_id", "label_ids", "parent_id"}


def _snapshot(item: WorkItem) -> dict:
    return {
        "id": str(item.id),
        "revision": item.revision,
        "title": item.title,
        "description": item.description,
        "type": item.type,
        "priority": item.priority,
        "status": item.status,
        "owner_id": str(item.owner_id) if item.owner_id else None,
        "acceptance_criteria": item.acceptance_criteria,
    }


def _hash_snapshot(snapshot: dict) -> str:
    return hashlib.sha256(json.dumps(
        snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")).hexdigest()


async def _eligible_members(db: AsyncSession, project_id: uuid.UUID) -> list[User]:
    """Load only active human users who currently have project access."""
    project = await db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    member_ids = set((await db.scalars(
        select(ProjectMember.user_id).where(ProjectMember.project_id == project_id)
    )).all())
    team_ids = select(ProjectTeam.team_id).where(ProjectTeam.project_id == project_id)
    member_ids.update((await db.scalars(
        select(TeamMember.user_id).where(TeamMember.team_id.in_(team_ids))
    )).all())
    member_ids.add(project.owner_id)
    admin_ids = (await db.scalars(
        select(User.id).where(User.role == UserRole.admin.value)
    )).all()
    member_ids.update(admin_ids)
    if not member_ids:
        return []
    return list((await db.scalars(
        select(User)
        .where(
            User.id.in_(member_ids),
            User.is_active.is_(True),
            User.user_kind == UserKind.human.value,
        )
        .order_by(User.full_name, User.username, User.id)
    )).all())


async def _triage_candidates(db: AsyncSession, item: WorkItem) -> dict:
    """Project-scoped component/label/parent options the suggestions may pick from."""
    components = list((await db.scalars(
        select(Component)
        .where(Component.project_id == item.project_id)
        .order_by(Component.name, Component.id)
    )).all())
    labels = list((await db.scalars(
        select(Label)
        .where(Label.project_id == item.project_id)
        .order_by(Label.name, Label.id)
    )).all())
    rows = list((await db.scalars(
        select(WorkItem)
        .where(
            WorkItem.project_id == item.project_id,
            WorkItem.id != item.id,
        )
        .order_by(WorkItem.type, WorkItem.number)
        .limit(200)
    )).all())
    parents = [row for row in rows if item.type in allowed_direct_child_types(row.type)][:50]
    return {
        "components": components,
        "labels": labels,
        "parents": parents,
        "options": {
            "components": [{"id": str(row.id), "name": row.name} for row in components],
            "labels": [{"id": str(row.id), "name": row.name} for row in labels],
            "parents": [{"id": str(row.id), "title": row.title, "type": row.type} for row in parents],
        },
    }


async def _request_triage_suggestions(
    ai_service: Any,
    source: dict,
    members: list[User],
    candidates: dict,
) -> dict:
    """Ask the model for triage suggestions over the snapshot and candidates."""
    work_item_text = json.dumps(source, ensure_ascii=False, sort_keys=True)
    team_payload = json.dumps([
        {
            "user_id": str(member.id),
            "name": member.full_name or member.username,
            "role": member.role,
        }
        for member in members
    ], ensure_ascii=False)
    return await call_with_transient_retry(
        lambda: ai_service.suggest_triage(
            work_item_text,
            team_payload,
            json.dumps(candidates["options"]["components"], ensure_ascii=False),
            json.dumps(candidates["options"]["labels"], ensure_ascii=False),
            json.dumps(candidates["options"]["parents"], ensure_ascii=False),
        )
    )


def _normalized_recommendations(generated: dict, members: list[User]) -> list[dict]:
    """Keep known, distinct owners and clamp their scores to 0..100."""
    raw_recommendations = generated.get("recommendations")
    if not isinstance(raw_recommendations, list):
        raise HTTPException(status_code=502, detail={"code": "ai_invalid_triage_response"})

    member_by_id = {str(member.id): member for member in members}
    recommendations: list[dict] = []
    seen: set[str] = set()
    for candidate in raw_recommendations:
        if not isinstance(candidate, dict):
            continue
        user_id = str(candidate.get("user_id", ""))
        member = member_by_id.get(user_id)
        if member is None or user_id in seen:
            continue
        seen.add(user_id)
        recommendations.append({
            "user_id": user_id,
            "name": member.full_name or member.username,
            "score": _normalized_score(candidate.get("score", 0)),
            "reason": str(candidate.get("reason", ""))[:2000],
        })
    return recommendations


def _normalized_score(raw: Any) -> float:
    """Clamp a model score to 0..100; non-finite or invalid values become 0."""
    try:
        score = float(raw)
    except (TypeError, ValueError):
        score = 0
    if not (score == score and abs(score) != float("inf")):
        score = 0
    return min(100.0, max(0.0, score))


def _best_match_id(generated: dict, recommendations: list[dict]) -> str:
    """The model's best owner match, falling back to the top recommendation."""
    best_match = str(generated.get("best_match", ""))
    if best_match in {entry["user_id"] for entry in recommendations}:
        return best_match
    return recommendations[0]["user_id"] if recommendations else ""


def _suggested_enum(generated: dict, key: str, allowed: set[str]) -> str | None:
    """Return a model choice only when it is one of the allowed values."""
    value = generated.get(key)
    return value if value in allowed else None


def _suggested_reference(generated: dict, key: str, allowed_ids: set[str]) -> str | None:
    """Return a model-supplied id only when it names an allowed candidate."""
    value = str(generated.get(key) or "")
    return value if value in allowed_ids else None


def _suggested_label_ids(generated: dict, label_by_id: dict) -> list[str]:
    """Keep only known label ids, in model order and without duplicates."""
    raw_label_ids = generated.get("suggested_label_ids")
    suggested_labels: list[str] = []
    if not isinstance(raw_label_ids, list):
        return suggested_labels
    for raw in raw_label_ids:
        label_id = str(raw or "")
        if label_id in label_by_id and label_id not in suggested_labels:
            suggested_labels.append(label_id)
    return suggested_labels


def _reason_text(generated: dict, key: str) -> str:
    """Model-supplied reason text, truncated to the stored limit."""
    return str(generated.get(key, ""))[:2000]


def _triage_suggestions(generated: dict, recommendations: list[dict], candidates: dict) -> dict:
    """Build the reviewable suggestion map from one model response."""
    best_match = _best_match_id(generated, recommendations)
    label_by_id = {str(row.id): row for row in candidates["labels"]}
    return {
        "owner_id": {
            "value": best_match or None,
            "reason": next((row["reason"] for row in recommendations if row["user_id"] == best_match), ""),
        },
        "type": {
            "value": _suggested_enum(
                generated, "suggested_type", {entry.value for entry in WorkItemType}
            ),
            "reason": _reason_text(generated, "type_reason"),
        },
        "priority": {
            "value": _suggested_enum(
                generated, "suggested_priority", {entry.value for entry in WorkItemPriority}
            ),
            "reason": _reason_text(generated, "priority_reason"),
        },
        "component_id": {
            "value": _suggested_reference(
                generated,
                "suggested_component_id",
                {str(row.id) for row in candidates["components"]},
            ),
            "reason": _reason_text(generated, "component_reason"),
        },
        "label_ids": {
            "value": _suggested_label_ids(generated, label_by_id),
            "reason": _reason_text(generated, "label_reason"),
        },
        "parent_id": {
            "value": _suggested_reference(
                generated,
                "suggested_parent_id",
                {str(row.id) for row in candidates["parents"]},
            ),
            "reason": _reason_text(generated, "parent_reason"),
        },
    }


async def create_triage_draft(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    item_id: uuid.UUID,
    *,
    ai_service,
    generation_model: str | None,
) -> AIDraft:
    item = await get_visible_work_item(db, principal, item_id, PermissionAction.edit)
    if item.project_id is None:
        raise HTTPException(status_code=422, detail="事项分诊需要项目内事项")
    await ensure_project_permission(
        db, principal.user, item.project_id,
        PermissionResource.work_items, PermissionAction.edit,
    )

    members = await _eligible_members(db, item.project_id)
    source = _snapshot(item)
    candidates = await _triage_candidates(db, item)
    generated = await _request_triage_suggestions(ai_service, source, members, candidates)
    recommendations = _normalized_recommendations(generated, members)
    suggestions = _triage_suggestions(generated, recommendations, candidates)
    create = AIDraftCreate(
        kind=AIDraftKind.work_item_triage,
        project_id=item.project_id,
        payload={
            "suggestions": suggestions,
            "recommendations": recommendations,
            "options": candidates["options"],
        },
        source_ref=f"work_item:{item.id}",
        source_revision=item.revision,
        source_hash=_hash_snapshot(source),
        generation_mode="llm",
        generation_model=generation_model,
        prompt_version="work-item-triage.v1",
    )
    create.validate_payload()
    draft = AIDraft(
        project_id=create.project_id,
        kind=create.kind.value,
        created_by=principal.user.id,
        payload_schema_version=1,
        payload=create.payload,
        source_ref=create.source_ref,
        source_revision=create.source_revision,
        source_hash=create.source_hash,
        generation_mode=create.generation_mode,
        generation_model=create.generation_model,
        prompt_version="work-item-triage.v2",
    )
    db.add(draft)
    await db.flush()
    return draft


def _prior_reason(suggestions: dict, field: str) -> str:
    """Keep the stored reason for a suggestion that the review replaces."""
    return suggestions.get(field, {}).get("reason", "")


def _apply_owner_review(
    suggestions: dict, request: TriageReviewUpdate, allowed_owner_ids: set
) -> None:
    """Replace the owner suggestion, restricted to recommended project members."""
    if "owner_id" not in request.model_fields_set:
        return
    owner_id = str(request.owner_id) if request.owner_id is not None else None
    if owner_id is not None and owner_id not in allowed_owner_ids:
        raise HTTPException(status_code=422, detail="责任人必须从项目成员建议中选择")
    suggestions["owner_id"] = {
        "value": owner_id,
        "reason": _prior_reason(suggestions, "owner_id"),
    }


def _apply_enum_review(
    suggestions: dict, request: TriageReviewUpdate, field: str
) -> None:
    """Replace an enum suggestion (type or priority) when the review sets it."""
    if field not in request.model_fields_set:
        return
    value = getattr(request, field)
    if value is None:
        return
    suggestions[field] = {
        "value": value.value,
        "reason": _prior_reason(suggestions, field),
    }


def _apply_component_review(
    suggestions: dict, request: TriageReviewUpdate, allowed_component_ids: set
) -> None:
    """Replace the component suggestion, restricted to the draft candidates."""
    if "component_id" not in request.model_fields_set:
        return
    component_id = str(request.component_id) if request.component_id is not None else None
    if not allowed_component_ids:
        raise HTTPException(status_code=422, detail="草稿不含组件候选，无法修改组件建议")
    if component_id is not None and component_id not in allowed_component_ids:
        raise HTTPException(status_code=422, detail="组件必须从项目已有组件中选择")
    suggestions["component_id"] = {
        "value": component_id,
        "reason": _prior_reason(suggestions, "component_id"),
    }


def _apply_label_review(
    suggestions: dict, request: TriageReviewUpdate, allowed_label_ids: set
) -> None:
    """Replace the label suggestions, restricted to the draft candidates."""
    if "label_ids" not in request.model_fields_set:
        return
    if not allowed_label_ids:
        raise HTTPException(status_code=422, detail="草稿不含标签候选，无法修改标签建议")
    label_ids: list[str] = []
    for raw in request.label_ids or []:
        label_id = str(raw)
        if label_id not in allowed_label_ids:
            raise HTTPException(status_code=422, detail="标签必须从项目已有标签中选择")
        if label_id not in label_ids:
            label_ids.append(label_id)
    suggestions["label_ids"] = {
        "value": label_ids,
        "reason": _prior_reason(suggestions, "label_ids"),
    }


def _apply_parent_review(
    suggestions: dict, request: TriageReviewUpdate, allowed_parent_ids: set
) -> None:
    """Replace the parent suggestion, restricted to the draft candidates."""
    if "parent_id" not in request.model_fields_set:
        return
    parent_id = str(request.parent_id) if request.parent_id is not None else None
    if parent_id is not None and parent_id not in allowed_parent_ids:
        raise HTTPException(status_code=422, detail="父级事项不在候选列表中")
    suggestions["parent_id"] = {
        "value": parent_id,
        "reason": _prior_reason(suggestions, "parent_id"),
    }


async def update_triage_draft(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft_id: uuid.UUID,
    request: TriageReviewUpdate,
) -> AIDraft:
    draft = await db.get(AIDraft, draft_id)
    if draft is None or draft.kind != _TRIAGE_KIND:
        raise HTTPException(status_code=404, detail="分诊草稿不存在")
    principal._ensure_scope_allows_project(draft.project_id)
    await ensure_project_permission(
        db, principal.user, draft.project_id,
        PermissionResource.work_items, PermissionAction.edit,
    )
    if draft.status != AIDraftStatus.pending.value:
        raise HTTPException(status_code=409, detail="草稿已决策，不能继续编辑")

    payload = dict(draft.payload)
    suggestions = dict(payload.get("suggestions", {}))
    raw_options = payload.get("options")
    options: dict = raw_options if isinstance(raw_options, dict) else {}
    allowed_owner_ids = {
        row.get("user_id") for row in payload.get("recommendations", [])
        if isinstance(row, dict)
    }
    allowed_component_ids = {row.get("id") for row in options.get("components", []) if isinstance(row, dict)}
    allowed_label_ids = {row.get("id") for row in options.get("labels", []) if isinstance(row, dict)}
    allowed_parent_ids = {row.get("id") for row in options.get("parents", []) if isinstance(row, dict)}
    _apply_owner_review(suggestions, request, allowed_owner_ids)
    _apply_enum_review(suggestions, request, "type")
    _apply_enum_review(suggestions, request, "priority")
    _apply_component_review(suggestions, request, allowed_component_ids)
    _apply_label_review(suggestions, request, allowed_label_ids)
    _apply_parent_review(suggestions, request, allowed_parent_ids)
    payload["suggestions"] = suggestions
    result = await db.execute(
        update(AIDraft)
        .where(
            AIDraft.id == draft_id,
            AIDraft.kind == _TRIAGE_KIND,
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
        raise HTTPException(status_code=409, detail="事项已更新，当前分诊草稿已失效")
    if _hash_snapshot(_snapshot(item)) != draft.source_hash:
        raise HTTPException(status_code=409, detail="事项内容已更新，当前分诊草稿已失效")
    return item


async def decide_triage_draft(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft_id: uuid.UUID,
    request: AIDraftDecisionRequest,
) -> dict:
    draft = await _load_triage_draft(db, principal, draft_id)
    result = await decide_draft(
        db, principal, draft_id, request, formal_writer=_triage_formal_writer
    )
    result["work_item_id"] = (draft.source_ref or "").removeprefix("work_item:")
    return result


async def _load_triage_draft(
    db: AsyncSession, principal: WorkItemPrincipal, draft_id: uuid.UUID
) -> AIDraft:
    """Load a pending-or-decided triage draft and authorize the principal."""
    draft = await db.get(AIDraft, draft_id)
    if draft is None or draft.kind != _TRIAGE_KIND:
        raise HTTPException(status_code=404, detail="分诊草稿不存在")
    principal._ensure_scope_allows_project(draft.project_id)
    await ensure_project_permission(
        db, principal.user, draft.project_id,
        PermissionResource.work_items, PermissionAction.edit,
    )
    return draft


@dataclass
class _TriageResolution:
    """Field values and association targets collected from selected fields."""

    values: dict[str, Any]
    component_value: uuid.UUID | None = None
    label_values: list[Label] = field(default_factory=list)


async def _triage_formal_writer(
    db: AsyncSession, principal: WorkItemPrincipal, draft: AIDraft, decision
) -> list[dict]:
    """Apply the reviewed triage fields to the locked source item."""
    item = await _locked_source(db, principal, draft)
    selected = decision.selected_fields
    if not selected or len(selected) != len(set(selected)) or set(selected) - _TRIAGE_FIELDS:
        raise HTTPException(status_code=422, detail="请选择至少一个有效分诊字段")
    suggestions = draft.payload.get("suggestions", {})
    resolved = _TriageResolution(values={})
    for field_name in selected:
        suggestion = suggestions.get(field_name)
        if not isinstance(suggestion, dict) or "value" not in suggestion:
            raise HTTPException(status_code=422, detail="分诊建议缺少所选字段")
        await _apply_triage_field(
            db, draft, item, resolved, field_name, suggestion["value"]
        )
    updated = await update_work_item_command(
        db,
        principal,
        item.id,
        WorkItemUpdate(**resolved.values, expected_revision=draft.source_revision),
        entrypoint="ai_work_item_triage",
    )
    await _apply_triage_associations(db, item, updated, resolved, selected)
    await db.flush()
    return [{"id": str(item.id), "kind": "work_item"}]


async def _apply_triage_field(
    db: AsyncSession,
    draft: AIDraft,
    item: WorkItem,
    resolved: _TriageResolution,
    field_name: str,
    value: Any,
) -> None:
    """Validate and collect one selected suggestion value."""
    if field_name == "owner_id":
        await _resolve_owner_value(db, draft, item, resolved, value)
    elif field_name == "type":
        _resolve_enum_value(
            resolved,
            field_name,
            value,
            {entry.value for entry in WorkItemType},
            "事项类型建议无效",
        )
    elif field_name == "priority":
        _resolve_enum_value(
            resolved,
            field_name,
            value,
            {entry.value for entry in WorkItemPriority},
            "优先级建议无效",
        )
    elif field_name == "component_id":
        await _resolve_component_value(db, item, resolved, value)
    elif field_name == "label_ids":
        await _resolve_label_values(db, item, resolved, value)
    elif field_name == "parent_id":
        await _resolve_parent_value(db, item, resolved, value)


async def _resolve_owner_value(
    db: AsyncSession,
    draft: AIDraft,
    item: WorkItem,
    resolved: _TriageResolution,
    value: Any,
) -> None:
    """An owner suggestion must name a recommended, assignable project member."""
    if value is None:
        return
    try:
        owner_id = uuid.UUID(str(value))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="责任人建议无效") from exc
    allowed = {
        row.get("user_id")
        for row in draft.payload.get("recommendations", [])
        if isinstance(row, dict)
    }
    if str(owner_id) not in allowed:
        raise HTTPException(status_code=422, detail="责任人不在本草稿的项目成员列表中")
    await ensure_work_item_owner(db, owner_id, item.project_id)
    resolved.values["owner_id"] = owner_id


def _resolve_enum_value(
    resolved: _TriageResolution,
    field_name: str,
    value: Any,
    allowed_values: set[str],
    error_detail: str,
) -> None:
    """An enum suggestion must be one of the enum's stored values."""
    if value not in allowed_values:
        raise HTTPException(status_code=422, detail=error_detail)
    resolved.values[field_name] = value


async def _resolve_component_value(
    db: AsyncSession,
    item: WorkItem,
    resolved: _TriageResolution,
    value: Any,
) -> None:
    """A component suggestion must name a component of the item's project."""
    if value is None:
        resolved.component_value = None
        return
    try:
        component_id = uuid.UUID(str(value))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="组件建议无效") from exc
    component = await db.get(Component, component_id)
    if component is None or component.project_id != item.project_id:
        raise HTTPException(status_code=422, detail="组件必须属于当前项目")
    resolved.component_value = component_id


async def _resolve_label_values(
    db: AsyncSession,
    item: WorkItem,
    resolved: _TriageResolution,
    value: Any,
) -> None:
    """Label suggestions must name labels of the item's project, without repeats."""
    if not isinstance(value, list):
        raise HTTPException(status_code=422, detail="标签建议无效")
    resolved.label_values = []
    for raw in value:
        try:
            label_id = uuid.UUID(str(raw))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="标签建议无效") from exc
        label = await db.get(Label, label_id)
        if label is None or label.project_id != item.project_id:
            raise HTTPException(status_code=422, detail="标签必须属于当前项目")
        if label not in resolved.label_values:
            resolved.label_values.append(label)


async def _resolve_parent_value(
    db: AsyncSession,
    item: WorkItem,
    resolved: _TriageResolution,
    value: Any,
) -> None:
    """A parent suggestion must keep the item's type placement valid."""
    if value is None:
        resolved.values["parent_id"] = None
        return
    try:
        parent_id = uuid.UUID(str(value))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="父级事项建议无效") from exc
    parent = await db.get(WorkItem, parent_id)
    if parent is None or parent.project_id != item.project_id:
        raise HTTPException(status_code=422, detail="父级事项必须属于当前项目")
    if parent_id == item.id:
        raise HTTPException(status_code=422, detail="父事项不能是事项自身")
    final_type = resolved.values.get("type", item.type)
    if final_type not in allowed_direct_child_types(parent.type):
        raise HTTPException(status_code=422, detail="父级事项不符合事项层级规则")
    resolved.values["parent_id"] = parent_id


async def _apply_triage_associations(
    db: AsyncSession,
    item: WorkItem,
    updated: WorkItem,
    resolved: _TriageResolution,
    selected: list[str],
) -> None:
    """Replace the component and label associations the review selected."""
    if "component_id" in selected:
        await db.execute(delete(WorkItemComponent).where(WorkItemComponent.work_item_id == item.id))
        if resolved.component_value is not None:
            db.add(
                WorkItemComponent(
                    work_item_id=item.id, component_id=resolved.component_value
                )
            )
    if "label_ids" in selected:
        await db.refresh(updated)
        updated.labels = list(resolved.label_values)
