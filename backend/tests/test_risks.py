"""Risk management tests."""

import json
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.providers.base import AIProvider
from app.ai.service import AIService, get_ai_service
from app.main import app
from app.models.risk_alert import RiskAlert, RiskAlertStatus
from app.risks.service import RiskService


class MockProvider(AIProvider):
    def __init__(self, response: str = '{"risks": []}'):
        self.response = response

    async def chat_completion(self, messages, **kwargs):
        return self.response

    async def stream_completion(self, messages, **kwargs):
        yield self.response


RISKS_RESPONSE = json.dumps({
    "risks": [
        {
            "title": "Schedule delay risk",
            "description": "Sprint is behind schedule",
            "type": "schedule",
            "severity": "high",
            "probability": "medium",
            "evidence": "Only 30% of items completed",
            "suggested_action": "Re-prioritize remaining items",
        },
        {
            "title": "Resource shortage",
            "description": "Team member on leave",
            "type": "resource",
            "severity": "medium",
            "probability": "high",
            "evidence": "1 of 4 developers on PTO",
            "suggested_action": "Adjust sprint scope",
        },
    ]
})


# ---------------------------------------------------------------------------
# Service-level tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_detect_risks_from_sprints(db_session, seed_project):
    mock_ai = AIService(provider=MockProvider(RISKS_RESPONSE))
    svc = RiskService(db_session, ai_service=mock_ai)
    created = await svc.detect_risks_from_sprints(seed_project.id)

    assert len(created) == 2
    assert created[0].title == "Schedule delay risk"
    assert created[0].severity == "high"
    assert created[0].project_id == seed_project.id
    assert created[0].status == RiskAlertStatus.active.value


@pytest.mark.asyncio
async def test_detect_risks_no_ai_service(db_session, seed_project):
    svc = RiskService(db_session, ai_service=None)
    created = await svc.detect_risks_from_sprints(seed_project.id)
    assert created == []


@pytest.mark.asyncio
async def test_list_risks(db_session, seed_project):
    # Create a risk alert manually
    alert = RiskAlert(
        project_id=seed_project.id,
        risk_type="schedule",
        severity="high",
        title="Test Risk",
        description="A test risk",
        evidence="{}",
        status=RiskAlertStatus.active.value,
    )
    db_session.add(alert)
    await db_session.flush()

    svc = RiskService(db_session)
    risks = await svc.list_risks(seed_project.id)
    assert len(risks) >= 1
    assert risks[0].title == "Test Risk"


@pytest.mark.asyncio
async def test_acknowledge_risk(db_session, seed_project, seed_user):
    alert = RiskAlert(
        project_id=seed_project.id,
        risk_type="quality",
        severity="medium",
        title="Quality Risk",
        description="A quality issue",
        evidence="{}",
        status=RiskAlertStatus.active.value,
    )
    db_session.add(alert)
    await db_session.flush()

    svc = RiskService(db_session)
    updated = await svc.acknowledge_risk(alert.id, seed_user.id)
    assert updated is not None
    assert updated.status == RiskAlertStatus.acknowledged.value
    assert updated.acknowledged_by == seed_user.id


@pytest.mark.asyncio
async def test_acknowledge_risk_not_found(db_session):
    svc = RiskService(db_session)
    result = await svc.acknowledge_risk(uuid.uuid4(), uuid.uuid4())
    assert result is None


@pytest.mark.asyncio
async def test_dismiss_risk(db_session, seed_project):
    alert = RiskAlert(
        project_id=seed_project.id,
        risk_type="scope",
        severity="low",
        title="Scope Risk",
        description="Scope creep",
        evidence="{}",
        status=RiskAlertStatus.active.value,
    )
    db_session.add(alert)
    await db_session.flush()

    svc = RiskService(db_session)
    updated = await svc.dismiss_risk(alert.id)
    assert updated is not None
    assert updated.status == RiskAlertStatus.dismissed.value


