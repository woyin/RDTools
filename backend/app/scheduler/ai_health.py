"""Proactive AI health analysis scheduler.

Runs daily to analyze project health and push notifications for risks.
Uses the existing AIService and notification infrastructure.
"""

from __future__ import annotations

import json
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.context import ai_context_manager
from app.ai.service import AIService
from app.core.database import async_session
from app.core.observability.logging import get_logger
from app.models.notification import Notification, NotificationStatus
from app.models.project import Project

logger = get_logger("app.scheduler.ai_health")


async def run_daily_health_analysis(
    *,
    db: AsyncSession | None = None,
    project_id: uuid.UUID | None = None,
) -> int:
    """Analyze active projects and generate health alerts.

    A durable worker passes its job session so notifications and job completion
    commit atomically. The no-argument form remains available to existing callers.
    """
    if db is not None:
        return await _run_daily_health_analysis(db, project_id)
    async with async_session() as session:
        created = await _run_daily_health_analysis(session, project_id)
        await session.commit()
    return created


async def _run_daily_health_analysis(
    db: AsyncSession, project_id: uuid.UUID | None
) -> int:
    alerts_created = 0
    logger.info("Starting daily AI health analysis")

    conditions = [Project.status == "active"]
    if project_id is not None:
        conditions.append(Project.id == project_id)
    result = await db.execute(select(Project).where(*conditions))
    projects = result.scalars().all()

    service = AIService()

    for project in projects:
        try:
            # Build project context
            ctx = await ai_context_manager.get_project_context(db, project.id)
            ctx_json = json.dumps(ctx, ensure_ascii=False, default=str)

            # Use AI to detect risks
            risk_result = await service.detect_risks(ctx_json)

            # Extract high-severity risks
            risks = risk_result.get("risks", [])
            high_risks = [
                r for r in risks
                if isinstance(r, dict) and r.get("severity", "").lower() in ("high", "critical")
            ]

            if not high_risks:
                continue

            # Create notification for each high risk
            for risk in high_risks:
                title = risk.get("title", risk.get("description", "项目风险预警"))
                description = risk.get("description", "")
                recommendation = risk.get("recommendation", "")

                notification = Notification(
                    project_id=project.id,
                    recipient_id=None,  # broadcast to project
                    title=f"🤖 AI 风险预警: {title}",
                    message=(
                        f"项目: {project.name}\n"
                        f"风险: {description}\n"
                        f"建议: {recommendation}"
                    ),
                    channel="in_app",
                    status=NotificationStatus.pending.value,
                )
                db.add(notification)
                alerts_created += 1

            # Invalidate cache for next project
            ai_context_manager.invalidate(project.id)

        except Exception as exc:
            logger.warning(
                "AI health analysis failed for project %s: %s",
                project.id,
                exc,
            )
            continue

    logger.info("Daily AI health analysis completed: %d alerts created", alerts_created)
    return alerts_created
