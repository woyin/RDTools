"""Analytics router for cross-process project health."""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService, get_ai_service
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.approval import ApprovalRequest
from app.models.project import Project
from app.models.release import Release
from app.models.test_case import TestCase
from app.models.test_run import TestRun, TestRunResult
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.models.work_item import WorkItem

router = APIRouter(prefix="/analytics", tags=["研发度量"])


async def _ensure_project(db: AsyncSession, project_id: uuid.UUID) -> Project:
    result = await db.execute(select(Project).where(Project.id == project_id))
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")
    return project


async def _count_by(
    db: AsyncSession,
    model,
    field,
    project_id: uuid.UUID,
    *,
    kind_required: bool = False,
    bug_only: bool = False,
) -> dict[str, int]:
    stmt = select(field, func.count(model.id)).where(model.project_id == project_id)
    if kind_required:
        # JR-M08: requirement status rollups cover requirement-kind items only.
        stmt = stmt.where(model.requirement_kind.is_not(None))
    if bug_only:
        # JR-M06: defect rollups cover bug-type work items only
        # (JR-M05 folded issues into work items).
        stmt = stmt.where(model.type == "bug")
    result = await db.execute(stmt.group_by(field))
    return {str(key): int(value) for key, value in result.all()}


@router.get("/projects/{project_id}/overview")
async def project_overview(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.view
    )
    project = await _ensure_project(db, project_id)

    # JR-M08: requirement work items carry requirement_kind.
    requirement_total = await db.scalar(
        select(func.count(WorkItem.id)).where(
            WorkItem.project_id == project_id,
            WorkItem.requirement_kind.is_not(None),
        )
    )
    covered_requirements = await db.scalar(
        select(func.count(func.distinct(TestCase.work_item_id))).where(
            TestCase.project_id == project_id,
            TestCase.work_item_id.is_not(None),
        )
    )
    test_result_counts = await db.execute(
        select(TestRunResult.status, func.count(TestRunResult.id))
        .join(TestRun, TestRunResult.run_id == TestRun.id)
        .where(TestRun.project_id == project_id)
        .group_by(TestRunResult.status)
    )

    return {
        "project": {
            "id": project.id,
            "name": project.name,
            "key": project.key,
            "status": project.status,
        },
        "requirements": {
            "total": int(requirement_total or 0),
            "covered_by_tests": int(covered_requirements or 0),
            "by_status": await _count_by(
                db, WorkItem, WorkItem.status, project_id, kind_required=True
            ),
        },
        "issues": {
            # JR-M06: 缺陷 = type=bug 的工作事项（M05 已把 issues 并入
            # work_items）；by_type 退化为单值 {"bug": N} 以保持响应形状。
            "by_status": await _count_by(
                db, WorkItem, WorkItem.status, project_id, bug_only=True
            ),
            "by_priority": await _count_by(
                db, WorkItem, WorkItem.priority, project_id, bug_only=True
            ),
            "by_type": {
                "bug": int(
                    await db.scalar(
                        select(func.count(WorkItem.id)).where(
                            WorkItem.project_id == project_id,
                            WorkItem.type == "bug",
                        )
                    )
                    or 0
                )
            },
        },
        "testing": {
            "cases_by_status": await _count_by(db, TestCase, TestCase.status, project_id),
            "runs_by_status": await _count_by(db, TestRun, TestRun.status, project_id),
            "results_by_status": {str(key): int(value) for key, value in test_result_counts.all()},
        },
        "releases": {
            "by_status": await _count_by(db, Release, Release.status, project_id),
        },
        "approvals": {
            "by_status": await _count_by(db, ApprovalRequest, ApprovalRequest.status, project_id),
        },
    }


@router.post("/projects/{project_id}/ai-insights")
async def project_ai_insights(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    overview = await project_overview(project_id, db, current_user)
    prompt = (
        "请基于以下研发项目度量生成中文管理洞察，包含项目健康度、主要风险、"
        "需求-测试覆盖情况、缺陷风险、发布门禁建议和下一步行动。"
        f"\n数据：{overview}"
    )
    insights = await ai_service.chat([{"role": "user", "content": prompt}])
    return {"project_id": project_id, "insights": insights, "overview": overview}
