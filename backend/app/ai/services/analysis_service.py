"""AI service for code review, release readiness, traceability, and assignment."""

from __future__ import annotations

from app.ai.services.base import BaseAIService


class AnalysisAIService(BaseAIService):
    """Handles analysis-related AI operations."""

    async def assess_release_readiness(self, project_context_json: str) -> dict:
        prompt = (
            "你是一个发布就绪评估专家。根据以下项目上下文评估发布就绪程度。\n\n"
            f"项目上下文：\n{project_context_json}\n\n"
            "输出 JSON：\n"
            '{"ready": true/false, "score": 85, "dimensions": ['
            '{"name": "功能完成度", "score": 90, "detail": "..."},'
            '{"name": "缺陷状态", "score": 70, "detail": "..."},'
            '{"name": "测试覆盖", "score": 80, "detail": "..."},'
            '{"name": "风险水平", "score": 85, "detail": "..."}'
            '], "risks": ["风险1"], "recommendation": "建议文本"}'
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}], temperature=0.2, max_tokens=1024,
        )
        return self._parse_json(response)

    async def suggest_assignment(
        self, work_item_description: str, team_members_json: str
    ) -> dict:
        prompt = (
            "你是一个智能分配专家。根据工作项描述和团队成员信息推荐最佳负责人。\n\n"
            f"工作项描述：\n{work_item_description}\n\n"
            f"团队成员：\n{team_members_json}\n\n"
            "输出 JSON：\n"
            '{"recommendations": [{"user_id": "uuid", "name": "姓名", "score": 95, "reason": "匹配原因"}], "best_match": "uuid"}'
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}], temperature=0.2, max_tokens=512,
        )
        return self._parse_json(response)

    async def review_code_change(self, diff: str, context: str = "") -> dict:
        prompt = (
            "你是一个资深代码审查专家。审查以下代码变更。\n\n"
            f"上下文：{context}\n\n"
            f"代码 Diff：\n```\n{diff}\n```\n\n"
            "输出 JSON：\n"
            '{"summary": "变更概述", "issues": ['
            '{"severity": "critical|warning|info", "line": 42, "message": "问题", "suggestion": "建议"}'
            '], "positive_aspects": ["好的方面"], "overall_score": 8, "approved": true/false}'
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}], temperature=0.2, max_tokens=2048,
        )
        return self._parse_json(response)

    async def link_code_to_requirements(
        self, diff: str, commit_message: str = "", requirements_json: str = "[]"
    ) -> dict:
        prompt = (
            "你是一个代码可追溯性专家。分析代码变更并推断关联需求。\n\n"
            f"Commit Message：{commit_message}\n"
            f"代码 Diff：\n```\n{diff}\n```\n\n"
            f"项目需求列表：\n{requirements_json}\n\n"
            "输出 JSON：\n"
            '{"linked_requirements": [{"requirement_id": "uuid", "title": "标题", "confidence": 0.9, "reason": "原因"}], '
            '"impact_analysis": {"affected_modules": ["模块"], "risk_level": "low/medium/high", "suggested_tests": ["测试"]}, '
            '"summary": "变更概述"}'
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}], temperature=0.2, max_tokens=2048,
        )
        return self._parse_json(response)

    async def suggest_automation_rules(
        self, project_context_json: str, existing_rules_json: str = "[]"
    ) -> dict:
        prompt = (
            "你是一个研发流程自动化专家。分析项目上下文和现有规则，建议新自动化规则。\n\n"
            f"项目上下文：\n{project_context_json}\n\n"
            f"现有自动化规则：\n{existing_rules_json}\n\n"
            "输出 JSON：\n"
            '{"suggestions": [{"name": "规则名", "description": "描述", '
            '"trigger": {"event": "event_type", "conditions": {}}, '
            '"action": {"type": "action_type", "config": {}}, '
            '"impact": "预期影响", "confidence": 0.85}], "summary": "总体分析"}'
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}], temperature=0.3, max_tokens=2048,
        )
        return self._parse_json(response)
