"""TestCase router: CRUD, AI generation, query by requirement."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService, get_ai_service
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.requirement import Requirement
from app.models.test_case import TestCase
from app.models.user import User
from app.models.work_item import WorkItem
from app.testing.schemas import (
    TestCaseCreate,
    TestCaseGenerateRequest,
    TestCaseResponse,
    TestCaseUpdate,
)

router = APIRouter(prefix="/test-cases", tags=["测试管理"])


@router.get("/", response_model=list[TestCaseResponse])
async def list_test_cases(
    project_id: uuid.UUID | None = None,
    work_item_id: uuid.UUID | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if project_id:
        await ensure_project_permission(
            db,
            current_user,
            project_id,
            PermissionResource.testing,
            PermissionAction.view,
        )
    query = select(TestCase)
    if project_id:
        query = query.where(TestCase.project_id == project_id)
    if work_item_id:
        query = query.where(TestCase.work_item_id == work_item_id)
    query = query.offset(skip).limit(limit)
    result = await db.execute(query)
    return result.scalars().all()


@router.get("/by-requirement/{requirement_id}", response_model=list[TestCaseResponse])
async def get_test_cases_by_requirement(
    requirement_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    req_result = await db.execute(
        select(Requirement).where(Requirement.id == requirement_id)
    )
    requirement = req_result.scalar_one_or_none()
    if not requirement:
        raise HTTPException(status_code=404, detail="需求不存在")
    await ensure_project_permission(
        db,
        current_user,
        requirement.project_id,
        PermissionResource.testing,
        PermissionAction.view,
    )
    result = await db.execute(
        select(TestCase).where(TestCase.requirement_id == requirement_id)
    )
    return result.scalars().all()


@router.get("/by-work-item/{work_item_id}", response_model=list[TestCaseResponse])
async def get_test_cases_by_work_item(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(TestCase).where(TestCase.work_item_id == work_item_id)
    )
    return result.scalars().all()


@router.get("/{test_case_id}", response_model=TestCaseResponse)
async def get_test_case(
    test_case_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(TestCase).where(TestCase.id == test_case_id))
    test_case = result.scalar_one_or_none()
    if not test_case:
        raise HTTPException(status_code=404, detail="测试用例不存在")
    await ensure_project_permission(
        db,
        current_user,
        test_case.project_id,
        PermissionResource.testing,
        PermissionAction.view,
    )
    return test_case


@router.post("/", response_model=TestCaseResponse, status_code=status.HTTP_201_CREATED)
async def create_test_case(
    data: TestCaseCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db,
        current_user,
        data.project_id,
        PermissionResource.testing,
        PermissionAction.create,
    )
    test_case = TestCase(**data.model_dump())
    db.add(test_case)
    await db.flush()
    await db.refresh(test_case)
    return test_case


@router.put("/{test_case_id}", response_model=TestCaseResponse)
async def update_test_case(
    test_case_id: uuid.UUID,
    data: TestCaseUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(TestCase).where(TestCase.id == test_case_id))
    test_case = result.scalar_one_or_none()
    if not test_case:
        raise HTTPException(status_code=404, detail="测试用例不存在")

    await ensure_project_permission(
        db,
        current_user,
        test_case.project_id,
        PermissionResource.testing,
        PermissionAction.edit,
    )
    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(test_case, field, value)

    await db.flush()
    await db.refresh(test_case)
    return test_case


@router.delete("/{test_case_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_test_case(
    test_case_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(TestCase).where(TestCase.id == test_case_id))
    test_case = result.scalar_one_or_none()
    if not test_case:
        raise HTTPException(status_code=404, detail="测试用例不存在")

    await ensure_project_permission(
        db,
        current_user,
        test_case.project_id,
        PermissionResource.testing,
        PermissionAction.delete,
    )
    await db.delete(test_case)
    await db.flush()


@router.post("/generate", response_model=dict)
async def generate_test_cases(
    request: TestCaseGenerateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    source_id = request.requirement_id or request.work_item_id
    if not source_id:
        raise HTTPException(status_code=422, detail="必须提供 requirement_id 或 work_item_id")

    source_title: str
    source_description: str
    if request.work_item_id:
        result = await db.execute(
            select(WorkItem).where(WorkItem.id == request.work_item_id)
        )
        work_item = result.scalar_one_or_none()
        if not work_item:
            raise HTTPException(status_code=404, detail="事项不存在")
        source_title = work_item.title
        source_description = work_item.description or work_item.acceptance_criteria or ""
    else:
        result = await db.execute(
            select(Requirement).where(Requirement.id == request.requirement_id)
        )
        requirement = result.scalar_one_or_none()
        if not requirement:
            raise HTTPException(status_code=404, detail="需求不存在")
        source_title = requirement.title
        source_description = requirement.description or requirement.acceptance_criteria or ""

    await ensure_project_permission(
        db,
        current_user,
        requirement.project_id,
        PermissionResource.testing,
        PermissionAction.create,
    )
    suggestions = await ai_service.generate_test_cases(
        requirement_text=f"{source_title}\n{source_description}",
        test_type=request.test_type.value,
    )
    return {
        "requirement_id": request.requirement_id,
        "work_item_id": request.work_item_id,
        "test_type": request.test_type,
        "generated_cases": suggestions,
    }
