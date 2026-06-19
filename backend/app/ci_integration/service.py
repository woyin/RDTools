"""CI/CD integration service — GitHub Actions / Jenkins webhook handling."""

from __future__ import annotations

import json
import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ci_integration.schemas import BuildStatusEvent
from app.models.integration import IntegrationEvent
from app.models.issue import Issue, IssuePriority, IssueSeverity, IssueStatus, IssueType

from app.core.observability.logging import get_logger

logger = get_logger("app.ci_integration")


class CIIntegrationService:
    @staticmethod
    def parse_github_actions(payload: dict) -> BuildStatusEvent:
        """Parse GitHub Actions workflow_run webhook into BuildStatusEvent."""
        workflow_run = payload.get("workflow_run", {})
        repo = payload.get("repository", {})
        return BuildStatusEvent(
            repo=repo.get("full_name", ""),
            branch=workflow_run.get("head_branch", ""),
            status=workflow_run.get("conclusion") or workflow_run.get("status", ""),
            commit=workflow_run.get("head_sha", ""),
            build_url=workflow_run.get("html_url", ""),
            duration=None,
        )

    @staticmethod
    def parse_jenkins(payload: dict) -> BuildStatusEvent:
        """Parse Jenkins build notification into BuildStatusEvent."""
        build = payload.get("build", {})
        scm = build.get("scm", {})
        return BuildStatusEvent(
            repo=scm.get("url", payload.get("repository", {}).get("url", "")),
            branch=scm.get("branch", ""),
            status=build.get("status", payload.get("build", {}).get("phase", "")),
            commit=scm.get("commit", ""),
            build_url=build.get("full_url", payload.get("build", {}).get("url", "")),
            duration=build.get("duration"),
        )

    async def handle_build_event(
        self,
        db: AsyncSession,
        integration_id: str,
        build_event: BuildStatusEvent,
    ) -> dict:
        """Record build event and optionally create an Issue on failure."""
        event = IntegrationEvent(
            integration_id=integration_id,
            event_type="build_completed",
            external_id=build_event.commit,
            payload=build_event.model_dump_json(),
            processed=True,
            result=json.dumps(build_event.model_dump()),
        )
        db.add(event)
        await db.flush()

        created_issue_id = None
        if build_event.status in ("failure", "FAILED", "failed"):
            integration_result = await db.execute(
                select(IntegrationEvent).where(
                    IntegrationEvent.integration_id == integration_id
                )
            )
            first_event = integration_result.scalars().first()
            project_id = None
            if first_event:
                from app.models.integration import Integration
                int_result = await db.execute(
                    select(Integration).where(Integration.id == integration_id)
                )
                integration = int_result.scalar_one_or_none()
                if integration:
                    project_id = integration.project_id

            if project_id:
                issue = Issue(
                    project_id=project_id,
                    issue_key=f"BUILD-{uuid.uuid4().hex[:6].upper()}",
                    issue_type=IssueType.bug.value,
                    summary=f"构建失败: {build_event.repo} ({build_event.branch})",
                    description=(
                        f"构建失败详情:\n"
                        f"- 仓库: {build_event.repo}\n"
                        f"- 分支: {build_event.branch}\n"
                        f"- 提交: {build_event.commit}\n"
                        f"- 状态: {build_event.status}\n"
                        f"- 构建链接: {build_event.build_url}"
                    ),
                    status=IssueStatus.open.value,
                    priority=IssuePriority.high.value,
                    severity=IssueSeverity.major.value,
                    reporter_id=project_id,  # Will be overridden if we have a system user
                )
                db.add(issue)
                await db.flush()
                await db.refresh(issue)
                created_issue_id = str(issue.id)

        return {
            "build_status": build_event.status,
            "commit": build_event.commit,
            "issue_created": created_issue_id,
        }
