"""Tests for AI MCP tools."""

import json
from unittest.mock import AsyncMock, patch

import pytest


@pytest.fixture(autouse=True)
def _mock_ai_service():
    with patch("mcp_server.tools.ai.AIService") as mock_cls:
        instance = mock_cls.return_value
        instance.analyze_requirement = AsyncMock(return_value={"overall_score": 8})
        instance.suggest_schedule = AsyncMock(return_value={"phases": []})
        instance.detect_risks = AsyncMock(return_value={"risks": []})
        instance.estimate_effort = AsyncMock(return_value={"estimate_hours": 16})
        instance.generate_test_cases = AsyncMock(return_value={"test_cases": []})
        yield instance


@pytest.mark.asyncio
async def test_ai_analyze_requirement(_mock_ai_service):
    from mcp_server.tools.ai import ai_analyze_requirement

    result = await ai_analyze_requirement(text="用户登录功能")
    data = json.loads(result)
    assert data["overall_score"] == 8
    _mock_ai_service.analyze_requirement.assert_called_once_with("用户登录功能")


@pytest.mark.asyncio
async def test_ai_suggest_schedule(_mock_ai_service):
    from mcp_server.tools.ai import ai_suggest_schedule

    result = await ai_suggest_schedule(items_summary='[{"title": "task1"}]')
    data = json.loads(result)
    assert "phases" in data
    _mock_ai_service.suggest_schedule.assert_called_once()


@pytest.mark.asyncio
async def test_ai_detect_risks(_mock_ai_service):
    from mcp_server.tools.ai import ai_detect_risks

    result = await ai_detect_risks(context='{"project": "test"}')
    data = json.loads(result)
    assert "risks" in data
    _mock_ai_service.detect_risks.assert_called_once()


@pytest.mark.asyncio
async def test_ai_estimate_effort(_mock_ai_service):
    from mcp_server.tools.ai import ai_estimate_effort

    result = await ai_estimate_effort(item_description="开发API接口")
    data = json.loads(result)
    assert data["estimate_hours"] == 16
    _mock_ai_service.estimate_effort.assert_called_once()


@pytest.mark.asyncio
async def test_ai_generate_test_cases(_mock_ai_service):
    from mcp_server.tools.ai import ai_generate_test_cases

    result = await ai_generate_test_cases(requirement_text="登录功能测试")
    data = json.loads(result)
    assert "test_cases" in data
    _mock_ai_service.generate_test_cases.assert_called_once()
