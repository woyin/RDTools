"""Development process management router."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.process import DevelopmentProcess, ProcessMethodology, ProcessStage
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.processes.schemas import (
    ProcessCreate,
    ProcessDetailResponse,
    ProcessResponse,
    ProcessStageCreate,
    ProcessStageResponse,
    ProcessStageUpdate,
    ProcessTemplateRequest,
    ProcessUpdate,
)

router = APIRouter(prefix="/processes", tags=["研发流程管理"])


PROCESS_TEMPLATES: dict[ProcessMethodology, list[dict]] = {
    ProcessMethodology.waterfall: [
        {"name": "需求分析", "stage_type": "analysis", "sort_order": 10, "exit_criteria": "需求基线评审通过"},
        {"name": "概要设计", "stage_type": "design", "sort_order": 20, "exit_criteria": "设计评审通过并完成风险识别"},
        {"name": "编码实现", "stage_type": "development", "sort_order": 30, "exit_criteria": "代码评审通过并完成单元测试"},
        {"name": "系统测试", "stage_type": "testing", "sort_order": 40, "exit_criteria": "测试报告通过，严重缺陷清零"},
        {"name": "发布上线", "stage_type": "release", "sort_order": 50, "exit_criteria": "上线审批、发布说明和回滚方案齐备"},
    ],
    ProcessMethodology.scrum: [
        {"name": "产品待办", "stage_type": "backlog", "sort_order": 10, "wip_limit": None},
        {"name": "Sprint 待办", "stage_type": "analysis", "sort_order": 20, "wip_limit": None},
        {"name": "开发中", "stage_type": "development", "sort_order": 30, "wip_limit": 5},
        {"name": "评审中", "stage_type": "testing", "sort_order": 40, "wip_limit": 3},
        {"name": "完成", "stage_type": "release", "sort_order": 50, "wip_limit": None},
    ],
    ProcessMethodology.kanban: [
        {"name": "待处理", "stage_type": "backlog", "sort_order": 10, "wip_limit": None},
        {"name": "分析中", "stage_type": "analysis", "sort_order": 20, "wip_limit": 3},
        {"name": "开发中", "stage_type": "development", "sort_order": 30, "wip_limit": 5},
        {"name": "测试中", "stage_type": "testing", "sort_order": 40, "wip_limit": 4},
        {"name": "可发布", "stage_type": "release", "sort_order": 50, "wip_limit": None},
    ],
    ProcessMethodology.hybrid: [
        {"name": "阶段需求池", "stage_type": "backlog", "sort_order": 10, "exit_criteria": "范围和优先级确认"},
        {"name": "方案设计", "stage_type": "design", "sort_order": 20, "exit_criteria": "架构与计划评审通过"},
        {"name": "迭代交付", "stage_type": "development", "sort_order": 30, "wip_limit": 6},
        {"name": "集成验证", "stage_type": "testing", "sort_order": 40, "exit_criteria": "质量门禁通过"},
        {"name": "发布运营", "stage_type": "operation", "sort_order": 50, "exit_criteria": "上线复盘完成"},
    ],
}


@router.get("/", response_model=list[ProcessResponse])
async def list_processes(
    project_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if project_id:
        await ensure_project_permission(
            db, current_user, project_id, PermissionResource.projects, PermissionAction.view
        )
    query = select(DevelopmentProcess)
    if project_id:
        query = query.where(DevelopmentProcess.project_id == project_id)
    result = await db.execute(query.order_by(DevelopmentProcess.created_at.desc()))
    return result.scalars().all()


@router.get("/{process_id}", response_model=ProcessDetailResponse)
async def get_process(
    process_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(DevelopmentProcess)
        .options(selectinload(DevelopmentProcess.stages))
        .where(DevelopmentProcess.id == process_id)
    )
    process = result.scalar_one_or_none()
    if not process:
        raise HTTPException(status_code=404, detail="研发流程不存在")
    process.stages.sort(key=lambda stage: stage.sort_order)
    return process


@router.post("/", response_model=ProcessDetailResponse, status_code=status.HTTP_201_CREATED)
async def create_process(
    data: ProcessCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    payload = data.model_dump(exclude={"stages"})
    process = DevelopmentProcess(**payload)
    for stage_data in data.stages:
        process.stages.append(ProcessStage(**stage_data.model_dump()))
    db.add(process)
    await db.flush()
    result = await db.execute(
        select(DevelopmentProcess)
        .options(selectinload(DevelopmentProcess.stages))
        .where(DevelopmentProcess.id == process.id)
    )
    return result.scalar_one()


@router.post("/from-template", response_model=ProcessDetailResponse, status_code=status.HTTP_201_CREATED)
async def create_process_from_template(
    data: ProcessTemplateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, data.project_id,
        PermissionResource.processes, PermissionAction.edit,
    )
    stages = PROCESS_TEMPLATES[data.methodology]
    process = DevelopmentProcess(
        project_id=data.project_id,
        name=data.name or f"{data.methodology.value} 研发流程",
        methodology=data.methodology.value,
        status="active",
        description="基于内置模板生成的研发流程",
    )
    process.stages = [ProcessStage(**stage_data) for stage_data in stages]
    db.add(process)
    await db.flush()
    result = await db.execute(
        select(DevelopmentProcess)
        .options(selectinload(DevelopmentProcess.stages))
        .where(DevelopmentProcess.id == process.id)
    )
    return result.scalar_one()


@router.put("/{process_id}", response_model=ProcessResponse)
async def update_process(
    process_id: uuid.UUID,
    data: ProcessUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(DevelopmentProcess).where(DevelopmentProcess.id == process_id)
    )
    process = result.scalar_one_or_none()
    if not process:
        raise HTTPException(status_code=404, detail="研发流程不存在")

    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(process, field, value)

    await db.flush()
    await db.refresh(process)
    return process


@router.delete("/{process_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_process(
    process_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(DevelopmentProcess).where(DevelopmentProcess.id == process_id)
    )
    process = result.scalar_one_or_none()
    if not process:
        raise HTTPException(status_code=404, detail="研发流程不存在")
    await db.delete(process)
    await db.flush()


@router.post(
    "/{process_id}/stages",
    response_model=ProcessStageResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_process_stage(
    process_id: uuid.UUID,
    data: ProcessStageCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(DevelopmentProcess).where(DevelopmentProcess.id == process_id)
    )
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="研发流程不存在")

    stage = ProcessStage(process_id=process_id, **data.model_dump())
    db.add(stage)
    await db.flush()
    await db.refresh(stage)
    return stage


@router.put("/{process_id}/stages/{stage_id}", response_model=ProcessStageResponse)
async def update_process_stage(
    process_id: uuid.UUID,
    stage_id: uuid.UUID,
    data: ProcessStageUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(ProcessStage).where(
            ProcessStage.id == stage_id, ProcessStage.process_id == process_id
        )
    )
    stage = result.scalar_one_or_none()
    if not stage:
        raise HTTPException(status_code=404, detail="流程阶段不存在")

    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(stage, field, value)

    await db.flush()
    await db.refresh(stage)
    return stage


@router.delete("/{process_id}/stages/{stage_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_process_stage(
    process_id: uuid.UUID,
    stage_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(ProcessStage).where(
            ProcessStage.id == stage_id, ProcessStage.process_id == process_id
        )
    )
    stage = result.scalar_one_or_none()
    if not stage:
        raise HTTPException(status_code=404, detail="流程阶段不存在")
    await db.delete(stage)
    await db.flush()
