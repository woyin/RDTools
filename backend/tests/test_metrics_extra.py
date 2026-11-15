"""Extra coverage tests for ``app.metrics.router`` and ``app.metrics.cicd_metrics``.

These tests exercise every endpoint handler body in the metrics router (with
calculator dependencies stubbed so no AI/network or heavy computation runs)
and drive the CI/CD metrics calculator against a real in-memory SQLite DB.
"""

from __future__ import annotations

import json
import sys
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.metrics import router as metrics_router
from app.metrics.cicd_metrics import CICDMetricsCalculator
from app.models.integration import Integration, IntegrationEvent
from app.models.project import Project
from app.models.release import Release
from app.models.sprint import Sprint
from app.models.user import User


def _client(app):
    transport = httpx.ASGITransport(app=app)
    # Routers are mounted under API_PREFIX ("/api/v1") in app.main.
    return httpx.AsyncClient(transport=transport, base_url="http://testserver/api/v1")


async def _add_sprint(db_session, project_id):
    sprint = Sprint(project_id=project_id, name="S1", status="active")
    db_session.add(sprint)
    await db_session.flush()
    return sprint


def _stub_class(method_values: dict):
    """Build a stub calculator class whose async methods return canned values."""

    cls = type("StubCalc", (), {})

    def _init(self, *args, **kwargs):
        self.init_args = args

    cls.__init__ = _init
    for method, value in method_values.items():

        async def _method(self, *args, _value=value, **kwargs):
            return _value

        setattr(cls, method, _method)
    return cls


