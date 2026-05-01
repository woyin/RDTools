"""Test run router with failed-result bug feedback."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.test_run import TestRun, TestRunResult, TestRunResultStatus
from app.models.user import User
from app.models.work_item import WorkItem
from app.test_runs.schemas import (
    TestRunCreate,
    TestRunResponse,
    TestRunResultCreate,
    TestRunResultResponse,
    TestRunResultUpdate,
    TestRunUpdate,
)

router = APIRouter(prefix="/test-runs", tags=["测试执行"])


@router.get("/", response_model=list[TestRunResponse])
async def list_test_runs(
    project_id: uuid.UUID | None = None,
    work_item_id: uuid.UUID | None = None,
    release_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = select(TestRun)
    if project_id:
        query = query.where(TestRun.project_id == project_id)
    if work_item_id:
        query = query.where(TestRun.work_item_id == work_item_id)
    if release_id:
        query = query.where(TestRun.release_id == release_id)
    result = await db.execute(query.order_by(TestRun.created_at.desc()))
    return result.scalars().all()


@router.post("/", response_model=TestRunResponse, status_code=status.HTTP_201_CREATED)
async def create_test_run(
    data: TestRunCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    run = TestRun(**data.model_dump())
    db.add(run)
    await db.flush()
    await db.refresh(run)
    return run


@router.get("/{run_id}", response_model=TestRunResponse)
async def get_test_run(
    run_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(TestRun).where(TestRun.id == run_id))
    run = result.scalar_one_or_none()
    if not run:
        raise HTTPException(status_code=404, detail="测试执行不存在")
    return run


@router.put("/{run_id}", response_model=TestRunResponse)
async def update_test_run(
    run_id: uuid.UUID,
    data: TestRunUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(TestRun).where(TestRun.id == run_id))
    run = result.scalar_one_or_none()
    if not run:
        raise HTTPException(status_code=404, detail="测试执行不存在")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(run, field, getattr(value, "value", value))
    await db.flush()
    await db.refresh(run)
    return run


@router.get("/{run_id}/results", response_model=list[TestRunResultResponse])
async def list_test_run_results(
    run_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(TestRunResult).where(TestRunResult.run_id == run_id)
    )
    return result.scalars().all()


@router.post("/{run_id}/results", response_model=TestRunResultResponse, status_code=status.HTTP_201_CREATED)
async def create_test_run_result(
    run_id: uuid.UUID,
    data: TestRunResultCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    run_result = await db.execute(select(TestRun).where(TestRun.id == run_id))
    run = run_result.scalar_one_or_none()
    if not run:
        raise HTTPException(status_code=404, detail="测试执行不存在")

    bug_work_item_id = None
    if data.status == TestRunResultStatus.failed and data.create_bug_on_failure:
        bug = WorkItem(
            portfolio_id=None,
            team_id=None,
            project_id=run.project_id,
            parent_id=data.work_item_id or run.work_item_id,
            title=f"测试失败：{run.name}",
            description=data.actual_result or data.failure_analysis or "测试执行失败",
            type="bug",
            status="needs_triage",
            priority="high",
            reporter_id=current_user.id,
            risk=data.failure_analysis,
            source_summary=f"test_run:{run_id}",
        )
        db.add(bug)
        await db.flush()
        bug_work_item_id = bug.id

    result = TestRunResult(
        run_id=run_id,
        test_case_id=data.test_case_id,
        work_item_id=data.work_item_id or run.work_item_id,
        status=data.status.value,
        actual_result=data.actual_result,
        failure_analysis=data.failure_analysis,
        bug_work_item_id=bug_work_item_id,
        executed_by_id=current_user.id,
        executed_at=datetime.now(UTC),
    )
    db.add(result)
    await db.flush()
    await db.refresh(result)
    return result


@router.put("/{run_id}/results/{result_id}", response_model=TestRunResultResponse)
async def update_test_run_result(
    run_id: uuid.UUID,
    result_id: uuid.UUID,
    data: TestRunResultUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(TestRunResult).where(
            TestRunResult.run_id == run_id,
            TestRunResult.id == result_id,
        )
    )
    run_result = result.scalar_one_or_none()
    if not run_result:
        raise HTTPException(status_code=404, detail="测试执行结果不存在")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(run_result, field, getattr(value, "value", value))
    run_result.executed_by_id = current_user.id
    run_result.executed_at = datetime.now(UTC)
    await db.flush()
    await db.refresh(run_result)
    return run_result
