"""AI service for project management: scheduling, risks, predictions, reports."""

from __future__ import annotations

from app.ai.services.base import BaseAIService


class ProjectAIService(BaseAIService):
    """Handles project management AI operations."""

    async def suggest_schedule(
        self, work_items_json: str, team_json: str = "", sprint_duration_days: int = 14
    ) -> dict:
        prompt = (
            f"你是一个排期建议专家。根据工作项和团队信息建议 {sprint_duration_days} 天的迭代排期。\n"
            "输出 JSON：\n"
            '{"sprint_goal": "目标", "items": [{"id": "id", "title": "标题", "estimated_hours": 8, "suggested_assignee": "人员"}], "risks": ["风险"]}'
        )
        if team_json:
            prompt += f"\n\n团队信息：{team_json}"
        response = await self.provider.chat_completion(
            [{"role": "user", "content": f"{prompt}\n\n工作项：{work_items_json}"}],
            temperature=0.3,
            max_tokens=2048,
        )
        return self._parse_json(response)

    async def detect_risks(self, project_context_json: str) -> dict:
        prompt = (
            "你是一个项目风险检测专家。分析项目上下文，识别潜在风险。\n"
            "输出 JSON：\n"
            '{"risks": [{"title": "风险标题", "description": "描述", "severity": "high/medium/low", "recommendation": "建议"}]}'
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": f"{prompt}\n\n项目上下文：{project_context_json}"}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def predict_completion(self, text: str) -> dict:
        prompt = (
            "你是一个进度预测专家。根据以下项目信息预测完成时间。\n"
            "输出 JSON：\n"
            '{"estimated_completion_date": "2026-08-01", "confidence": 0.7, "factors": ["影响因素"], "recommendation": "建议"}'
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": f"{prompt}\n\n项目信息：{text}"}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def retrospective(self, text: str) -> dict:
        prompt = (
            "你是一个回顾会议助手。分析以下迭代数据，生成回顾总结。\n"
            "输出 JSON：\n"
            '{"went_well": ["做得好的方面"], "improvements": ["改进建议"], "action_items": ["行动项"], "metrics_summary": "指标总结"}'
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": f"{prompt}\n\n迭代数据：{text}"}],
            temperature=0.3,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def generate_daily_report(self, text: str) -> dict:
        prompt = (
            "你是一个日报生成助手。根据以下工作记录生成结构化日报。\n"
            "输出 JSON：\n"
            '{"date": "日期", "completed": ["完成事项"], "in_progress": ["进行中"], "blockers": ["阻塞项"], "plan_tomorrow": ["明日计划"]}'
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": f"{prompt}\n\n工作记录：{text}"}],
            temperature=0.3,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def generate_weekly_report(self, text: str) -> dict:
        prompt = (
            "你是一个周报生成助手。根据以下工作记录生成结构化周报。\n"
            "输出 JSON：\n"
            '{"week": "周次", "highlights": ["亮点"], "completed_items": ["完成项"], "risks": ["风险"], "next_week_plan": ["下周计划"]}'
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": f"{prompt}\n\n工作记录：{text}"}],
            temperature=0.3,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def estimate_effort(self, text: str, team_context: str = "") -> dict:
        prompt = (
            "你是一个工时估算专家。估算以下工作项的工作量。\n"
            "输出 JSON：\n"
            '{"estimated_hours": 40, "confidence": 0.7, "breakdown": [{"phase": "阶段", "hours": 8}], "assumptions": ["假设"]}'
        )
        if team_context:
            prompt += f"\n\n团队上下文：{team_context}"
        response = await self.provider.chat_completion(
            [{"role": "user", "content": f"{prompt}\n\n工作项描述：{text}"}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def plan_sprint(
        self, project_context_json: str, sprint_goal: str = "", capacity_hours: float = 0
    ) -> dict:
        prompt = (
            "你是一个 Sprint Planning 专家。根据项目上下文和团队容量规划下一个 Sprint。\n\n"
            f"项目上下文：\n{project_context_json}\n\n"
            f"Sprint 目标：{sprint_goal or '由你建议'}\n"
            f"团队可用工时：{capacity_hours or '由你估算'}小时\n\n"
            "输出 JSON：\n"
            '{"sprint_goal": "目标", "selected_items": [{"id": "id", "title": "标题", "estimated_hours": 8, "reason": "原因"}], '
            '"total_estimated_hours": 120, "risks": ["风险"], "notes": "备注"}'
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=2048,
        )
        return self._parse_json(response)
