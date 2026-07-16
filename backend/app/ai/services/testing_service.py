"""AI service for test generation, coverage analysis, and acceptance."""

from __future__ import annotations

from app.ai.prompt_loader import prompts
from app.ai.services.base import BaseAIService


class TestingAIService(BaseAIService):
    __test__ = False
    """Handles testing-related AI operations."""

    async def generate_test_cases(
        self, requirement_text: str, test_type: str = "functional"
    ) -> dict:
        prompt = prompts.get("testing", "generate_test_cases", test_type=test_type, text=requirement_text)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=2048,
        )
        return self._parse_json(response)

    async def generate_test_plan(self, text: str) -> dict:
        prompt = prompts.get("testing", "generate_test_plan", text=text)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=2048,
        )
        return self._parse_json(response)

    async def analyze_test_coverage(self, text: str) -> dict:
        prompt = prompts.get("testing", "analyze_test_coverage", text=text)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def generate_acceptance_checklist(self, text: str) -> dict:
        prompt = prompts.get("testing", "generate_acceptance_checklist", text=text)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def verify_acceptance(self, text: str, criteria: list[str] | None = None) -> dict:
        criteria_str = "\n".join(f"- {c}" for c in criteria) if criteria else "从需求中提取"
        prompt = prompts.get("testing", "verify_acceptance", criteria=criteria_str, text=text)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def generate_acceptance_report(self, text: str) -> dict:
        prompt = prompts.get("testing", "generate_acceptance_report", text=text)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)

    async def analyze_test_failure(self, test_output: str, test_name: str = "") -> dict:
        prompt = prompts.get("testing", "analyze_test_failure", test_name=test_name, test_output=test_output)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=1024,
        )
        return self._parse_json(response)
