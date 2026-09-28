"""Tests for Phase 2 AI enhancements:
- Meeting Intelligence
- Sprint Planning Agent
- AI-driven Automation Suggestions
- Code Traceability AI
- Semantic Search
"""

import json
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.ai.agents.tools import AGENT_TOOLS, get_tool
from app.ai.service import AIService


@pytest_asyncio.fixture
async def client(app_client):
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


def _mock_provider():
    """Create a mock provider for testing."""
    provider = AsyncMock()
    provider.chat_completion = AsyncMock()
    return provider


# ==================================================================
# Agent Tools Registration
# ==================================================================


@pytest.mark.asyncio
class TestPhase2AgentTools:
    async def test_new_tools_registered(self):
        """Verify all 4 new Phase 2 tools are registered."""
        tool_names = {t.name for t in AGENT_TOOLS}
        assert "plan_sprint" in tool_names
        assert "extract_meeting_actions" in tool_names
        assert "suggest_automation_rules" in tool_names
        assert "link_code_to_requirements" in tool_names

    async def test_total_tool_count(self):
        """17 business + 6 read primitives + drive_coding_agent + open_pr = 25."""
        assert len(AGENT_TOOLS) == 25

    async def test_phase2_tools_are_readonly(self):
        """All Phase 2 tools should be read-only (no approval needed)."""
        for name in ["plan_sprint", "extract_meeting_actions",
                      "suggest_automation_rules", "link_code_to_requirements"]:
            tool = get_tool(name)
            assert tool is not None
            assert tool.mutating is False
            assert tool.requires_approval is False

    async def test_plan_sprint_schema(self):
        tool = get_tool("plan_sprint")
        assert "project_context" in tool.parameters["properties"]
        assert "project_context" in tool.parameters["required"]

    async def test_extract_meeting_actions_schema(self):
        tool = get_tool("extract_meeting_actions")
        assert "meeting_notes" in tool.parameters["properties"]
        assert "meeting_notes" in tool.parameters["required"]

    async def test_suggest_automations_schema(self):
        tool = get_tool("suggest_automation_rules")
        assert "project_context" in tool.parameters["properties"]

    async def test_link_code_schema(self):
        tool = get_tool("link_code_to_requirements")
        assert "diff" in tool.parameters["properties"]
        assert "diff" in tool.parameters["required"]


# ==================================================================
# Meeting Intelligence
# ==================================================================


@pytest.mark.asyncio
class TestMeetingIntelligence:
    async def test_extract_actions(self):
        """Test extracting action items from meeting notes."""
        service = AIService()
        mock_provider = _mock_provider()
        service.provider = mock_provider
        mock_provider.chat_completion.return_value = json.dumps({
            "action_items": [
                {
                    "title": "修复登录 Bug",
                    "description": "登录页面在 Safari 上无法正常显示",
                    "assignee_hint": "张三",
                    "priority": "high",
                    "type": "bug",
                    "confidence": 0.95,
                },
                {
                    "title": "更新 API 文档",
                    "description": "补充新增端点的说明",
                    "priority": "medium",
                    "type": "task",
                    "confidence": 0.85,
                },
            ],
            "decisions": ["采用 JWT 认证方案"],
            "risks": ["第三方 API 可能不稳定"],
        })

        result = await service.extract_meeting_actions(
            "会议讨论了登录 Bug 和文档更新的需求。张三负责修 Bug，李四负责文档。"
        )
        assert len(result["action_items"]) == 2
        assert result["action_items"][0]["title"] == "修复登录 Bug"
        assert len(result["decisions"]) == 1

    async def test_meeting_intelligence_endpoint(self, client):
        """Test the meeting-intelligence API endpoint."""
        from unittest.mock import patch

        with patch.object(AIService, 'extract_meeting_actions', new_callable=AsyncMock) as mock:
            mock.return_value = {
                "action_items": [{"title": "Test item", "priority": "high"}],
                "decisions": [],
                "risks": [],
            }
            res = await client.post("/api/v1/ai/meeting-intelligence", json={
                "meeting_notes": "讨论了项目进度和 Bug 修复",
            })
            assert res.status_code == 200
            assert "action_items" in res.json()["data"]

    async def test_meeting_with_auto_create(self, client, seed_project):
        """Test meeting intelligence with auto_create=false (no DB writes)."""
        with patch.object(AIService, 'extract_meeting_actions', new_callable=AsyncMock) as mock:
            mock.return_value = {"action_items": [], "decisions": [], "risks": []}
            res = await client.post("/api/v1/ai/meeting-intelligence", json={
                "meeting_notes": "简单会议",
                "project_id": str(seed_project.id),
                "auto_create": False,
            })
            assert res.status_code == 200


