"""Traceability router for requirement-to-delivery coverage."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService, get_ai_service
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.issue import Issue
from app.models.project import Project
from app.models.requirement import Requirement
from app.models.test_case import TestCase
from app.models.test_run import TestRunResult
from app.models.user import User

router = APIRouter(prefix="/traceability", tags=["追踪矩阵"])


def _coverage_status(
    linked_cases: list[TestCase],
    linked_issues: list[Issue],
    failed_results: list[TestRunResult],
) -> str:
    """Coverage bucket for one requirement's matrix row."""
    if failed_results or linked_issues:
        return "at_risk"
    return "covered" if linked_cases else "uncovered"


def _requirement_row(
    req: Requirement,
    cases_by_req: dict[uuid.UUID, list[TestCase]],
    issues_by_req: dict[uuid.UUID, list[Issue]],
    results_by_case: dict[uuid.UUID, list[TestRunResult]],
) -> dict:
    """One matrix row summarizing a requirement's coverage."""
    linked_cases = cases_by_req.get(req.id, [])
    linked_issues = issues_by_req.get(req.id, [])
    linked_results = [
        result
        for case in linked_cases
        for result in results_by_case.get(case.id, [])
    ]
    failed_results = [
        result for result in linked_results if result.status in {"failed", "blocked"}
    ]
    return {
        "requirement_id": req.id,
        "title": req.title,
        "type": req.type,
        "status": req.status,
        "priority": req.priority,
        "test_case_count": len(linked_cases),
        "issue_count": len(linked_issues),
        "test_result_count": len(linked_results),
        "failed_or_blocked_results": len(failed_results),
        "coverage_status": _coverage_status(linked_cases, linked_issues, failed_results),
    }


def _group_by_requirement(items: list, key_attr: str) -> dict[uuid.UUID, list]:
    grouped: dict[uuid.UUID, list] = {}
    for item in items:
        key = getattr(item, key_attr)
        if key:
            grouped.setdefault(key, []).append(item)
    return grouped


async def _build_requirement_matrix(db: AsyncSession, project_id: uuid.UUID) -> list[dict]:
    """Build the requirement traceability matrix for a project.

    Loads requirements, their linked test cases (+ run results), and issues in
    batched queries (no N+1), then returns one row per requirement with
    coverage, last-run, and issue-rollup summaries.
    """
    project_result = await db.execute(select(Project).where(Project.id == project_id))
    if not project_result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="项目不存在")

    req_result = await db.execute(
        select(Requirement)
        .where(Requirement.project_id == project_id)
        .order_by(Requirement.sort_order, Requirement.created_at)
    )
    requirements = list(req_result.scalars().all())
    if not requirements:
        return []

    req_ids = [req.id for req in requirements]
    case_result = await db.execute(
        select(TestCase).where(TestCase.requirement_id.in_(req_ids))
    )
    issue_result = await db.execute(
        select(Issue).where(Issue.requirement_id.in_(req_ids))
    )
    cases = list(case_result.scalars().all())
    issues = list(issue_result.scalars().all())

    case_ids = [case.id for case in cases]
    results = []
    if case_ids:
        result_result = await db.execute(
            select(TestRunResult).where(TestRunResult.test_case_id.in_(case_ids))
        )
        results = list(result_result.scalars().all())

    cases_by_req = _group_by_requirement(cases, "requirement_id")
    issues_by_req = _group_by_requirement(issues, "requirement_id")
    results_by_case = _group_by_requirement(results, "test_case_id")

    return [
        _requirement_row(req, cases_by_req, issues_by_req, results_by_case)
        for req in requirements
    ]


@router.get("/projects/{project_id}/requirements")
async def requirement_traceability(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.view
    )
    matrix = await _build_requirement_matrix(db, project_id)
    return {"project_id": project_id, "requirements": matrix}


@router.post("/projects/{project_id}/ai-gap-analysis")
async def ai_gap_analysis(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.view
    )
    matrix = await _build_requirement_matrix(db, project_id)
    prompt = (
        "请基于以下需求追踪矩阵生成中文缺口分析，指出未覆盖需求、存在失败/阻塞测试的需求、"
        "关联 Issue 较多的需求，以及发布前建议。"
        f"\n矩阵：{matrix}"
    )
    analysis = await ai_service.chat([{"role": "user", "content": prompt}])
    return {"project_id": project_id, "analysis": analysis, "requirements": matrix}
