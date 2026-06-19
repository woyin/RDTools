"""AI service for requirement analysis, clarification, and decomposition."""

from __future__ import annotations

from app.ai.services.base import BaseAIService


class RequirementAIService(BaseAIService):
    """Handles requirement-related AI operations."""

    async def clarify_requirement(self, requirement_text: str) -> dict:
        prompt = (
            "你是一个需求分析专家。请分析以下需求，找出模糊、不完整或歧义之处，"
            "并给出澄清建议。输出 JSON 格式：\n"
            '{"clarifications": [{"issue": "问题描述", "suggestion": "建议"}], '
            '"completeness_score": 0.8}'
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": f"{prompt}\n\n需求：{requirement_text}"}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def split_requirement(
        self, requirement_text: str, requirement_type: str = "feature"
    ) -> dict:
        prompt = (
            f"你是一个需求拆分专家。将以下 {requirement_type} 类型的需求拆分为"
            "更小、可交付的子需求。输出 JSON：\n"
            '{"sub_requirements": [{"title": "子需求标题", "description": "描述", "priority": "high/medium/low"}]}'
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": f"{prompt}\n\n需求：{requirement_text}"}],
            temperature=0.3,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def brainstorm_requirement(self, topic: str) -> dict:
        prompt = (
            "你是一个产品头脑风暴助手。围绕以下主题生成创意和功能建议。输出 JSON：\n"
            '{"ideas": [{"title": "想法标题", "description": "描述", "feasibility": "high/medium/low"}]}'
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": f"{prompt}\n\n主题：{topic}"}],
            temperature=0.5,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def parse_requirements(self, raw_text: str, project_context: str = "") -> dict:
        prompt = (
            "你是一个需求解析专家。从以下非结构化文本中提取结构化需求。输出 JSON：\n"
            '{"requirements": [{"title": "需求标题", "description": "描述", "type": "feature/bug/enhancement", "priority": "high/medium/low"}]}'
        )
        if project_context:
            prompt += f"\n\n项目上下文：{project_context}"
        response = await self.provider.chat_completion(
            [{"role": "user", "content": f"{prompt}\n\n原始文本：{raw_text}"}],
            temperature=0.2,
            max_tokens=2048,
        )
        return self._parse_json(response)

    async def analyze_requirement(
        self, text: str, analysis_types: list[str] | None = None
    ) -> dict:
        types_str = ", ".join(analysis_types) if analysis_types else "completeness, ambiguity, feasibility, testability"
        prompt = (
            f"你是一个需求质量分析专家。从以下维度分析需求：{types_str}。\n"
            "输出 JSON：\n"
            '{"scores": {"completeness": 0.8, "ambiguity": 0.3}, '
            '"issues": [{"dimension": "维度", "issue": "问题", "suggestion": "建议"}], '
            '"overall_score": 0.75}'
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": f"{prompt}\n\n需求文本：{text}"}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def decompose_requirement(self, text: str, strategy: str = "horizontal") -> dict:
        prompt = (
            f"你是一个需求分解专家。使用 {strategy} 策略将需求分解为更小的交付物。\n"
            "输出 JSON：\n"
            '{"items": [{"title": "子项", "description": "描述", "estimated_hours": 8}]}'
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": f"{prompt}\n\n需求：{text}"}],
            temperature=0.3,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def generate_stories(self, text: str) -> dict:
        prompt = (
            "你是一个用户故事专家。根据以下需求生成用户故事（User Stories）。\n"
            "输出 JSON：\n"
            '{"stories": [{"title": "故事标题", "as_a": "角色", "i_want": "需求", "so_that": "价值", "acceptance_criteria": ["条件1", "条件2"]}]}'
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": f"{prompt}\n\n需求：{text}"}],
            temperature=0.3,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def analyze_dependencies(
        self, work_items_json: str, new_item_description: str = ""
    ) -> dict:
        prompt = (
            "你是一个依赖关系分析专家。分析以下工作项之间的依赖关系。\n"
            "输出 JSON：\n"
            '{"dependencies": [{"from": "item_id", "to": "item_id", "type": "blocks/relates_to", "reason": "原因"}], '
            '"critical_path": ["item_id1", "item_id2"], '
            '"bottlenecks": [{"item_id": "id", "reason": "原因"}]}'
        )
        if new_item_description:
            prompt += f"\n\n新工作项描述：{new_item_description}"
        response = await self.provider.chat_completion(
            [{"role": "user", "content": f"{prompt}\n\n工作项列表：{work_items_json}"}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)
