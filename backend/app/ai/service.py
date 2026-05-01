"""AI service: requirement clarification, splitting, brainstorming, test generation."""

import json

from app.ai.providers.base import AIProvider
from app.ai.providers.google_provider import GoogleAIProvider
from app.ai.providers.openai_provider import OpenAIProvider
from app.core.config import get_settings


def _get_provider() -> AIProvider:
    settings = get_settings()
    provider_name = settings.ai.default_provider
    if provider_name == "openai":
        return OpenAIProvider()
    elif provider_name == "google":
        return GoogleAIProvider()
    else:
        raise ValueError(f"Unknown AI provider: {provider_name}")


class AIService:
    def __init__(self, provider: AIProvider | None = None) -> None:
        self.provider = provider or _get_provider()

    async def clarify_requirement(self, requirement_text: str) -> dict:
        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个专业的需求分析师。你的任务是分析给定的需求描述，"
                    "找出其中模糊、不完整或可能产生歧义的部分，并提出澄清建议。\n"
                    "请以JSON格式返回，包含以下字段：\n"
                    '- "issues": 发现的问题列表，每个问题包含 "description" 和 "suggestion"\n'
                    '- "improved_description": 改进后的需求描述\n'
                    '- "questions": 需要向需求提出者确认的问题列表'
                ),
            },
            {
                "role": "user",
                "content": f"请分析以下需求并提出澄清建议：\n\n{requirement_text}",
            },
        ]
        response = await self.provider.chat_completion(messages)
        try:
            return json.loads(response)
        except json.JSONDecodeError:
            return {"raw_response": response}

    async def split_requirement(
        self, requirement_text: str, requirement_type: str
    ) -> dict:
        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个专业的需求分析师。你的任务是将一个大的需求拆分为更小的、"
                    "可管理的子需求。每个子需求应该是独立可交付的。\n"
                    "请以JSON格式返回，包含以下字段：\n"
                    '- "sub_requirements": 子需求列表，每个包含 "title", "description", '
                    '"type", "priority", "acceptance_criteria"\n'
                    '- "rationale": 拆分的理由和说明'
                ),
            },
            {
                "role": "user",
                "content": (
                    f"请将以下{requirement_type}类型的需求拆分为子需求：\n\n"
                    f"{requirement_text}"
                ),
            },
        ]
        response = await self.provider.chat_completion(messages)
        try:
            return json.loads(response)
        except json.JSONDecodeError:
            return {"raw_response": response}

    async def brainstorm_requirement(
        self, requirement_text: str, context: str = ""
    ) -> dict:
        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个经验丰富的产品经理和技术架构师。你的任务是围绕给定的需求进行头脑风暴，"
                    "提供多角度的思考和建议。\n"
                    "请以JSON格式返回，包含以下字段：\n"
                    '- "perspectives": 从不同角度的分析列表，每个包含 "angle" 和 "insights"\n'
                    '- "risks": 潜在风险列表\n'
                    '- "opportunities": 可能的机会和改进点\n'
                    '- "technical_considerations": 技术实现方面的考虑\n'
                    '- "user_impact": 对用户的影响分析'
                ),
            },
            {
                "role": "user",
                "content": (
                    f"请围绕以下需求进行头脑风暴：\n\n{requirement_text}"
                    + (f"\n\n背景信息：{context}" if context else "")
                ),
            },
        ]
        response = await self.provider.chat_completion(messages)
        try:
            return json.loads(response)
        except json.JSONDecodeError:
            return {"raw_response": response}

    async def generate_test_cases(
        self, requirement_text: str, test_type: str = "functional"
    ) -> dict:
        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个专业的测试工程师。你的任务是根据给定的需求生成测试用例。\n"
                    "请以JSON格式返回，包含以下字段：\n"
                    '- "test_cases": 测试用例列表，每个包含 "title", "description", '
                    '"preconditions", "steps"(步骤列表), "expected_result", "priority"\n'
                    '- "coverage_notes": 测试覆盖说明'
                ),
            },
            {
                "role": "user",
                "content": (
                    f"请为以下需求生成{test_type}类型的测试用例：\n\n"
                    f"{requirement_text}"
                ),
            },
        ]
        response = await self.provider.chat_completion(messages)
        try:
            return json.loads(response)
        except json.JSONDecodeError:
            return {"raw_response": response}

    async def clarify_work_item(self, raw_text: str) -> dict:
        messages = [
            {
                "role": "system",
                "content": (
                    "你是 RDTools 的研发事项整理助手。请把原始输入整理成一个结构化研发事项。"
                    "只返回 JSON，字段包括 title, description, type, priority, "
                    "acceptance_criteria, risk, split_suggestions, routing_suggestions。"
                    "type 只能是 requirement, bug, change, task, idea, decision_follow_up, technical_debt。"
                    "priority 只能是 critical, high, medium, low。"
                ),
            },
            {"role": "user", "content": raw_text},
        ]
        response = await self.provider.chat_completion(messages)
        try:
            return json.loads(response)
        except json.JSONDecodeError:
            return {"raw_response": response}

    async def draft_release_notes(self, release_context: str) -> str:
        messages = [
            {
                "role": "system",
                "content": (
                    "你是 RDTools 的发布经理助手。请基于发布上下文生成中文发布说明，"
                    "包含发布摘要、已完成事项、验证状态、已知风险和回滚/跟进建议。"
                ),
            },
            {"role": "user", "content": release_context},
        ]
        return await self.provider.chat_completion(messages)

    async def chat(self, messages: list[dict[str, str]]) -> str:
        system_message = {
            "role": "system",
            "content": (
                "你是RDTools研发管理工具的AI助手。你可以帮助用户进行需求分析、"
                "测试用例设计、项目规划等研发相关的工作。请用中文回答。"
            ),
        }
        full_messages = [system_message] + messages
        return await self.provider.chat_completion(full_messages)


def get_ai_service() -> AIService:
    return AIService()
