"""Issue service layer."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService
from app.automations.service import trigger_automations
from app.core.base_crud import crud_service
from app.core.workflows import ensure_workflow_transition
from app.issues.schemas import IssueCreate, IssueStatusUpdate, IssueTriageRequest, IssueUpdate
from app.models.issue import Issue, IssueStatus
from app.models.project import Project
from app.models.user import User
from app.models.workflow import WorkflowEntityType


class IssueService:

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self._crud = crud_service(Issue, db)

    async def get_issue(self, issue_id: uuid.UUID) -> Issue:
        return await self._crud.get(issue_id)

    async def list_issues(
        self,
        project_id: uuid.UUID | None = None,
        issue_type: str | None = None,
        status_filter: str | None = None,
        priority: str | None = None,
        assignee_id: uuid.UUID | None = None,
        skip: int = 0,
        limit: int = 100,
    ) -> list[Issue]:
        filters: dict = {}
        if issue_type is not None:
            filters["issue_type"] = issue_type
        if status_filter is not None:
            filters["status"] = status_filter
        if priority is not None:
            filters["priority"] = priority
        if assignee_id is not None:
            filters["assignee_id"] = assignee_id
        items, _ = await self._crud.list(
            project_id=project_id, skip=skip, limit=limit, filters=filters,
        )
        return items

    async def create_issue(self, data: IssueCreate, reporter_id: uuid.UUID) -> Issue:
        issue_key = await self._generate_issue_key(data.project_id)
        return await self._crud.create(data, issue_key=issue_key, reporter_id=reporter_id)

    async def update_issue(self, issue_id: uuid.UUID, data: IssueUpdate, current_user: User) -> Issue:
        issue = await self._crud.get(issue_id)
        update_data = data.model_dump(exclude_unset=True)
        if "status" in update_data:
            next_status = getattr(update_data["status"], "value", update_data["status"])
            await ensure_workflow_transition(
                self.db, current_user, issue.project_id,
                WorkflowEntityType.issue, issue.status, next_status,
            )
            await trigger_automations(
                self.db, issue.project_id, "status_changed",
                f"issue:{issue.id}:{issue.status}->{next_status}",
                current_user.id,
            )
        for field, value in update_data.items():
            setattr(issue, field, value)
        await self.db.flush()
        await self.db.refresh(issue)
        return issue

    async def update_status(self, issue_id: uuid.UUID, data: IssueStatusUpdate, current_user: User) -> Issue:
        issue = await self._crud.get(issue_id)
        await ensure_workflow_transition(
            self.db, current_user, issue.project_id,
            WorkflowEntityType.issue, issue.status, data.status.value,
        )
        await trigger_automations(
            self.db, issue.project_id, "status_changed",
            f"issue:{issue.id}:{issue.status}->{data.status.value}",
            current_user.id,
        )
        issue.status = data.status.value
        await self.db.flush()
        await self.db.refresh(issue)
        return issue

    async def delete_issue(self, issue_id: uuid.UUID) -> None:
        await self._crud.delete(issue_id)

    async def triage_issue(
        self,
        issue_id: uuid.UUID,
        request: IssueTriageRequest,
        current_user: User,
        ai_service: AIService,
    ) -> tuple[str, Issue]:
        issue = await self._crud.get(issue_id)
        prompt = (
            "请对以下研发 Issue 进行中文 AI 分诊，输出优先级判断、可能根因、处理建议、"
            "负责人协作建议和风险。"
            f"\n是否包含修复计划：{request.include_fix_plan}"
            f"\n是否包含测试计划：{request.include_test_plan}"
            f"\n编号：{issue.issue_key}"
            f"\n类型：{issue.issue_type}"
            f"\n摘要：{issue.summary}"
            f"\n描述：{issue.description or '无'}"
            f"\n优先级：{issue.priority}"
            f"\n严重级别：{issue.severity or '未指定'}"
            f"\n环境：{issue.environment or '未指定'}"
            f"\n复现步骤：{issue.reproduction_steps or '未提供'}"
            f"\n验收标准：{issue.acceptance_criteria or '未提供'}"
        )
        triage = await ai_service.chat([{"role": "user", "content": prompt}])
        issue.ai_triage = triage
        if issue.status == IssueStatus.open.value:
            await ensure_workflow_transition(
                self.db, current_user, issue.project_id,
                WorkflowEntityType.issue, issue.status, IssueStatus.triaged.value,
            )
            await trigger_automations(
                self.db, issue.project_id, "status_changed",
                f"issue:{issue.id}:{issue.status}->{IssueStatus.triaged.value}",
                current_user.id,
            )
            issue.status = IssueStatus.triaged.value
        await self.db.flush()
        await self.db.refresh(issue)
        return triage, issue

    async def _generate_issue_key(self, project_id: uuid.UUID) -> str:
        result = await self.db.execute(select(Project).where(Project.id == project_id))
        project = result.scalar_one_or_none()
        if not project:
            from app.core.base_crud import not_found_error
            raise not_found_error("项目")
        count_result = await self.db.execute(
            select(func.count(Issue.id)).where(Issue.project_id == project_id),
        )
        next_number = int(count_result.scalar_one() or 0) + 1
        return f"{project.key}-{next_number}"