@pytest.mark.asyncio
async def test_dismiss_risk_not_found(db_session):
    svc = RiskService(db_session)
    result = await svc.dismiss_risk(uuid.uuid4())
    assert result is None


@pytest.mark.asyncio
async def test_get_dashboard(db_session, seed_project):
    # Create several risk alerts
    for i, severity in enumerate(["high", "medium", "low"]):
        alert = RiskAlert(
            project_id=seed_project.id,
            risk_type="schedule" if i % 2 == 0 else "resource",
            severity=severity,
            title=f"Risk {i}",
            description=f"Description {i}",
            evidence="{}",
            status=RiskAlertStatus.active.value if i < 2 else RiskAlertStatus.dismissed.value,
        )
        db_session.add(alert)
    await db_session.flush()

    svc = RiskService(db_session)
    dashboard = await svc.get_dashboard(seed_project.id)

    assert dashboard["total_risks"] == 3
    assert dashboard["active_risks"] == 2
    assert dashboard["dismissed_risks"] == 1
    assert "high" in dashboard["risks_by_severity"]
    assert len(dashboard["top_risks"]) <= 5


# ---------------------------------------------------------------------------
# Router-level tests
# ---------------------------------------------------------------------------


def _override_ai_service_for_risks():
    return AIService(provider=MockProvider(RISKS_RESPONSE))


@pytest.mark.asyncio
async def test_list_risks_endpoint(app_client, seed_project, db_session):
    # Seed a risk
    alert = RiskAlert(
        project_id=seed_project.id,
        risk_type="schedule",
        severity="high",
        title="Endpoint Test Risk",
        description="test",
        evidence="{}",
        status=RiskAlertStatus.active.value,
    )
    db_session.add(alert)
    await db_session.flush()

    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        resp = await client.get(f"/api/v1/projects/{seed_project.id}/risks")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    assert any(r["title"] == "Endpoint Test Risk" for r in data)


@pytest.mark.asyncio
async def test_risk_dashboard_endpoint(app_client, seed_project):
    app.dependency_overrides[get_ai_service] = _override_ai_service_for_risks
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app_client), base_url="http://test"
        ) as client:
            resp = await client.post(f"/api/v1/projects/{seed_project.id}/risk-dashboard")
    finally:
        app.dependency_overrides.pop(get_ai_service, None)

    assert resp.status_code == 200
    data = resp.json()
    assert data["project_id"] == str(seed_project.id)
    assert "total_risks" in data
    assert "active_risks" in data
    assert "risks_by_severity" in data


@pytest.mark.asyncio
async def test_acknowledge_risk_endpoint(app_client, seed_project, db_session):
    alert = RiskAlert(
        project_id=seed_project.id,
        risk_type="quality",
        severity="medium",
        title="Ack Test Risk",
        description="test",
        evidence="{}",
        status=RiskAlertStatus.active.value,
    )
    db_session.add(alert)
    await db_session.flush()

    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        resp = await client.put(f"/api/v1/projects/risks/{alert.id}/acknowledge")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "acknowledged"


@pytest.mark.asyncio
async def test_dismiss_risk_endpoint(app_client, seed_project, db_session):
    alert = RiskAlert(
        project_id=seed_project.id,
        risk_type="scope",
        severity="low",
        title="Dismiss Test Risk",
        description="test",
        evidence="{}",
        status=RiskAlertStatus.active.value,
    )
    db_session.add(alert)
    await db_session.flush()

    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        resp = await client.put(f"/api/v1/projects/risks/{alert.id}/dismiss")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "dismissed"


@pytest.mark.asyncio
async def test_acknowledge_not_found(app_client):
    fake_id = uuid.uuid4()
    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        resp = await client.put(f"/api/v1/projects/risks/{fake_id}/acknowledge")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_dismiss_not_found(app_client):
    fake_id = uuid.uuid4()
    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://test"
    ) as client:
        resp = await client.put(f"/api/v1/projects/risks/{fake_id}/dismiss")
    assert resp.status_code == 404
