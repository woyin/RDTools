"""Tests for insight, sprint, and release intelligence services."""

import pytest

from app.ai.providers.base import AIProvider
from app.ai.services.insight_service import InsightAIService
from app.ai.services.release_intelligence_service import ReleaseIntelligenceService
from app.ai.services.sprint_intelligence_service import SprintIntelligenceService


class FakeProvider(AIProvider):
    def __init__(self, response: str = "{}"):
        self.response = response
        self.calls = []
        self.last_kwargs = None

    async def chat_completion(self, messages, **kwargs):
        self.calls.append(messages)
        self.last_kwargs = kwargs
        return self.response

    async def stream_completion(self, messages, **kwargs):
        yield self.response


def _prompt(service):
    return service.provider.calls[-1][0]["content"]


class TestInsightAIService:
    @pytest.mark.asyncio
    async def test_cross_domain_insight(self):
        svc = InsightAIService(provider=FakeProvider('{"insights": []}'))
        result = await svc.cross_domain_insight("ctx")
        assert result == {"insights": []}
        assert "ctx" in _prompt(svc)
        assert svc.provider.last_kwargs["temperature"] == 0.2

    @pytest.mark.asyncio
    async def test_proactive_risk_scan(self):
        svc = InsightAIService(provider=FakeProvider('{"risks": []}'))
        result = await svc.proactive_risk_scan("metrics")
        assert result == {"risks": []}

    @pytest.mark.asyncio
    async def test_project_health_score(self):
        svc = InsightAIService(provider=FakeProvider('{"score": 80}'))
        result = await svc.project_health_score("ctx")
        assert result == {"score": 80}

    @pytest.mark.asyncio
    async def test_trend_analysis(self):
        svc = InsightAIService(provider=FakeProvider('{"trends": []}'))
        result = await svc.trend_analysis("data")
        assert result == {"trends": []}


class TestSprintIntelligenceService:
    @pytest.mark.asyncio
    async def test_predict_sprint_completion(self):
        svc = SprintIntelligenceService(provider=FakeProvider('{"prob": 0.7}'))
        result = await svc.predict_sprint_completion("ctx")
        assert result == {"prob": 0.7}

    @pytest.mark.asyncio
    async def test_recommend_sprint_items_with_defaults(self):
        svc = SprintIntelligenceService(provider=FakeProvider('{"items": []}'))
        result = await svc.recommend_sprint_items("backlog")
        prompt = _prompt(svc)
        assert "未提供" in prompt
        assert result == {"items": []}

    @pytest.mark.asyncio
    async def test_generate_retrospective(self):
        svc = SprintIntelligenceService(provider=FakeProvider('{"retro": {}}'))
        result = await svc.generate_retrospective("data")
        assert result == {"retro": {}}

    @pytest.mark.asyncio
    async def test_velocity_analysis(self):
        svc = SprintIntelligenceService(provider=FakeProvider('{"avg": 5}'))
        result = await svc.velocity_analysis("sprints")
        assert result == {"avg": 5}

    @pytest.mark.asyncio
    async def test_sprint_burndown_prediction(self):
        svc = SprintIntelligenceService(provider=FakeProvider('{"burndown": {}}'))
        result = await svc.sprint_burndown_prediction("progress", total_points=10)
        assert result == {"burndown": {}}


class TestReleaseIntelligenceService:
    @pytest.mark.asyncio
    async def test_release_readiness_score(self):
        svc = ReleaseIntelligenceService(provider=FakeProvider('{"score": 90}'))
        result = await svc.release_readiness_score("ctx")
        assert result == {"score": 90}
        assert svc.provider.last_kwargs["temperature"] == 0.1

    @pytest.mark.asyncio
    async def test_identify_release_blockers(self):
        svc = ReleaseIntelligenceService(provider=FakeProvider('{"blockers": []}'))
        result = await svc.identify_release_blockers("ctx")
        assert result == {"blockers": []}

    @pytest.mark.asyncio
    async def test_release_risk_assessment(self):
        svc = ReleaseIntelligenceService(provider=FakeProvider('{"risk": "low"}'))
        result = await svc.release_risk_assessment("ctx")
        assert result == {"risk": "low"}

    @pytest.mark.asyncio
    async def test_workflow_bottleneck_analysis(self):
        svc = ReleaseIntelligenceService(provider=FakeProvider('{"bottlenecks": []}'))
        result = await svc.workflow_bottleneck_analysis("metrics")
        assert result == {"bottlenecks": []}

    @pytest.mark.asyncio
    async def test_suggest_automation_rules_with_default(self):
        svc = ReleaseIntelligenceService(provider=FakeProvider('{"rules": []}'))
        result = await svc.suggest_automation_rules("patterns")
        assert result == {"rules": []}