# ==================================================================
# Sprint Planning
# ==================================================================


@pytest.mark.asyncio
class TestSprintPlanning:
    async def test_plan_sprint(self):
        """Test AI sprint planning."""
        service = AIService()
        mock_provider = _mock_provider()
        service.provider = mock_provider
        mock_provider.chat_completion.return_value = json.dumps({
            "sprint_goal": "完成用户认证模块",
            "selected_items": [
                {"id": "wi-1", "title": "JWT 实现", "estimated_hours": 16, "reason": "高优先级"},
                {"id": "wi-2", "title": "登录页面", "estimated_hours": 8, "reason": "依赖 JWT"},
            ],
            "total_estimated_hours": 24,
            "risks": ["第三方 OAuth 可能不稳定"],
        })

        result = await service.plan_sprint(
            '{"work_items": [{"id": "wi-1", "title": "JWT"}, {"id": "wi-2", "title": "Login"}]}',
            sprint_goal="用户认证",
            capacity_hours=40,
        )
        assert result["sprint_goal"] == "完成用户认证模块"
        assert len(result["selected_items"]) == 2
        assert result["total_estimated_hours"] == 24

    async def test_plan_sprint_endpoint(self, client):
        """Test the plan-sprint API endpoint."""
        with patch.object(AIService, 'plan_sprint', new_callable=AsyncMock) as mock:
            mock.return_value = {"sprint_goal": "Test", "selected_items": []}
            res = await client.post("/api/v1/ai/plan-sprint", json={
                "project_context": '{"work_items": []}',
                "sprint_goal": "Test sprint",
                "capacity_hours": 80,
            })
            assert res.status_code == 200
            assert "sprint_goal" in res.json()["data"]


# ==================================================================
# AI-driven Automation Suggestions
# ==================================================================


@pytest.mark.asyncio
class TestAutomationSuggestions:
    async def test_suggest_automations(self):
        """Test AI automation rule suggestions."""
        service = AIService()
        mock_provider = _mock_provider()
        service.provider = mock_provider
        mock_provider.chat_completion.return_value = json.dumps({
            "suggestions": [
                {
                    "name": "自动分配 Bug",
                    "description": "当创建 Bug 类型工作项时，自动分配给值班人员",
                    "trigger": {"event": "work_item.created", "conditions": {"type": "bug"}},
                    "action": {"type": "assign", "config": {"role": "on_call"}},
                    "impact": "减少手动分配时间",
                    "confidence": 0.9,
                },
            ],
            "summary": "建议添加 3 条自动化规则",
        })

        result = await service.suggest_automation_rules(
            '{"workflows": [{"from": "open", "to": "in_progress"}]}'
        )
        assert len(result["suggestions"]) == 1
        assert result["suggestions"][0]["name"] == "自动分配 Bug"

    async def test_suggest_automations_endpoint(self, client):
        """Test the suggest-automations API endpoint."""
        with patch.object(AIService, 'suggest_automation_rules', new_callable=AsyncMock) as mock:
            mock.return_value = {"suggestions": [], "summary": "No suggestions"}
            res = await client.post("/api/v1/ai/suggest-automations", json={
                "project_context": '{}',
            })
            assert res.status_code == 200


# ==================================================================
# Code Traceability AI
# ==================================================================


