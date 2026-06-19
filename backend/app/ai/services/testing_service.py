"""AI service for test generation, coverage analysis, and acceptance."""

from __future__ import annotations

from app.ai.services.base import BaseAIService


class TestingAIService(BaseAIService):
    """Handles testing-related AI operations."""

    async def generate_test_cases(
        self, requirement_text: str, test_type: str = "functional"
    ) -> dict:
        prompt = (
            f"你是一个测试用例生成专家。根据以下需求生成 {test_type} 类型的测试用例。\n"
            "输出 JSON：\n"
            '{"test_cases": [{"title": "用例标题", "steps": "步骤", "expected": "预期结果", "type": "positive/negative/boundary"}]}'
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": f"{prompt}\n\n需求：{requirement_text}"}],
            temperature=0.3,
            max_tokens=2048,
        )
        return self._parse_json(response)

    async def generate_test_plan(self, text: str) -> dict:
        prompt = (
            "你是一个测试计划专家。根据以下特性描述生成测试计划。\n"
            "输出 JSON：\n"
            '{"plan": {"scope": "测试范围", "strategy": "策略", "phases": [{"name": "阶段", "activities": ["活动"]}], "risks": ["风险"]}}'
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": f"{prompt}\n\n特性：{text}"}],
            temperature=0.3,
            max_tokens=2048,
        )
        return self._parse_json(response)

    async def analyze_test_coverage(self, text: str) -> dict:
        prompt = (
            "你是一个测试覆盖率分析专家。分析以下需求和测试用例，评估覆盖情况。\n"
            "输出 JSON：\n"
            '{"coverage_score": 0.75, "gaps": [{"area": "未覆盖区域", "suggestion": "建议"}], "recommendations": ["建议"]}'
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": f"{prompt}\n\n内容：{text}"}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def generate_acceptance_checklist(self, text: str) -> dict:
        prompt = (
            "你是一个验收专家。根据以下需求生成验收检查清单。\n"
            "输出 JSON：\n"
            '{"checklist": [{"item": "检查项", "criteria": "验收标准", "method": "验证方法"}]}'
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": f"{prompt}\n\n需求：{text}"}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def verify_acceptance(self, text: str, criteria: list[str] | None = None) -> dict:
        criteria_str = "\n".join(f"- {c}" for c in criteria) if criteria else "从需求中提取"
        prompt = (
            f"你是一个验收专家。验证以下实现是否满足验收标准。\n"
            f"验收标准：\n{criteria_str}\n"
            "输出 JSON：\n"
            '{"results": [{"criteria": "标准", "passed": true/false, "evidence": "证据"}], "overall_passed": true/false}'
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": f"{prompt}\n\n实现描述：{text}"}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def generate_acceptance_report(self, text: str) -> dict:
        prompt = (
            "你是一个验收报告专家。根据以下验收结果生成报告。\n"
            "输出 JSON：\n"
            '{"summary": "总结", "pass_rate": 0.9, "details": [{"item": "项目", "status": "pass/fail"}], "recommendations": ["建议"]}'
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": f"{prompt}\n\n验收结果：{text}"}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def analyze_test_failure(self, test_output: str, test_name: str = "") -> dict:
        prompt = (
            "你是一个测试失败分析专家。分析以下测试输出并定位根因。\n\n"
            f"测试名称：{test_name}\n"
            f"测试输出：\n{test_output}\n\n"
            "输出 JSON：\n"
            '{"root_cause": "根因描述", "category": "code_bug|env_issue|flaky|config", '
            '"confidence": 0.85, "suggested_fix": "修复建议", '
            '"related_areas": ["可能影响的模块"]}'
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)
