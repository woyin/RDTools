"""Test run router: runs, results, defect back-link, AI summary draft."""

import uuid
from pydantic import BaseModel, Field

from fastapi import HTTPException, APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService, get_ai_service
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.test_runs.schemas import (
    TestRunCreate,
    TestRunDetailResponse,
    TestRunResponse,
    TestRunResultCreate,
    TestRunResultResponse,
    TestRunResultUpdate,
    TestRunSummaryRequest,
    TestRunUpdate,
)
from app.test_runs.service import TestRunService

router = APIRouter(prefix="/test-runs", tags=["测试执行"])


def get_test_run_service(db: AsyncSession = Depends(get_db)) -> TestRunService:
    return TestRunService(db)


@router.get("/", response_model=list[TestRunResponse])
async def list_test_runs(
    project_id: uuid.UUID | None = None,
    work_item_id: uuid.UUID | None = None,
    release_id: uuid.UUID | None = None,
    sprint_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: TestRunService = Depends(get_test_run_service),
):
    if project_id:
        await ensure_project_permission(
            db,
            current_user,
            project_id,
            PermissionResource.testing,
            PermissionAction.view,
        )
    return await service.list_runs(
        project_id=project_id,
        work_item_id=work_item_id,
        release_id=release_id,
        sprint_id=sprint_id,
    )


@router.post("/", response_model=TestRunDetailResponse, status_code=status.HTTP_201_CREATED)
async def create_test_run(
    data: TestRunCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: TestRunService = Depends(get_test_run_service),
):
    await ensure_project_permission(
        db,
        current_user,
        data.project_id,
        PermissionResource.testing,
        PermissionAction.create,
    )
    return await service.create_run(data)


@router.get("/{run_id}", response_model=TestRunDetailResponse)
async def get_test_run(
    run_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: TestRunService = Depends(get_test_run_service),
):
    run = await service.get_run(run_id, with_results=True)
    await ensure_project_permission(
        db,
        current_user,
        run.project_id,
        PermissionResource.testing,
        PermissionAction.view,
    )
    return run


@router.put("/{run_id}", response_model=TestRunResponse)
async def update_test_run(
    run_id: uuid.UUID,
    data: TestRunUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: TestRunService = Depends(get_test_run_service),
):
    run = await service.get_run(run_id)
    await ensure_project_permission(
        db,
        current_user,
        run.project_id,
        PermissionResource.testing,
        PermissionAction.edit,
    )
    return await service.update_run(run_id, data, current_user)


@router.delete("/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_test_run(
    run_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: TestRunService = Depends(get_test_run_service),
):
    run = await service.get_run(run_id)
    await ensure_project_permission(
        db,
        current_user,
        run.project_id,
        PermissionResource.testing,
        PermissionAction.delete,
    )
    await service.delete_run(run_id)


@router.get("/by-defect/{bug_work_item_id}", summary="缺陷事项回链：定位来源测试执行")
async def get_run_by_defect(
    bug_work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: TestRunService = Depends(get_test_run_service),
):
    """从缺陷事项反向定位来源测试执行（A27 双向回链）。"""
    run = await service.get_defect_origin(bug_work_item_id)
    if run is None:
        raise HTTPException(status_code=404, detail="未找到来源测试执行")
    await ensure_project_permission(
        db,
        current_user,
        run.project_id,
        PermissionResource.testing,
        PermissionAction.view,
    )
    return {"run_id": str(run.id), "name": run.name}


@router.get("/{run_id}/results", response_model=list[TestRunResultResponse])
async def list_test_run_results(
    run_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: TestRunService = Depends(get_test_run_service),
):
    run = await service.get_run(run_id)
    await ensure_project_permission(
        db,
        current_user,
        run.project_id,
        PermissionResource.testing,
        PermissionAction.view,
    )
    return await service.list_results(run_id)


@router.post(
    "/{run_id}/results",
    response_model=TestRunResultResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_test_run_result(
    run_id: uuid.UUID,
    data: TestRunResultCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: TestRunService = Depends(get_test_run_service),
):
    run = await service.get_run(run_id)
    await ensure_project_permission(
        db,
        current_user,
        run.project_id,
        PermissionResource.testing,
        PermissionAction.edit,
    )
    return await service.create_result(run_id, data, current_user)


@router.put("/{run_id}/results/{result_id}", response_model=TestRunResultResponse)
async def update_test_run_result(
    run_id: uuid.UUID,
    result_id: uuid.UUID,
    data: TestRunResultUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: TestRunService = Depends(get_test_run_service),
):
    run = await service.get_run(run_id)
    await ensure_project_permission(
        db,
        current_user,
        run.project_id,
        PermissionResource.testing,
        PermissionAction.edit,
    )
    return await service.update_result(run_id, result_id, data, current_user)


@router.post("/{run_id}/summary")
async def summarize_test_run(
    run_id: uuid.UUID,
    request: TestRunSummaryRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: TestRunService = Depends(get_test_run_service),
    ai_service: AIService = Depends(get_ai_service),
):
    """Generate a quality summary as a persisted AI Draft (D17).

    The summary is NOT written to the run; adopt it via
    POST /{run_id}/summary/adopt after human review.
    """
    run = await service.get_run(run_id)
    await ensure_project_permission(
        db,
        current_user,
        run.project_id,
        PermissionResource.testing,
        PermissionAction.view,
    )
    result = await service.draft_summary(run_id, request, ai_service, current_user=current_user)
    return {
        "run_id": run_id,
        "summary": result["summary"],
        "draft_id": result["draft_id"],
        "revision": result["revision"],
        "adopted": False,
    }


class AdoptSummaryRequest(BaseModel):
    summary: str = Field(min_length=1)
    draft_id: uuid.UUID | None = None
    expected_revision: int | None = None


@router.post("/{run_id}/summary/adopt", response_model=TestRunResponse)
async def adopt_test_run_summary(
    run_id: uuid.UUID,
    body: AdoptSummaryRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: TestRunService = Depends(get_test_run_service),
):
    run = await service.get_run(run_id)
    await ensure_project_permission(
        db,
        current_user,
        run.project_id,
        PermissionResource.testing,
        PermissionAction.edit,
    )
    return await service.adopt_summary(
        run_id,
        body.summary,
        draft_id=body.draft_id,
        expected_revision=body.expected_revision,
        current_user=current_user,
    )
