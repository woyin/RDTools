"""Project-scoped, version-bound work item triage drafts."""

from __future__ import annotations

import hashlib
import json
import uuid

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
    work_item_text = json.dumps(source, ensure_ascii=False, sort_keys=True)
    team_payload = json.dumps([
        {
            "user_id": str(member.id),
            "name": member.full_name or member.username,
            "role": member.role,
        }
        for member in members
    ], ensure_ascii=False)
    candidates = await _triage_candidates(db, item)
    generated = await call_with_transient_retry(
        lambda: ai_service.suggest_triage(
            work_item_text,
            team_payload,
            json.dumps(candidates["options"]["components"], ensure_ascii=False),
            json.dumps(candidates["options"]["labels"], ensure_ascii=False),
            json.dumps(candidates["options"]["parents"], ensure_ascii=False),
        )
    )
    raw_recommendations = generated.get("recommendations")
    if not isinstance(raw_recommendations, list):
        raise HTTPException(status_code=502, detail={"code": "ai_invalid_triage_response"})

    member_by_id = {str(member.id): member for member in members}
    recommendations = []
    seen: set[str] = set()
    for candidate in raw_recommendations:
        if not isinstance(candidate, dict):
            continue
        user_id = str(candidate.get("user_id", ""))
        member = member_by_id.get(user_id)
        if member is None or user_id in seen:
            continue
        seen.add(user_id)
        try:
            score = float(candidate.get("score", 0))
        except (TypeError, ValueError):
            score = 0
        if not (score == score and abs(score) != float("inf")):
            score = 0
        recommendations.append({
            "user_id": user_id,
            "name": member.full_name or member.username,
            "score": min(100.0, max(0.0, score)),
            "reason": str(candidate.get("reason", ""))[:2000],
        })

    best_match = str(generated.get("best_match", ""))
    if best_match not in {entry["user_id"] for entry in recommendations}:
        best_match = recommendations[0]["user_id"] if recommendations else ""

    suggested_type = generated.get("suggested_type")
    if suggested_type not in {entry.value for entry in WorkItemType}:
        suggested_type = None
    suggested_priority = generated.get("suggested_priority")
    if suggested_priority not in {entry.value for entry in WorkItemPriority}:
        suggested_priority = None

    component_by_id = {str(row.id): row for row in candidates["components"]}
    suggested_component = str(generated.get("suggested_component_id") or "")
    if suggested_component not in component_by_id:
        suggested_component = None
    label_by_id = {str(row.id): row for row in candidates["labels"]}
    raw_label_ids = generated.get("suggested_label_ids")
    suggested_labels: list[str] = []
    if isinstance(raw_label_ids, list):
        for raw in raw_label_ids:
            label_id = str(raw or "")
            if label_id in label_by_id and label_id not in suggested_labels:
                suggested_labels.append(label_id)
    parent_by_id = {str(row.id): row for row in candidates["parents"]}
    suggested_parent = str(generated.get("suggested_parent_id") or "")
    if suggested_parent not in parent_by_id:
        suggested_parent = None

    suggestions = {
        "owner_id": {
            "value": best_match or None,
            "reason": next((row["reason"] for row in recommendations if row["user_id"] == best_match), ""),
        },
        "type": {"value": suggested_type, "reason": str(generated.get("type_reason", ""))[:2000]},
        "priority": {"value": suggested_priority, "reason": str(generated.get("priority_reason", ""))[:2000]},
        "component_id": {
            "value": suggested_component,
            "reason": str(generated.get("component_reason", ""))[:2000],
        },
        "label_ids": {
            "value": suggested_labels,
            "reason": str(generated.get("label_reason", ""))[:2000],
        },
        "parent_id": {
            "value": suggested_parent,
            "reason": str(generated.get("parent_reason", ""))[:2000],
        },
    }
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
    if "owner_id" in request.model_fields_set:
        owner_id = str(request.owner_id) if request.owner_id is not None else None
        if owner_id is not None and owner_id not in allowed_owner_ids:
            raise HTTPException(status_code=422, detail="责任人必须从项目成员建议中选择")
        suggestions["owner_id"] = {
            "value": owner_id,
            "reason": suggestions.get("owner_id", {}).get("reason", ""),
        }
    if "type" in request.model_fields_set and request.type is not None:
        suggestions["type"] = {
            "value": request.type.value,
            "reason": suggestions.get("type", {}).get("reason", ""),
        }
    if "priority" in request.model_fields_set and request.priority is not None:
        suggestions["priority"] = {
            "value": request.priority.value,
            "reason": suggestions.get("priority", {}).get("reason", ""),
        }
    if "component_id" in request.model_fields_set:
        component_id = str(request.component_id) if request.component_id is not None else None
        if not allowed_component_ids:
            raise HTTPException(status_code=422, detail="草稿不含组件候选，无法修改组件建议")
        if component_id is not None and component_id not in allowed_component_ids:
            raise HTTPException(status_code=422, detail="组件必须从项目已有组件中选择")
        suggestions["component_id"] = {
            "value": component_id,
            "reason": suggestions.get("component_id", {}).get("reason", ""),
        }
    if "label_ids" in request.model_fields_set:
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
            "reason": suggestions.get("label_ids", {}).get("reason", ""),
        }
    if "parent_id" in request.model_fields_set:
        parent_id = str(request.parent_id) if request.parent_id is not None else None
        if parent_id is not None and parent_id not in allowed_parent_ids:
            raise HTTPException(status_code=422, detail="父级事项不在候选列表中")
        suggestions["parent_id"] = {
            "value": parent_id,
            "reason": suggestions.get("parent_id", {}).get("reason", ""),
        }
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
    draft = await db.get(AIDraft, draft_id)
    if draft is None or draft.kind != _TRIAGE_KIND:
        raise HTTPException(status_code=404, detail="分诊草稿不存在")
    principal._ensure_scope_allows_project(draft.project_id)
    await ensure_project_permission(
        db, principal.user, draft.project_id,
        PermissionResource.work_items, PermissionAction.edit,
    )

    async def writer(db, principal, draft, decision):
        item = await _locked_source(db, principal, draft)
        selected = decision.selected_fields
        if not selected or len(selected) != len(set(selected)) or set(selected) - _TRIAGE_FIELDS:
            raise HTTPException(status_code=422, detail="请选择至少一个有效分诊字段")
        suggestions = draft.payload.get("suggestions", {})
        values = {}
        component_value: uuid.UUID | None = None
        label_values: list[Label] = []
        for field in selected:
            suggestion = suggestions.get(field)
            if not isinstance(suggestion, dict) or "value" not in suggestion:
                raise HTTPException(status_code=422, detail="分诊建议缺少所选字段")
            value = suggestion["value"]
            if field == "owner_id" and value is not None:
                try:
                    owner_id = uuid.UUID(str(value))
                except ValueError as exc:
                    raise HTTPException(status_code=422, detail="责任人建议无效") from exc
                allowed = {row.get("user_id") for row in draft.payload.get("recommendations", []) if isinstance(row, dict)}
                if str(owner_id) not in allowed:
                    raise HTTPException(status_code=422, detail="责任人不在本草稿的项目成员列表中")
                await ensure_work_item_owner(db, owner_id, item.project_id)
                values[field] = owner_id
            elif field == "type":
                if value not in {entry.value for entry in WorkItemType}:
                    raise HTTPException(status_code=422, detail="事项类型建议无效")
                values[field] = value
            elif field == "priority":
                if value not in {entry.value for entry in WorkItemPriority}:
                    raise HTTPException(status_code=422, detail="优先级建议无效")
                values[field] = value
            elif field == "component_id":
                if value is None:
                    component_value = None
                    continue
                try:
                    component_id = uuid.UUID(str(value))
                except ValueError as exc:
                    raise HTTPException(status_code=422, detail="组件建议无效") from exc
                component = await db.get(Component, component_id)
                if component is None or component.project_id != item.project_id:
                    raise HTTPException(status_code=422, detail="组件必须属于当前项目")
                component_value = component_id
            elif field == "label_ids":
                if not isinstance(value, list):
                    raise HTTPException(status_code=422, detail="标签建议无效")
                label_values = []
                for raw in value:
                    try:
                        label_id = uuid.UUID(str(raw))
                    except ValueError as exc:
                        raise HTTPException(status_code=422, detail="标签建议无效") from exc
                    label = await db.get(Label, label_id)
                    if label is None or label.project_id != item.project_id:
                        raise HTTPException(status_code=422, detail="标签必须属于当前项目")
                    if label not in label_values:
                        label_values.append(label)
            elif field == "parent_id":
                if value is None:
                    values[field] = None
                    continue
                try:
                    parent_id = uuid.UUID(str(value))
                except ValueError as exc:
                    raise HTTPException(status_code=422, detail="父级事项建议无效") from exc
                parent = await db.get(WorkItem, parent_id)
                if parent is None or parent.project_id != item.project_id:
                    raise HTTPException(status_code=422, detail="父级事项必须属于当前项目")
                if parent_id == item.id:
                    raise HTTPException(status_code=422, detail="父事项不能是事项自身")
                final_type = values.get("type", item.type)
                if final_type not in allowed_direct_child_types(parent.type):
                    raise HTTPException(status_code=422, detail="父级事项不符合事项层级规则")
                values[field] = parent_id
        updated = await update_work_item_command(
            db,
            principal,
            item.id,
            WorkItemUpdate(**values, expected_revision=draft.source_revision),
            entrypoint="ai_work_item_triage",
        )
        if "component_id" in selected:
            await db.execute(delete(WorkItemComponent).where(WorkItemComponent.work_item_id == item.id))
            if component_value is not None:
                db.add(WorkItemComponent(work_item_id=item.id, component_id=component_value))
        if "label_ids" in selected:
            await db.refresh(updated)
            updated.labels = list(label_values)
        await db.flush()
        return [{"id": str(item.id), "kind": "work_item"}]

    result = await decide_draft(db, principal, draft_id, request, formal_writer=writer)
    result["work_item_id"] = (draft.source_ref or "").removeprefix("work_item:")
    return result
