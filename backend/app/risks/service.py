"""Risk management service."""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.observability.logging import get_logger

logger = get_logger("app.risks.service")

from app.ai.context import ai_context_manager
from app.ai.service import AIService
from app.models.risk_alert import RiskAlert, RiskAlertStatus


class RiskService:
    """Business logic for risk detection and management."""

    def __init__(self, db: AsyncSession, ai_service: AIService | None = None) -> None:
        self.db = db
        self.ai_service = ai_service

    # ------------------------------------------------------------------
    # Detection
    # ------------------------------------------------------------------

    async def detect_risks_from_sprints(self, project_id: uuid.UUID) -> list[RiskAlert]:
        """Use AI to detect risks from project context and persist alerts."""
        ctx = await ai_context_manager.get_project_context(self.db, project_id)
        context_json = json.dumps(ctx, ensure_ascii=False)

        ai_result: dict[str, Any] = {}
        if self.ai_service:
            ai_result = await self.ai_service.detect_risks(context_json)

        risks_data = ai_result.get("risks", [])
        created: list[RiskAlert] = []

        for r in risks_data:
            alert = RiskAlert(
                project_id=project_id,
                risk_type=r.get("type", "schedule"),
                severity=r.get("severity", "medium"),
                title=r.get("title", "Detected Risk"),
                description=r.get("description", ""),
                evidence=json.dumps(r.get("evidence", ""), ensure_ascii=False),
                suggested_action=r.get("suggested_action"),
                status=RiskAlertStatus.active.value,
            )
            self.db.add(alert)
            created.append(alert)

        await self.db.flush()
        return created

    # ------------------------------------------------------------------
    # CRUD helpers
    # ------------------------------------------------------------------

    async def list_risks(self, project_id: uuid.UUID) -> list[RiskAlert]:
        result = await self.db.execute(
            select(RiskAlert)
            .where(RiskAlert.project_id == project_id)
            .order_by(RiskAlert.created_at.desc())
        )
        return list(result.scalars().all())

    async def get_risk(self, risk_id: uuid.UUID) -> RiskAlert | None:
        result = await self.db.execute(
            select(RiskAlert).where(RiskAlert.id == risk_id)
        )
        return result.scalar_one_or_none()

    async def acknowledge_risk(
        self, risk_id: uuid.UUID, user_id: uuid.UUID
    ) -> RiskAlert | None:
        risk = await self.get_risk(risk_id)
        if not risk:
            return None
        risk.status = RiskAlertStatus.acknowledged.value
        risk.acknowledged_by = user_id
        await self.db.flush()
        await self.db.refresh(risk)
        return risk

    async def dismiss_risk(self, risk_id: uuid.UUID) -> RiskAlert | None:
        risk = await self.get_risk(risk_id)
        if not risk:
            return None
        risk.status = RiskAlertStatus.dismissed.value
        await self.db.flush()
        await self.db.refresh(risk)
        return risk

    async def get_dashboard(self, project_id: uuid.UUID) -> dict[str, Any]:
        """Build a risk dashboard for a project."""
        risks = await self.list_risks(project_id)

        active = [r for r in risks if r.status == RiskAlertStatus.active.value]
        acknowledged = [r for r in risks if r.status == RiskAlertStatus.acknowledged.value]
        resolved = [r for r in risks if r.status == RiskAlertStatus.resolved.value]
        dismissed = [r for r in risks if r.status == RiskAlertStatus.dismissed.value]

        by_severity: dict[str, int] = {}
        by_type: dict[str, int] = {}
        for r in risks:
            by_severity[r.severity] = by_severity.get(r.severity, 0) + 1
            by_type[r.risk_type] = by_type.get(r.risk_type, 0) + 1

        # Sort active risks by severity for top_risks
        severity_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        sorted_active = sorted(active, key=lambda r: severity_order.get(r.severity, 4))
        top_risks = sorted_active[:5]

        return {
            "project_id": project_id,
            "total_risks": len(risks),
            "active_risks": len(active),
            "acknowledged_risks": len(acknowledged),
            "resolved_risks": len(resolved),
            "dismissed_risks": len(dismissed),
            "risks_by_severity": by_severity,
            "risks_by_type": by_type,
            "top_risks": top_risks,
        }