class TestMetricsRouterEndpoints:
    """Hit every metrics endpoint so each handler body is executed."""

    @pytest.mark.asyncio
    async def test_work_item_cycle_time_with_hours(
        self, app_client, seed_project, monkeypatch
    ):
        stub = _stub_class({"calculate_for_work_item": 48.0})
        monkeypatch.setattr(metrics_router, "CycleTimeCalculator", stub)
        async with _client(app_client) as client:
            item_id = uuid.uuid4()
            resp = await client.get(f"/metrics/work-items/{item_id}/cycle-time")
        assert resp.status_code == 200
        body = resp.json()
        assert body["work_item_id"] == str(item_id)
        assert body["cycle_time_hours"] == 48.0
        assert body["cycle_time_days"] == 2.0

    @pytest.mark.asyncio
    async def test_work_item_cycle_time_none(
        self, app_client, seed_project, monkeypatch
    ):
        stub = _stub_class({"calculate_for_work_item": None})
        monkeypatch.setattr(metrics_router, "CycleTimeCalculator", stub)
        async with _client(app_client) as client:
            resp = await client.get(f"/metrics/work-items/{uuid.uuid4()}/cycle-time")
        assert resp.status_code == 200
        assert resp.json()["cycle_time_days"] is None

    @pytest.mark.asyncio
    async def test_project_cycle_time(self, app_client, seed_project, monkeypatch):
        payload = {"average_hours": 12.0}
        stub = _stub_class({"calculate_for_project": payload})
        monkeypatch.setattr(metrics_router, "CycleTimeCalculator", stub)
        async with _client(app_client) as client:
            resp = await client.get(f"/metrics/projects/{seed_project.id}/cycle-time")
        assert resp.status_code == 200
        assert resp.json() == payload

    @pytest.mark.asyncio
    async def test_project_lead_time(self, app_client, seed_project, monkeypatch):
        payload = {"median_hours": 20.0}
        stub = _stub_class({"calculate_for_project": payload})
        monkeypatch.setattr(metrics_router, "LeadTimeCalculator", stub)
        async with _client(app_client) as client:
            resp = await client.get(
                f"/metrics/projects/{seed_project.id}/lead-time?days=7"
            )
        assert resp.status_code == 200
        assert resp.json() == payload

    @pytest.mark.asyncio
    async def test_project_throughput(self, app_client, seed_project, monkeypatch):
        payload = {"series": [{"date": "2024-01-01", "count": 3}]}
        stub = _stub_class({"calculate_for_project": payload})
        monkeypatch.setattr(metrics_router, "ThroughputCalculator", stub)
        async with _client(app_client) as client:
            resp = await client.get(
                f"/metrics/projects/{seed_project.id}/throughput?period=week"
            )
        assert resp.status_code == 200
        assert resp.json() == payload

    @pytest.mark.asyncio
    async def test_project_wip(self, app_client, seed_project, monkeypatch):
        payload = {"in_progress": 2}
        stub = _stub_class({"get_wip_status": payload})
        monkeypatch.setattr(metrics_router, "WIPCalculator", stub)
        async with _client(app_client) as client:
            resp = await client.get(f"/metrics/projects/{seed_project.id}/wip")
        assert resp.status_code == 200
        assert resp.json() == payload

    @pytest.mark.asyncio
    async def test_project_bottlenecks(self, app_client, seed_project, monkeypatch):
        payload = {"bottlenecks": ["review"]}
        stub = _stub_class({"detect_bottlenecks": payload})
        monkeypatch.setattr(metrics_router, "WIPCalculator", stub)
        async with _client(app_client) as client:
            resp = await client.get(f"/metrics/projects/{seed_project.id}/bottlenecks")
        assert resp.status_code == 200
        assert resp.json() == payload

    @pytest.mark.asyncio
    async def test_project_dora(self, app_client, seed_project, monkeypatch):
        payload = {"deployment_frequency": {"per_day": 1.0}}
        stub = _stub_class({"calculate": payload})
        monkeypatch.setattr(metrics_router, "DORACalculator", stub)
        async with _client(app_client) as client:
            resp = await client.get(f"/metrics/projects/{seed_project.id}/dora")
        assert resp.status_code == 200
        assert resp.json() == payload

    @pytest.mark.asyncio
    async def test_sprint_velocity(self, app_client, seed_project, monkeypatch):
        payload = {"planned": 10, "completed": 8}
        stub = _stub_class({"get_sprint_velocity": payload})
        monkeypatch.setattr(metrics_router, "SprintVelocityCalculator", stub)
        async with _client(app_client) as client:
            resp = await client.get(f"/metrics/sprints/{uuid.uuid4()}/velocity")
        assert resp.status_code == 200
        assert resp.json() == payload

    @pytest.mark.asyncio
    async def test_velocity_trend(self, app_client, seed_project, monkeypatch):
        payload = {"trend": [1, 2, 3]}
        stub = _stub_class({"get_velocity_trend": payload})
        monkeypatch.setattr(metrics_router, "SprintVelocityCalculator", stub)
        async with _client(app_client) as client:
            resp = await client.get(
                f"/metrics/projects/{seed_project.id}/velocity-trend?sprints=3"
            )
        assert resp.status_code == 200
        assert resp.json() == payload

    @pytest.mark.asyncio
    async def test_burndown(self, app_client, seed_project, monkeypatch):
        payload = {"days": [1, 2], "remaining": [10, 5]}
        stub = _stub_class({"get_burndown": payload})
        monkeypatch.setattr(metrics_router, "SprintVelocityCalculator", stub)
        async with _client(app_client) as client:
            resp = await client.get(f"/metrics/sprints/{uuid.uuid4()}/burndown")
        assert resp.status_code == 200
        assert resp.json() == payload

    @pytest.mark.asyncio
    async def test_team_health(self, app_client, seed_project, monkeypatch):
        payload = {"workload_balance": 0.9}
        stub = _stub_class({"calculate": payload})
        monkeypatch.setattr(metrics_router, "TeamHealthCalculator", stub)
        async with _client(app_client) as client:
            resp = await client.get(f"/metrics/teams/{uuid.uuid4()}/health")
        assert resp.status_code == 200
        assert resp.json() == payload

    @pytest.mark.asyncio
    async def test_quality_trends(self, app_client, seed_project, monkeypatch):
        payload = {"defect_trend": []}
        stub = _stub_class({"calculate": payload})
        monkeypatch.setattr(metrics_router, "QualityTrendsCalculator", stub)
        async with _client(app_client) as client:
            resp = await client.get(
                f"/metrics/projects/{seed_project.id}/quality-trends"
            )
        assert resp.status_code == 200
        assert resp.json() == payload

    @pytest.mark.asyncio
    async def test_anomalies_with_ai_service(
        self, app_client, seed_project, monkeypatch
    ):
        payload = {"anomalies": []}
        stub = _stub_class({"detect": payload})
        monkeypatch.setattr(metrics_router, "AnomalyDetector", stub)
        monkeypatch.setattr(metrics_router, "get_ai_service", lambda: object())
        async with _client(app_client) as client:
            resp = await client.get(f"/metrics/projects/{seed_project.id}/anomalies")
        assert resp.status_code == 200
        assert resp.json() == payload

    @pytest.mark.asyncio
    async def test_anomalies_ai_service_unavailable(
        self, app_client, seed_project, monkeypatch
    ):
        payload = {"anomalies": []}
        stub = _stub_class({"detect": payload})

        def _raise():
            raise RuntimeError("no ai configured")

        monkeypatch.setattr(metrics_router, "AnomalyDetector", stub)
        monkeypatch.setattr(metrics_router, "get_ai_service", _raise)
        async with _client(app_client) as client:
            resp = await client.get(f"/metrics/projects/{seed_project.id}/anomalies")
        assert resp.status_code == 200
        assert resp.json() == payload

    @pytest.mark.asyncio
    async def test_sprint_prediction_with_ai(
        self, app_client, db_session, seed_project, monkeypatch
    ):
        sprint = await _add_sprint(db_session, seed_project.id)
        payload = {"probability": 0.87}
        stub = _stub_class({"predict_sprint_completion": payload})
        monkeypatch.setattr(metrics_router, "PredictionEngine", stub)
        monkeypatch.setattr(metrics_router, "get_ai_service", lambda: object())
        async with _client(app_client) as client:
            resp = await client.get(f"/metrics/sprints/{sprint.id}/prediction")
        assert resp.status_code == 200
        assert resp.json() == payload

    @pytest.mark.asyncio
    async def test_sprint_prediction_ai_unavailable(
        self, app_client, db_session, seed_project, monkeypatch
    ):
        sprint = await _add_sprint(db_session, seed_project.id)
        payload = {"probability": 0.5}
        stub = _stub_class({"predict_sprint_completion": payload})

        def _raise():
            raise RuntimeError("no ai configured")

        monkeypatch.setattr(metrics_router, "PredictionEngine", stub)
        monkeypatch.setattr(metrics_router, "get_ai_service", _raise)
        async with _client(app_client) as client:
            resp = await client.get(f"/metrics/sprints/{sprint.id}/prediction")
        assert resp.status_code == 200
        assert resp.json() == payload

    @pytest.mark.asyncio
    async def test_sprint_prediction_requires_project_view(
        self, app_client, db_session, monkeypatch
    ):
        outsider = User(
            username=f"outsider-{uuid.uuid4().hex[:8]}",
            email=f"{uuid.uuid4().hex[:8]}@example.test",
        )
        db_session.add(outsider)
        await db_session.flush()
        hidden = Project(
            name="Hidden", key=f"H{uuid.uuid4().hex[:6].upper()}", owner_id=outsider.id
        )
        db_session.add(hidden)
        await db_session.flush()
        sprint = await _add_sprint(db_session, hidden.id)
        stub = _stub_class({"predict_sprint_completion": {"probability": 0.9}})
        monkeypatch.setattr(metrics_router, "PredictionEngine", stub)
        monkeypatch.setattr(metrics_router, "get_ai_service", lambda: object())
        async with _client(app_client) as client:
            resp = await client.get(f"/metrics/sprints/{sprint.id}/prediction")
        assert resp.status_code == 403

    @pytest.mark.asyncio
    async def test_sprint_prediction_unknown_sprint(self, app_client, seed_project):
        async with _client(app_client) as client:
            resp = await client.get(f"/metrics/sprints/{uuid.uuid4()}/prediction")
        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_delivery_prediction_with_ai(
        self, app_client, seed_project, monkeypatch
    ):
        payload = {"eta_days": 12}
        stub = _stub_class({"predict_project_delivery": payload})
        monkeypatch.setattr(metrics_router, "PredictionEngine", stub)
        monkeypatch.setattr(metrics_router, "get_ai_service", lambda: object())
        async with _client(app_client) as client:
            resp = await client.get(
                f"/metrics/projects/{seed_project.id}/delivery-prediction"
            )
        assert resp.status_code == 200
        assert resp.json() == payload

    @pytest.mark.asyncio
    async def test_delivery_prediction_ai_unavailable(
        self, app_client, seed_project, monkeypatch
    ):
        payload = {"eta_days": None}
        stub = _stub_class({"predict_project_delivery": payload})

        def _raise():
            raise RuntimeError("no ai configured")

        monkeypatch.setattr(metrics_router, "PredictionEngine", stub)
        monkeypatch.setattr(metrics_router, "get_ai_service", _raise)
        async with _client(app_client) as client:
            resp = await client.get(
                f"/metrics/projects/{seed_project.id}/delivery-prediction"
            )
        assert resp.status_code == 200
        assert resp.json() == payload

    @pytest.mark.asyncio
    async def test_check_alerts(self, app_client, seed_project, monkeypatch):
        triggered = [{"alert": "wip_limit", "value": 12}]
        stub = _stub_class({"check_and_notify": triggered})
        monkeypatch.setattr(metrics_router, "AlertEngine", stub)
        async with _client(app_client) as client:
            resp = await client.post(
                f"/metrics/projects/{seed_project.id}/check-alerts"
            )
        assert resp.status_code == 200
        body = resp.json()
        assert body["project_id"] == str(seed_project.id)
        assert body["alerts_triggered"] == 1
        assert body["details"] == triggered

    @pytest.mark.asyncio
    async def test_project_dashboard(self, app_client, seed_project, monkeypatch):
        cached = {"avg": 1.0}
        cache_stub = _stub_class({"get_or_compute": cached})
        wip_stub = _stub_class(
            {"get_wip_status": {"in_progress": 1}, "detect_bottlenecks": {"hot": []}}
        )
        monkeypatch.setattr(metrics_router, "MetricsCache", cache_stub)
        monkeypatch.setattr(metrics_router, "WIPCalculator", wip_stub)
        async with _client(app_client) as client:
            resp = await client.get(f"/metrics/projects/{seed_project.id}/dashboard")
        assert resp.status_code == 200
        body = resp.json()
        assert body["project_id"] == str(seed_project.id)
        assert body["period_days"] == 30
        assert body["cycle_time"] == cached
        assert body["lead_time"] == cached
        assert body["throughput"] == cached
        assert body["wip"] == {"in_progress": 1}
        assert body["bottlenecks"] == {"hot": []}

    @pytest.mark.asyncio
    async def test_git_metrics(self, app_client, seed_project, monkeypatch):
        payload = {"code_review": {"review_count": 0}}
        stub = _stub_class({"calculate": payload})
        monkeypatch.setattr(metrics_router, "GitMetricsCalculator", stub)
        async with _client(app_client) as client:
            resp = await client.get(f"/metrics/projects/{seed_project.id}/git-metrics")
        assert resp.status_code == 200
        assert resp.json() == payload

    @pytest.mark.asyncio
    async def test_cicd_metrics_endpoint(self, app_client, seed_project, monkeypatch):
        payload = {"builds": {"total_builds": 0}}
        stub = _stub_class({"calculate": payload})
        monkeypatch.setattr(metrics_router, "CICDMetricsCalculator", stub)
        async with _client(app_client) as client:
            resp = await client.get(f"/metrics/projects/{seed_project.id}/cicd-metrics")
        assert resp.status_code == 200
        assert resp.json() == payload


