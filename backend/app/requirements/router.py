"""Requirements router: CRUD, tree structure, AI integration."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.ai.service import AIService, get_ai_service
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.requirement import Requirement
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


def _build_tree(
    requirements: list[Requirement], parent_id: uuid.UUID | None = None
) -> list[RequirementTreeResponse]:
    """Build tree structure from flat requirement list."""
    tree = []
    for req in requirements:
        if req.parent_id == parent_id:
            node = RequirementTreeResponse.model_validate(req)
            node.children = _build_tree(requirements, req.id)
            tree.append(node)
    return tree


@router.get(
    "/", response_model=list[RequirementResponse] | list[RequirementTreeResponse]
)
async def list_requirements(
    project_id: uuid.UUID,
    tree: bool = Query(False, description="以树形结构返回"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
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
    return requirement


@router.post(
    "/", response_model=RequirementResponse, status_code=status.HTTP_201_CREATED
)
async def create_requirement(
    data: RequirementCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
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

    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(requirement, field, value)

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

    suggestions = await ai_service.split_requirement(
        requirement_text=f"{requirement.title}\n{requirement.description or ''}",
        requirement_type=requirement.type.value,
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

    suggestions = await ai_service.clarify_requirement(
        requirement_text=f"{requirement.title}\n{requirement.description or ''}",
    )
    return {"requirement_id": requirement_id, "suggestions": suggestions}