@pytest.mark.asyncio
class TestCodeTraceability:
    async def test_link_code_to_requirements(self):
        """Test AI linking code diff to requirements."""
        service = AIService()
        mock_provider = _mock_provider()
        service.provider = mock_provider
        mock_provider.chat_completion.return_value = json.dumps({
            "linked_requirements": [
                {
                    "requirement_id": "req-123",
                    "title": "用户登录功能",
                    "confidence": 0.92,
                    "reason": "修改了 auth 模块的登录处理逻辑",
                },
            ],
            "impact_analysis": {
                "affected_modules": ["auth", "api"],
                "risk_level": "medium",
                "suggested_tests": ["测试登录流程", "测试 token 刷新"],
            },
            "summary": "修改了用户认证的登录处理逻辑",
        })

        result = await service.link_code_to_requirements(
            diff="+ def login(user, password):\n+     token = generate_jwt(user)\n+     return token",
            commit_message="feat: implement JWT login",
            requirements_json='[{"id": "req-123", "title": "用户登录"}]',
        )
        assert len(result["linked_requirements"]) == 1
        assert result["linked_requirements"][0]["confidence"] == 0.92
        assert result["impact_analysis"]["risk_level"] == "medium"

    async def test_link_code_endpoint(self, client):
        """Test the link-code-to-requirements API endpoint."""
        with patch.object(AIService, 'link_code_to_requirements', new_callable=AsyncMock) as mock:
            mock.return_value = {"linked_requirements": [], "summary": "No links"}
            res = await client.post("/api/v1/ai/link-code-to-requirements", json={
                "diff": "+ new code",
                "commit_message": "test commit",
            })
            assert res.status_code == 200


# ==================================================================
# Semantic Search
# ==================================================================


@pytest.mark.asyncio
class TestSemanticSearch:
    async def test_semantic_search_basic(self):
        """Test basic semantic search with mock provider."""
        service = AIService()
        mock_provider = _mock_provider()
        service.provider = mock_provider
        mock_provider.chat_completion.return_value = json.dumps({
            "results": [
                {"index": 1, "score": 0.95, "reason": "直接匹配登录功能"},
                {"index": 0, "score": 0.7, "reason": "用户管理相关"},
            ],
        })

        candidates = [
            {"title": "用户管理", "description": "管理用户账户"},
            {"title": "登录功能", "description": "用户登录系统"},
            {"title": "报表导出", "description": "导出报表为 PDF"},
        ]

        result = await service.semantic_search("用户登录", candidates)
        assert len(result["results"]) == 2
        assert result["results"][0]["title"] == "登录功能"
        assert result["results"][0]["relevance_score"] == 0.95

    async def test_semantic_search_empty_candidates(self):
        """Test semantic search with empty candidates."""
        service = AIService()
        result = await service.semantic_search("test query", [])
        assert result["results"] == []
        assert result["total"] == 0

    async def test_semantic_search_endpoint(self, client):
        """Test the semantic-search API endpoint."""
        with patch.object(AIService, 'semantic_search', new_callable=AsyncMock) as mock:
            mock.return_value = {"results": [], "total": 0}
            res = await client.post("/api/v1/ai/semantic-search", json={
                "query": "login feature",
                "candidates": [{"title": "Login", "description": "Login page"}],
            })
            assert res.status_code == 200
            assert "results" in res.json()["data"]


# ==================================================================
# Integration: Meeting → Work Items (with DB)
# ==================================================================


@pytest.mark.asyncio
class TestMeetingWithDBCreaion:
    async def test_meeting_creates_work_items(self, db_session, seed_user, seed_project):
        """Test that meeting intelligence can auto-create work items."""
        from app.models.team import ProjectMember

        member = ProjectMember(project_id=seed_project.id, user_id=seed_user.id, role="admin")
        db_session.add(member)
        await db_session.flush()

        service = AIService(db=db_session, current_user=seed_user)
        mock_provider = _mock_provider()
        service.provider = mock_provider
        mock_provider.chat_completion.return_value = json.dumps({
            "action_items": [
                {"title": "会议任务 1", "description": "Desc 1", "priority": "high", "type": "task"},
                {"title": "会议任务 2", "description": "Desc 2", "priority": "medium", "type": "task"},
            ],
            "decisions": [],
            "risks": [],
        })

        result = await service.extract_meeting_actions(
            "会议讨论了任务1和任务2",
            project_id=str(seed_project.id),
        )
        assert len(result["action_items"]) == 2
        assert "created_work_items" in result
        assert len(result["created_work_items"]) == 2
        for item in result["created_work_items"]:
            assert item["created"] is True
