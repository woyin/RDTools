"""Test run router with workflow checks and failed-result bug feedback."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.ai.service import AIService, get_ai_service
from app.automations.service import trigger_automations
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.core.workflows import ensure_workflow_transition
from app.models.permission import PermissionAction, PermissionResource
from app.models.test_run import TestRun, TestRunResult, TestRunResultStatus
from app.models.user import User
from app.models.work_item import WorkItem
from app.models.workflow import WorkflowEntityType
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

router = APIRouter(prefix="/test-runs", tags=["测试执行"])


@router.get("/", response_model=list[TestRunResponse])
async def list_test_runs(
    project_id: uuid.UUID | None = None,
    work_item_id: uuid.UUID | None = None,
    release_id: uuid.UUID | None = None,
    sprint_id: uuid.UUID | None = None,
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
    query = select(TestRun)
    if project_id:
        query = query.where(TestRun.project_id == project_id)
    if work_item_id:
        query = query.where(TestRun.work_item_id == work_item_id)
    if release_id:
        query = query.where(TestRun.release_id == release_id)
    if sprint_id:
        query = query.where(TestRun.sprint_id == sprint_id)
    result = await db.execute(query.order_by(TestRun.created_at.desc()))
    return result.scalars().all()


@router.post("/", response_model=TestRunDetailResponse, status_code=status.HTTP_201_CREATED)
async def create_test_run(
    data: TestRunCreate,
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
    payload = data.model_dump(exclude={"results"})
    run = TestRun(**payload)
    for result_data in data.results:
        run.results.append(TestRunResult(**result_data.model_dump(exclude={"create_bug_on_failure"})))
    db.add(run)
    await db.flush()
    result = await db.execute(
        select(TestRun).options(selectinload(TestRun.results)).where(TestRun.id == run.id)
    )
    return result.scalar_one()


@router.get("/{run_id}", response_model=TestRunDetailResponse)
async def get_test_run(
    run_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(TestRun).options(selectinload(TestRun.results)).where(TestRun.id == run_id)
    )
    run = result.scalar_one_or_none()
    if not run:
        raise HTTPException(status_code=404, detail="测试执行不存在")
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
):
    result = await db.execute(select(TestRun).where(TestRun.id == run_id))
    run = result.scalar_one_or_none()
    if not run:
        raise HTTPException(status_code=404, detail="测试执行不存在")

    await ensure_project_permission(
        db,
        current_user,
        run.project_id,
        PermissionResource.testing,
        PermissionAction.edit,
    )
    update_data = data.model_dump(exclude_unset=True)
    if "status" in update_data:
        next_status = getattr(update_data["status"], "value", update_data["status"])
        await ensure_workflow_transition(
            db,
            current_user,
            run.project_id,
            WorkflowEntityType.test_run,
            run.status,
            next_status,
        )
        await trigger_automations(
            db,
            run.project_id,
            "status_changed",
            f"test_run:{run.id}:{run.status}->{next_status}",
            current_user.id,
        )
    for field, value in update_data.items():
        setattr(run, field, getattr(value, "value", value))
    await db.flush()
    await db.refresh(run)
    return run


@router.delete("/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_test_run(
    run_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(TestRun).where(TestRun.id == run_id))
    run = result.scalar_one_or_none()
    if not run:
        raise HTTPException(status_code=404, detail="测试执行不存在")

    await ensure_project_permission(
        db,
        current_user,
        run.project_id,
        PermissionResource.testing,
        PermissionAction.delete,
    )
    await db.delete(run)
    await db.flush()


@router.get("/{run_id}/results", response_model=list[TestRunResultResponse])
async def list_test_run_results(
    run_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    run = await db.get(TestRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="测试执行不存在")
    await ensure_project_permission(
        db,
        current_user,
        run.project_id,
        PermissionResource.testing,
        PermissionAction.view,
    )
    result = await db.execute(
        select(TestRunResult).where(TestRunResult.run_id == run_id)
    )
    return result.scalars().all()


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
):
    run = await db.get(TestRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="测试执行不存在")

    await ensure_project_permission(
        db,
        current_user,
        run.project_id,
        PermissionResource.testing,
        PermissionAction.edit,
    )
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
    if data.status in {TestRunResultStatus.failed, TestRunResultStatus.blocked}:
        await trigger_automations(
            db,
            run.project_id,
            "test_failed",
            f"test_run_result:{result.id}:{data.status.value}",
            current_user.id,
        )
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

    run = await db.get(TestRun, run_id)
    if run:
        await ensure_project_permission(
            db,
            current_user,
            run.project_id,
            PermissionResource.testing,
            PermissionAction.edit,
        )
    update_data = data.model_dump(exclude_unset=True)
    if "status" in update_data and update_data["status"] != TestRunResultStatus.not_run:
        update_data.setdefault("executed_at", datetime.now(UTC))
        update_data.setdefault("executed_by_id", current_user.id)
        next_status = getattr(update_data["status"], "value", update_data["status"])
        if next_status in {
            TestRunResultStatus.failed.value,
            TestRunResultStatus.blocked.value,
        } and run:
            await trigger_automations(
                db,
                run.project_id,
                "test_failed",
                f"test_run_result:{run_result.id}:{next_status}",
                current_user.id,
            )
    for field, value in update_data.items():
        setattr(run_result, field, getattr(value, "value", value))
    await db.flush()
    await db.refresh(run_result)
    return run_result


@router.post("/{run_id}/summary")
async def summarize_test_run(
    run_id: uuid.UUID,
    request: TestRunSummaryRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    result = await db.execute(
        select(TestRun).options(selectinload(TestRun.results)).where(TestRun.id == run_id)
    )
    run = result.scalar_one_or_none()
    if not run:
        raise HTTPException(status_code=404, detail="测试执行不存在")

    await ensure_project_permission(
        db,
        current_user,
        run.project_id,
        PermissionResource.testing,
        PermissionAction.view,
    )
    result_lines = [
        f"- {item.test_case_id or item.work_item_id}: {item.status}"
        + (f"，实际结果：{item.actual_result}" if item.actual_result else "")
        + (f"，失败分析：{item.failure_analysis}" if item.failure_analysis else "")
        for item in run.results
    ]
    prompt = (
        "请为以下测试运行生成中文质量摘要，包含通过率判断、失败聚类、发布风险、"
        "阻塞点和下一步建议。"
        f"\n是否包含风险：{request.include_risks}"
        f"\n是否包含建议：{request.include_recommendations}"
        f"\n测试运行：{run.name}"
        f"\n描述：{run.description or '无'}"
        f"\n结果：\n{chr(10).join(result_lines) if result_lines else '暂无执行结果'}"
    )
    summary = await ai_service.chat([{"role": "user", "content": prompt}])
    run.summary = summary
    await db.flush()
    return {"run_id": run_id, "summary": summary}
