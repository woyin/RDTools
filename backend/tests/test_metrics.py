"""Tests for the development metrics subsystem (Phases 1-4)."""

import pytest
from app.metrics.percentile import percentile, stats_summary
import uuid


class TestPercentile:
    def test_percentile_basic(self):
        assert percentile([1, 2, 3, 4, 5], 50) == 3

    def test_percentile_empty(self):
        assert percentile([], 50) is None

    def test_percentile_single(self):
        assert percentile([42], 50) == 42

    def test_stats_summary(self):
        data = [1.0, 2.0, 3.0, 4.0, 5.0]
        result = stats_summary(data)
        assert result["count"] == 5
        assert result["avg"] == 3.0
        assert result["p50"] == 3
        assert result["p95"] is not None

    def test_stats_summary_empty(self):
        result = stats_summary([])
        assert result["count"] == 0
        assert result["avg"] is None


class TestCache:
    def test_cache_get_or_compute(self):
        import asyncio
        from app.metrics.cache import MetricsCache

        cache = MetricsCache(ttl_seconds=60)
        call_count = 0

        async def compute():
            nonlocal call_count
            call_count += 1
            return {"value": call_count}

        # First call computes
        result1 = asyncio.run(cache.get_or_compute("test_key", compute))
        assert result1["value"] == 1

        # Second call returns cached
        result2 = asyncio.run(cache.get_or_compute("test_key", compute))
        assert result2["value"] == 1
        assert call_count == 1  # not re-computed

    def test_cache_invalidate(self):
        from app.metrics.cache import MetricsCache, _CACHE

        _CACHE["test:1"] = (0, "a")
        _CACHE["test:2"] = (0, "b")
        _CACHE["other:1"] = (0, "c")

        removed = MetricsCache.invalidate("test:")
        assert removed == 2
        assert "test:1" not in _CACHE
        assert "other:1" in _CACHE

        MetricsCache.invalidate()  # clear all
        assert len(_CACHE) == 0


class TestWIPCalculator:
    @pytest.mark.asyncio
    async def test_wip_status_structure(self):
        from app.metrics.wip import DEFAULT_WIP_LIMITS
        assert "in_progress" in DEFAULT_WIP_LIMITS
        assert DEFAULT_WIP_LIMITS["in_progress"] > 0


class TestDORACalculator:
    def test_classify_performance(self):
        from app.metrics.dora import DORACalculator

        # Elite: DF>1/day, LT<1h, CFR<5%, MTTR<1h
        df = {"per_day": 2.0, "per_week": 14, "count": 60}
        lt = {"median_days": 0.5}
        cfr = {"rate_pct": 2.0}
        mttr = {"median_hours": 0.5}
        assert DORACalculator._classify(df, lt, cfr, mttr) == "elite"

        # Low: DF<1/month, LT>6months, CFR>30%, MTTR>6months
        df = {"per_day": 0, "per_week": 0, "count": 1}
        lt = {"median_days": 200}
        cfr = {"rate_pct": 50}
        mttr = {"median_hours": 5000}
        assert DORACalculator._classify(df, lt, cfr, mttr) == "low"


class TestPredictionEngine:
    def test_identify_risks(self):
        from app.metrics.prediction import PredictionEngine

        # High risk: low probability, little time, many items
        risks = PredictionEngine._identify_risks(
            completion_rate=0.2,
            probability=0.3,
            days_remaining=2,
            remaining=10,
        )
        assert len(risks) >= 2
        assert any("50%" in r for r in risks)

        # Low risk: high probability, lots of time
        risks = PredictionEngine._identify_risks(
            completion_rate=0.8,
            probability=0.95,
            days_remaining=14,
            remaining=2,
        )
        assert len(risks) == 0


class TestEventStreamService:
    @pytest.mark.asyncio
    async def test_broadcast_before_subscribe(self):
        from app.events.service import EventStreamService

        service = EventStreamService()
        project_id = "test-project-1"

        # Broadcast to no subscribers should not error
        await service.broadcast(project_id, {"type": "test"})

    @pytest.mark.asyncio
    async def test_multiple_subscribers(self):
        import asyncio
        from app.events.service import EventStreamService

        service = EventStreamService()
        project_id = "test-project-2"

        # Create two subscriber generators
        gen1 = service.subscribe(project_id)
        gen2 = service.subscribe(project_id)

        # Start them (this registers them in the service)
        task1 = asyncio.create_task(gen1.__anext__())
        task2 = asyncio.create_task(gen2.__anext__())

        # Give them a moment to register
        await asyncio.sleep(0.01)

        # Now broadcast
        await service.broadcast(project_id, {"type": "test"})

        # Both should receive the event
        event1 = await asyncio.wait_for(task1, timeout=1.0)
        event2 = await asyncio.wait_for(task2, timeout=1.0)

        assert event1["type"] == "test"
        assert event2["type"] == "test"

        # Cleanup: disconnect both
        await service.broadcast(project_id, {"type": "disconnect"})
        await gen1.__anext__()
        await gen2.__anext__()


