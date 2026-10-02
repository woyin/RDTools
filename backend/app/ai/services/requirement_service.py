"""AI service for requirement analysis, clarification, and decomposition."""

from __future__ import annotations

import json

from app.ai.prompt_loader import prompts
from app.ai.services.base import BaseAIService


class RequirementAIService(BaseAIService):
    """Handles requirement-related AI operations."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from app.core.config import get_settings
        self.generation_v2 = get_settings().ai.requirement_generation_v2
        self.repair_enabled = get_settings().ai.requirement_repair_enabled
        self.reasoning_effort = "low"

    async def _generate_v2(self, kind: str, prompt_name: str, source: dict, max_tokens: int) -> dict:
        from app.ai.requirement_generation import project_protocol, construct_children
        protocol = prompts.get("requirement", prompt_name, text="", project_context_section="", work_item="见user资料")
        protocol += "\n" + prompts.get("requirement", "provenance_protocol")
        messages = [{"role": "system", "content": protocol},
                    {"role": "user", "content": json.dumps(source, ensure_ascii=False, sort_keys=True)}]
        options = self._structured_response_options()
        if "reasoning_effort" in options:
            options["reasoning_effort"] = self.reasoning_effort
        response = await self.provider.chat_completion(messages, temperature=0.2, max_tokens=max_tokens, **options)
        output = project_protocol(self._parse_json(response), source, kind)
        if kind == "split":
            output = construct_children(output, source["work_item"]["type"])
        return output

    async def clarify_requirement(self, requirement_text: str) -> dict:
        prompt = prompts.get("requirement", "clarify", text=requirement_text)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def split_requirement(
        self, requirement_text: str, requirement_type: str = "feature"
    ) -> dict:
        prompt = prompts.get("requirement", "split", requirement_type=requirement_type, text=requirement_text)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def brainstorm_requirement(self, topic: str) -> dict:
        prompt = prompts.get("requirement", "brainstorm", text=topic)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.5,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def parse_requirements(self, raw_text: str, project_context: str = "") -> dict:
        if self.generation_v2:
            budget = 4096 if len(raw_text) > 250 or "各建" in raw_text else 3072
            return await self._generate_v2("create", "parse", {"raw_text": raw_text, "project_context": project_context}, budget)
        project_context_section = f"\n\n项目上下文：{project_context}" if project_context else ""
        prompt = prompts.get("requirement", "parse", project_context_section=project_context_section, text=raw_text)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=2048,
            **self._structured_response_options(),
        )
        return self._parse_json(response)

    async def analyze_requirement(
        self, text: str, analysis_types: list[str] | None = None
    ) -> dict:
        types_str = ", ".join(analysis_types) if analysis_types else "completeness, ambiguity, feasibility, testability"
        prompt = prompts.get("requirement", "analyze", analysis_types=types_str, text=text)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def decompose_requirement(self, text: str, strategy: str = "horizontal") -> dict:
        prompt = prompts.get("requirement", "decompose", strategy=strategy, text=text)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def generate_stories(self, text: str) -> dict:
        prompt = prompts.get("requirement", "generate_stories", text=text)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def refine_work_item(self, snapshot: dict) -> dict:
        if self.generation_v2:
            return await self._generate_v2("refine", "refine_work_item", {"work_item": snapshot}, 3072)
        prompt = prompts.get(
            "requirement", "refine_work_item",
            work_item=json.dumps(snapshot, ensure_ascii=False, sort_keys=True),
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=2048,
            **self._structured_response_options(),
        )
        return self._parse_json(response)

    async def decompose_work_item(self, snapshot: dict, *, mode: str = "children") -> dict:
        if mode == "children" and snapshot.get("type") == "subtask":
            return {"items": [], "clarification_questions": ["subtask 不能继续拆分层级"], "assumptions": []}
        if self.generation_v2 and mode == "children":
            return await self._generate_v2("split", "decompose_work_item", {"work_item": snapshot}, 4096)
        prompt_name = "decompose_work_item" if mode == "children" else "acceptance_items"
        prompt = prompts.get(
            "requirement", prompt_name,
            work_item=json.dumps(snapshot, ensure_ascii=False, sort_keys=True),
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=3072,
            **self._structured_response_options(),
        )
        output = self._parse_json(response)
        if mode == "children":
            from app.ai.requirement_generation import construct_children
            output = construct_children(output, snapshot["type"])
        return output

    async def summarize_work_item(self, source_text: str, *, max_length: str = "medium") -> dict:
        guides = {
            "short": "用不超过100字总结",
            "medium": "用不超过250字总结",
            "detailed": "用不超过800字总结",
        }
        prompt = prompts.get(
            "requirement", "summarize",
            length_guide=guides[max_length],
            text=source_text,
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=1536,
        )
        return self._parse_json(response)

    async def analyze_dependencies(
        self, work_items_json: str, new_item_description: str = ""
    ) -> dict:
        new_item_section = f"\n\n新工作项描述：{new_item_description}" if new_item_description else ""
        prompt = prompts.get("requirement", "dependencies", new_item_section=new_item_section, work_items=work_items_json)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)
