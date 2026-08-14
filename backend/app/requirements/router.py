"""Requirements router: CRUD, tree structure, AI integration."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService, get_ai_service
from app.automations.service import trigger_automations
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.core.workflows import ensure_workflow_transition
from app.models.permission import PermissionAction, PermissionResource
from app.models.requirement import Requirement
from app.models.workflow import WorkflowEntityType
from app.models.user import User
from app.models.work_item import WorkItem
from app.requirements.schemas import (
    RequirementCreate,
    RequirementResponse,
    RequirementStatusUpdate,
    RequirementTreeResponse,
    RequirementUpdate,
)

router = APIRouter(prefix="/requirements", tags=["需求管理"])


def _split_tags(tags: str | None) -> list[str]:
    if not tags:
        return []
    parts: list[str] = []
    for chunk in tags.replace("，", ",").replace("；", ",").replace(";", ",").split(","):
        value = chunk.strip()
        if value:
            parts.append(value)
    return parts


def _requirement_field(payload: dict, requirement: Requirement | None, key: str):
    """Prefer the payload value, falling back to the requirement attribute."""
    if key in payload:
        return payload[key]
    return getattr(requirement, key, None)


def _generated_value_tags(req_type, value_outcome, value_metric, stakeholder) -> list[str]:
    """Build the managed ``key:value`` tags from resolved fields."""
    pairs = (
        ("value", value_outcome),
        ("metric", value_metric),
        ("persona", stakeholder),
        ("requirement_type", req_type),
    )
    return [f"{prefix}:{value}" for prefix, value in pairs if value]


def _sync_requirement_value_tags(work_item: WorkItem, requirement: Requirement | None = None, payload: dict | None = None) -> None:
    payload = payload or {}
    req_type = _requirement_field(payload, requirement, "type")
    value_outcome = _requirement_field(payload, requirement, "value_outcome")
    value_metric = _requirement_field(payload, requirement, "value_metric")
    stakeholder = _requirement_field(payload, requirement, "stakeholder")
    req_type = getattr(req_type, "value", req_type)

    managed_prefixes = ("value:", "outcome:", "goal:", "metric:", "persona:", "requirement_type:")
    retained = [tag for tag in _split_tags(work_item.tags) if not tag.lower().startswith(managed_prefixes)]
    generated = _generated_value_tags(req_type, value_outcome, value_metric, stakeholder)
    work_item.tags = ", ".join(retained + generated) or None


def _build_tree(
    requirements: list[Requirement], parent_id: uuid.UUID | None = None
) -> list[RequirementTreeResponse]:
    """Build a cycle-safe tree in linear time.

    The old implementation scanned the full flat list once per node, making a
    deep requirement tree quadratic.  Grouping by ``parent_id`` gives each
    row one lookup; the path set prevents malformed imported cycles from
    recursing forever.
    """

    by_parent: dict[uuid.UUID | None, list[Requirement]] = {}
    for requirement in requirements:
        by_parent.setdefault(requirement.parent_id, []).append(requirement)

    def build(
        current_parent: uuid.UUID | None,
        ancestors: frozenset[uuid.UUID],
    ) -> list[RequirementTreeResponse]:
        nodes: list[RequirementTreeResponse] = []
        for requirement in by_parent.get(current_parent, []):
            if requirement.id in ancestors:
                continue
            # Validate scalar fields only; loading the ORM ``children``
            # relationship here would trigger async IO during serialization.
            node = RequirementTreeResponse(
                **RequirementResponse.model_validate(requirement).model_dump(),
                children=[],
            )
            node.children = build(current_parent=requirement.id, ancestors=ancestors | {requirement.id})
            nodes.append(node)
        return nodes

    return build(parent_id, frozenset())


@router.get(
    "/", response_model=list[RequirementResponse] | list[RequirementTreeResponse]
)
async def list_requirements(
    project_id: uuid.UUID,
    tree: bool = Query(False, description="以树形结构返回"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db,
        current_user,
        project_id,
        PermissionResource.requirements,
        PermissionAction.view,
    )
    result = await db.execute(
        select(Requirement)
        .where(Requirement.project_id == project_id)
        .order_by(Requirement.sort_order)
    )
    requirements = list(result.scalars().all())

    if tree:
        return _build_tree(requirements)
    return requirements


@router.get("/{requirement_id}", response_model=RequirementResponse)
async def get_requirement(
    requirement_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Requirement).where(Requirement.id == requirement_id)
    )
    requirement = result.scalar_one_or_none()
    if not requirement:
        raise HTTPException(status_code=404, detail="需求不存在")
    await ensure_project_permission(
        db,
        current_user,
        requirement.project_id,
        PermissionResource.requirements,
        PermissionAction.view,
    )
    return requirement


@router.post(
    "/", response_model=RequirementResponse, status_code=status.HTTP_201_CREATED
)
async def create_requirement(
    data: RequirementCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db,
        current_user,
        data.project_id,
        PermissionResource.requirements,
        PermissionAction.create,
    )
    payload = data.model_dump()
    if not payload.get("work_item_id"):
        work_item = WorkItem(
            project_id=data.project_id,
            title=data.title,
            description=data.description,
            type="requirement",
            status="needs_triage",
            priority=data.priority.value,
            owner_id=data.assignee_id,
            reporter_id=current_user.id,
            acceptance_criteria=data.acceptance_criteria,
            source_summary="requirement_compatibility",
        )
        db.add(work_item)
        await db.flush()
        payload["work_item_id"] = work_item.id
    requirement = Requirement(
        **payload,
        reporter_id=current_user.id,
    )
    if payload.get("work_item_id"):
        work_item_result = await db.execute(select(WorkItem).where(WorkItem.id == payload["work_item_id"]))
        linked_work_item = work_item_result.scalar_one_or_none()
        if linked_work_item:
            _sync_requirement_value_tags(linked_work_item, requirement=requirement)
    db.add(requirement)
    await db.flush()
    await db.refresh(requirement)
    return requirement


@router.put("/{requirement_id}", response_model=RequirementResponse)
async def update_requirement(
    requirement_id: uuid.UUID,
    data: RequirementUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Requirement).where(Requirement.id == requirement_id)
    )
    requirement = result.scalar_one_or_none()
    if not requirement:
        raise HTTPException(status_code=404, detail="需求不存在")

    await ensure_project_permission(
        db,
        current_user,
        requirement.project_id,
        PermissionResource.requirements,
        PermissionAction.edit,
    )
    update_data = data.model_dump(exclude_unset=True)
    if "status" in update_data:
        next_status = getattr(update_data["status"], "value", update_data["status"])
        await ensure_workflow_transition(
            db,
            current_user,
            requirement.project_id,
            WorkflowEntityType.requirement,
            requirement.status,
            next_status,
        )
        await trigger_automations(
            db,
            requirement.project_id,
            "status_changed",
            f"requirement:{requirement.id}:{requirement.status}->{next_status}",
            current_user.id,
        )
    for field, value in update_data.items():
        setattr(requirement, field, value)

    if requirement.work_item_id:
        work_item_result = await db.execute(select(WorkItem).where(WorkItem.id == requirement.work_item_id))
        linked_work_item = work_item_result.scalar_one_or_none()
        if linked_work_item:
            _sync_requirement_value_tags(linked_work_item, requirement=requirement)

    await db.flush()
    await db.refresh(requirement)
    return requirement


@router.delete("/{requirement_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_requirement(
    requirement_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Requirement).where(Requirement.id == requirement_id)
    )
    requirement = result.scalar_one_or_none()
    if not requirement:
        raise HTTPException(status_code=404, detail="需求不存在")

    await ensure_project_permission(
        db,
        current_user,
        requirement.project_id,
        PermissionResource.requirements,
        PermissionAction.delete,
    )
    await db.delete(requirement)
    await db.flush()


@router.patch("/{requirement_id}/status", response_model=RequirementResponse)
async def update_requirement_status(
    requirement_id: uuid.UUID,
    data: RequirementStatusUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Requirement).where(Requirement.id == requirement_id)
    )
    requirement = result.scalar_one_or_none()
    if not requirement:
        raise HTTPException(status_code=404, detail="需求不存在")

    await ensure_project_permission(
        db,
        current_user,
        requirement.project_id,
        PermissionResource.requirements,
        PermissionAction.edit,
    )
    await ensure_workflow_transition(
        db,
        current_user,
        requirement.project_id,
        WorkflowEntityType.requirement,
        requirement.status,
        data.status.value,
    )
    await trigger_automations(
        db,
        requirement.project_id,
        "status_changed",
        f"requirement:{requirement.id}:{requirement.status}->{data.status.value}",
        current_user.id,
    )
    requirement.status = data.status
    await db.flush()
    await db.refresh(requirement)
    return requirement


@router.get("/{requirement_id}/children", response_model=list[RequirementResponse])
async def get_children(
    requirement_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    parent_result = await db.execute(
        select(Requirement).where(Requirement.id == requirement_id)
    )
    parent = parent_result.scalar_one_or_none()
    if not parent:
        raise HTTPException(status_code=404, detail="需求不存在")
    await ensure_project_permission(
        db,
        current_user,
        parent.project_id,
        PermissionResource.requirements,
        PermissionAction.view,
    )
    result = await db.execute(
        select(Requirement)
        .where(Requirement.parent_id == requirement_id)
        .order_by(Requirement.sort_order)
    )
    return result.scalars().all()


@router.post("/{requirement_id}/split")
async def split_requirement(
    requirement_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    result = await db.execute(
        select(Requirement).where(Requirement.id == requirement_id)
    )
    requirement = result.scalar_one_or_none()
    if not requirement:
        raise HTTPException(status_code=404, detail="需求不存在")

    await ensure_project_permission(
        db,
        current_user,
        requirement.project_id,
        PermissionResource.requirements,
        PermissionAction.edit,
    )
    suggestions = await ai_service.split_requirement(
        f"{requirement.title}\n{requirement.description or ''}", requirement.type
    )
    return {"requirement_id": requirement_id, "suggestions": suggestions}


@router.post("/{requirement_id}/clarify")
async def clarify_requirement(
    requirement_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    result = await db.execute(
        select(Requirement).where(Requirement.id == requirement_id)
    )
    requirement = result.scalar_one_or_none()
    if not requirement:
        raise HTTPException(status_code=404, detail="需求不存在")

    await ensure_project_permission(
        db,
        current_user,
        requirement.project_id,
        PermissionResource.requirements,
        PermissionAction.edit,
    )
    suggestions = await ai_service.clarify_requirement(
        f"{requirement.title}\n{requirement.description or ''}"
    )
    return {"requirement_id": requirement_id, "suggestions": suggestions}
