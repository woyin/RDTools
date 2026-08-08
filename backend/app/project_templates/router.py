"""Project Templates router."""

import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.project_template import ProjectTemplate
from app.models.user import User, UserRole
from app.project_templates.schemas import (
    ProjectTemplateCreate,
    ProjectTemplateResponse,
    ProjectTemplateUpdate,
)

router = APIRouter(prefix="/project-templates", tags=["project-templates"])


def _to_response(t: ProjectTemplate) -> ProjectTemplateResponse:
    return ProjectTemplateResponse(
        id=t.id,
        name=t.name,
        description=t.description,
        template_type=t.template_type,
        icon=t.icon,
        workflow_config=json.loads(t.workflow_config) if t.workflow_config else None,
        custom_fields_config=json.loads(t.custom_fields_config) if t.custom_fields_config else None,
        board_config=json.loads(t.board_config) if t.board_config else None,
        issue_types_config=json.loads(t.issue_types_config) if t.issue_types_config else None,
        is_system=t.is_system,
        is_active=t.is_active,
        created_at=t.created_at,
    )


@router.get("/", response_model=list[ProjectTemplateResponse])
async def list_templates(
    active_only: bool = True,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all project templates."""
    q = select(ProjectTemplate).order_by(ProjectTemplate.is_system.desc(), ProjectTemplate.name)
    if active_only:
        q = q.where(ProjectTemplate.is_active == True)
    result = await db.execute(q)
    return [_to_response(t) for t in result.scalars().all()]


@router.post("/", response_model=ProjectTemplateResponse, status_code=status.HTTP_201_CREATED)
async def create_template(
    data: ProjectTemplateCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a custom project template (admin only)."""
    if current_user.role != UserRole.admin.value:
        raise HTTPException(status_code=403, detail="需要管理员权限")

    template = ProjectTemplate(
        name=data.name,
        description=data.description,
        template_type=data.template_type,
        icon=data.icon,
        workflow_config=json.dumps(data.workflow_config) if data.workflow_config else None,
        custom_fields_config=json.dumps(data.custom_fields_config) if data.custom_fields_config else None,
        board_config=json.dumps(data.board_config) if data.board_config else None,
        issue_types_config=json.dumps(data.issue_types_config) if data.issue_types_config else None,
    )
    db.add(template)
    await db.flush()
    await db.refresh(template)
    return _to_response(template)


@router.get("/{template_id}", response_model=ProjectTemplateResponse)
async def get_template(
    template_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a single template."""
    result = await db.execute(
        select(ProjectTemplate).where(ProjectTemplate.id == template_id)
    )
    template = result.scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="模板不存在")
    return _to_response(template)


@router.put("/{template_id}", response_model=ProjectTemplateResponse)
async def update_template(
    template_id: uuid.UUID,
    data: ProjectTemplateUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a template (admin only, system templates cannot be deleted)."""
    if current_user.role != UserRole.admin.value:
        raise HTTPException(status_code=403, detail="需要管理员权限")

    result = await db.execute(
        select(ProjectTemplate).where(ProjectTemplate.id == template_id)
    )
    template = result.scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="模板不存在")

    if data.name is not None:
        template.name = data.name
    if data.description is not None:
        template.description = data.description
    if data.template_type is not None:
        template.template_type = data.template_type
    if data.icon is not None:
        template.icon = data.icon
    if data.workflow_config is not None:
        template.workflow_config = json.dumps(data.workflow_config)
    if data.custom_fields_config is not None:
        template.custom_fields_config = json.dumps(data.custom_fields_config)
    if data.board_config is not None:
        template.board_config = json.dumps(data.board_config)
    if data.issue_types_config is not None:
        template.issue_types_config = json.dumps(data.issue_types_config)
    if data.is_active is not None:
        template.is_active = data.is_active

    await db.flush()
    await db.refresh(template)
    return _to_response(template)


@router.delete("/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_template(
    template_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a custom template (system templates cannot be deleted)."""
    if current_user.role != UserRole.admin.value:
        raise HTTPException(status_code=403, detail="需要管理员权限")

    result = await db.execute(
        select(ProjectTemplate).where(ProjectTemplate.id == template_id)
    )
    template = result.scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="模板不存在")

    if template.is_system:
        raise HTTPException(status_code=403, detail="系统模板不可删除")

    await db.delete(template)
    await db.flush()