# ---------------------------------------------------------------------------
# CICDMetricsCalculator unit tests (real DB)
# ---------------------------------------------------------------------------


def _naive_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


async def _seed_integration(db_session, project_id, itype="jenkins", enabled=True):
    integration = Integration(
        project_id=project_id,
        integration_type=itype,
        name=f"ci-{itype}",
        webhook_token=uuid.uuid4().hex + uuid.uuid4().hex[:8],
        enabled=enabled,
    )
    db_session.add(integration)
    await db_session.flush()
    await db_session.refresh(integration)
    return integration


async def _seed_event(db_session, integration_id, event_type, created_at, **kwargs):
    event = IntegrationEvent(
        integration_id=integration_id,
        event_type=event_type,
        created_at=created_at,
        **kwargs,
    )
    db_session.add(event)
    await db_session.flush()
    return event


class TestCICDMetricsCalculatorExtra:
    @pytest.mark.asyncio
    async def test_calculate_no_integrations(self, db_session, seed_project):
        calc = CICDMetricsCalculator(db_session)
        result = await calc.calculate(seed_project.id, days=30)

        assert result["project_id"] == str(seed_project.id)
        assert result["period_days"] == 30
        builds = result["builds"]
        assert builds["total_builds"] == 0
        assert builds["success_rate_pct"] is None
        assert builds["avg_duration_minutes"] is None
        assert builds["daily"] == []
        assert builds["summary"] is None
        deployments = result["deployments"]
        assert deployments["total_deployments"] == 0
        assert deployments["from_releases"] == 0
        assert deployments["from_events"] == 0

    @pytest.mark.asyncio
    async def test_build_metrics_full_flow(self, db_session, seed_project):
        integration = await _seed_integration(db_session, seed_project.id)
        # Anchor to noon so the seeded events (+50min) never straddle a UTC
        # midnight boundary, which would split the daily bucket and make this
        # test depend on the time of day it runs.
        base = (_naive_now() - timedelta(days=1)).replace(
            hour=12, minute=0, second=0, microsecond=0
        )

        # b1: started then completed successfully (duration 10 min)
        await _seed_event(
            db_session, integration.id, "build_started", base, external_id="b1"
        )
        await _seed_event(
            db_session,
            integration.id,
            "build_completed",
            base + timedelta(minutes=10),
            external_id="b1",
            payload=json.dumps({"status": "success"}),
        )
        # b2: ids carried in payload, failed status
        await _seed_event(
            db_session,
            integration.id,
            "build_started",
            base + timedelta(minutes=20),
            external_id=None,
            payload=json.dumps({"build_id": "b2"}),
        )
        await _seed_event(
            db_session,
            integration.id,
            "build_completed",
            base + timedelta(minutes=25),
            external_id=None,
            payload=json.dumps({"build_id": "b2", "status": "Failed"}),
        )
        # malformed JSON payload -> treated as empty payload (failed build)
        await _seed_event(
            db_session,
            integration.id,
            "build_completed",
            base + timedelta(minutes=30),
            external_id="b-unknown",
            payload="{not-json",
        )
        # b3 started but never completed -> running
        await _seed_event(
            db_session,
            integration.id,
            "build_started",
            base + timedelta(minutes=40),
            external_id="b3",
        )
        # completed with no payload at all
        await _seed_event(
            db_session,
            integration.id,
            "build_completed",
            base + timedelta(minutes=50),
            external_id=None,
            payload=None,
        )

        calc = CICDMetricsCalculator(db_session)
        builds = await calc._build_metrics(seed_project.id, days=30)

        assert builds["total_builds"] == 4
        assert builds["succeeded"] == 1
        assert builds["failed"] == 3
        assert builds["success_rate_pct"] == 25.0
        assert builds["avg_duration_minutes"] == 7.5  # (10 + 5) / 2
        assert builds["median_duration_minutes"] == 7.5
        assert builds["p95_duration_minutes"] is not None
        assert builds["running_builds"] == 1
        assert builds["summary"]["count"] == 2
        day_key = base.strftime("%Y-%m-%d")
        assert builds["daily"] == [{"date": day_key, "count": 4}]

    @pytest.mark.asyncio
    async def test_build_metrics_disabled_ci_integration_ignored(
        self, db_session, seed_project
    ):
        integration = await _seed_integration(
            db_session, seed_project.id, itype="github_actions", enabled=False
        )
        await _seed_event(
            db_session,
            integration.id,
            "build_completed",
            _naive_now(),
            external_id="b1",
            payload=json.dumps({"status": "success"}),
        )
        calc = CICDMetricsCalculator(db_session)
        builds = await calc._build_metrics(seed_project.id, days=30)
        assert builds["total_builds"] == 0
        assert builds["success_rate_pct"] is None

    @pytest.mark.asyncio
    async def test_deployment_metrics_releases_and_events(
        self, db_session, seed_project
    ):
        # Two releases within the window
        for i in range(2):
            db_session.add(
                Release(
                    project_id=seed_project.id,
                    name=f"rel-{i}",
                    version=f"1.{i}",
                    created_at=_naive_now() - timedelta(days=1),
                )
            )
        # A non-CI integration with a deploy-flavoured custom event
        integration = await _seed_integration(
            db_session, seed_project.id, itype="slack"
        )
        await _seed_event(
            db_session,
            integration.id,
            "custom",
            _naive_now() - timedelta(hours=1),
            payload=json.dumps({"text": "deploy to production finished"}),
        )
        # A custom event without the deploy keyword (not counted)
        await _seed_event(
            db_session,
            integration.id,
            "custom",
            _naive_now() - timedelta(hours=1),
            payload=json.dumps({"text": "hello"}),
        )
        await db_session.flush()

        calc = CICDMetricsCalculator(db_session)
        deployments = await calc._deployment_metrics(seed_project.id, days=30)

        assert deployments["from_releases"] == 2
        assert deployments["from_events"] == 1
        assert deployments["total_deployments"] == 2  # max(2, 1)
        assert deployments["per_day"] == round(2 / 30, 2)
        assert deployments["per_week"] == round(2 / 30 * 7, 1)

    @pytest.mark.asyncio
    async def test_deployment_metrics_zero_days(self, db_session, seed_project):
        calc = CICDMetricsCalculator(db_session)
        deployments = await calc._deployment_metrics(seed_project.id, days=0)
        assert deployments["per_day"] == 0
        assert deployments["per_week"] == 0.0

    @pytest.mark.asyncio
    async def test_deployment_metrics_release_import_failure(
        self, db_session, seed_project, monkeypatch
    ):
        db_session.add(
            Release(
                project_id=seed_project.id,
                name="rel-x",
                version="2.0",
                created_at=_naive_now() - timedelta(days=1),
            )
        )
        await db_session.flush()

        # Force `from app.models.release import Release` to raise inside the
        # calculator so the fallback branch runs.
        monkeypatch.setitem(sys.modules, "app.models.release", None)

        calc = CICDMetricsCalculator(db_session)
        deployments = await calc._deployment_metrics(seed_project.id, days=30)
        assert deployments["from_releases"] == 0
        assert deployments["total_deployments"] == 0

    @pytest.mark.asyncio
    async def test_calculate_with_builds(self, db_session, seed_project):
        integration = await _seed_integration(db_session, seed_project.id)
        base = _naive_now() - timedelta(hours=2)
        await _seed_event(
            db_session, integration.id, "build_started", base, external_id="b1"
        )
        await _seed_event(
            db_session,
            integration.id,
            "build_completed",
            base + timedelta(minutes=6),
            external_id="b1",
            payload=json.dumps({"status": "passed"}),
        )

        calc = CICDMetricsCalculator(db_session)
        result = await calc.calculate(seed_project.id, days=7)

        assert result["period_days"] == 7
        assert result["builds"]["total_builds"] == 1
        assert result["builds"]["success_rate_pct"] == 100.0
        assert result["builds"]["avg_duration_minutes"] == 6.0
        assert "deployments" in result