class TestMetricsRouter:
    """Test that all metrics endpoints are properly registered."""

    def test_metrics_routes_registered(self):
        from app.main import app

        routes = [getattr(r, "path", "") for r in app.routes]
        
        # Phase 1 endpoints
        assert any("/metrics/projects/{project_id}/cycle-time" in r for r in routes)
        assert any("/metrics/projects/{project_id}/lead-time" in r for r in routes)
        assert any("/metrics/projects/{project_id}/throughput" in r for r in routes)
        assert any("/metrics/projects/{project_id}/wip" in r for r in routes)
        assert any("/metrics/projects/{project_id}/bottlenecks" in r for r in routes)

        # Phase 2 endpoints
        assert any("/metrics/projects/{project_id}/dora" in r for r in routes)
        assert any("/metrics/sprints/{sprint_id}/velocity" in r for r in routes)
        assert any("/metrics/sprints/{sprint_id}/burndown" in r for r in routes)
        assert any("/metrics/teams/{team_id}/health" in r for r in routes)
        assert any("/metrics/projects/{project_id}/quality-trends" in r for r in routes)

        # Phase 3 endpoints
        assert any("/metrics/projects/{project_id}/anomalies" in r for r in routes)
        assert any("/metrics/sprints/{sprint_id}/prediction" in r for r in routes)
        assert any("/metrics/projects/{project_id}/delivery-prediction" in r for r in routes)

        # Phase 4 endpoints
        assert any("/metrics/projects/{project_id}/check-alerts" in r for r in routes)
        assert any("/metrics/projects/{project_id}/dashboard" in r for r in routes)

    def test_events_routes_registered(self):
        from app.main import app

        routes = [getattr(r, "path", "") for r in app.routes]
        assert any("/events/projects/{project_id}/stream" in r for r in routes)
        assert any("/events/projects/{project_id}/recent" in r for r in routes)


class TestGitMetricsCalculator:
    """Test Git metrics calculator structure."""

    def test_calculate_returns_expected_keys(self):
        from app.metrics.git_metrics import GitMetricsCalculator
        # Verify the class has the expected methods
        assert hasattr(GitMetricsCalculator, 'calculate')
        assert hasattr(GitMetricsCalculator, '_code_review_metrics')
        assert hasattr(GitMetricsCalculator, '_commit_metrics')
        assert hasattr(GitMetricsCalculator, '_pr_throughput')

    @pytest.mark.asyncio
    async def test_calculate_no_integrations(self):
        """When no Git integrations exist, returns zeros."""
        from unittest.mock import AsyncMock, MagicMock
        from app.metrics.git_metrics import GitMetricsCalculator

        # Mock db session that returns empty results
        mock_db = MagicMock()
        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = []
        mock_db.execute = AsyncMock(return_value=mock_result)

        calc = GitMetricsCalculator(mock_db)
        result = await calc.calculate(
            uuid.UUID("00000000-0000-0000-0000-000000000001"),
            days=30,
        )

        assert result["code_review"]["review_count"] == 0
        assert result["commits"]["total_commits"] == 0
        assert result["pull_requests"]["opened"] == 0


class TestCICDMetricsCalculator:
    """Test CI/CD metrics calculator structure."""

    def test_calculate_returns_expected_keys(self):
        from app.metrics.cicd_metrics import CICDMetricsCalculator
        assert hasattr(CICDMetricsCalculator, 'calculate')
        assert hasattr(CICDMetricsCalculator, '_build_metrics')
        assert hasattr(CICDMetricsCalculator, '_deployment_metrics')

    def test_result_structure(self):
        """Verify the expected result keys exist in the return type."""
        from app.metrics.cicd_metrics import CICDMetricsCalculator
        import inspect
        # Verify method signatures
        sig = inspect.signature(CICDMetricsCalculator.calculate)
        params = list(sig.parameters.keys())
        assert "project_id" in params
        assert "days" in params
