"""AI service for meeting intelligence and semantic search."""

from __future__ import annotations

from app.ai.prompt_loader import prompts
from app.ai.services.base import BaseAIService
from app.core.observability.logging import get_logger

logger = get_logger("app.ai.services.intelligence")


class IntelligenceAIService(BaseAIService):
    """Handles meeting intelligence and semantic search operations."""

    async def extract_meeting_actions(
        self, meeting_notes: str, project_id: str | None = None
    ) -> dict:
        """Extract action items from meeting notes and optionally create work items."""
        prompt = prompts.get("intelligence", "extract_meeting_actions", meeting_notes=meeting_notes)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=2048,
        )
        result = self._parse_json(response)

        # If db available and project_id provided, auto-create work items
        if self.db and project_id:
            from app.ai.services.mutating_service import MutatingAIService

            mutating = MutatingAIService(
                provider=self.provider, db=self.db, current_user=self.current_user
            )
            created_items = []
            for item in result.get("action_items", []):
                try:
                    wi_result = await mutating.create_work_item(
                        title=item.get("title", "会议行动项"),
                        project_id=project_id,
                        description=item.get("description", ""),
                        item_type=item.get("type", "task"),
                        priority=item.get("priority", "medium"),
                    )
                    if wi_result.get("created"):
                        created_items.append(wi_result)
                except Exception as exc:
                    logger.warning("Failed to create work item from meeting: %s", exc)
            result["created_work_items"] = created_items

        return result

    async def semantic_search(self, query: str, candidates: list[dict]) -> dict:
        """AI-powered semantic search over candidate entities using LLM ranking."""
        if not candidates:
            return {"results": [], "total": 0}

        limited = candidates[:50]
        items_text = "\n".join(
            f"[{i}] {c.get('title', c.get('name', ''))}: {c.get('description', c.get('content', ''))[:200]}"
            for i, c in enumerate(limited)
        )
        prompt = prompts.get("intelligence", "semantic_search", query=query, candidates=items_text)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.1,
            max_tokens=1024,
        )
        parsed = self._parse_json(response)

        results = []
        for r in parsed.get("results", []):
            idx = r.get("index", 0)
            if 0 <= idx < len(limited):
                results.append({
                    **limited[idx],
                    "relevance_score": r.get("score", 0),
                    "match_reason": r.get("reason", ""),
                })
        return {"results": results, "total": len(results)}

    async def chat(self, messages: list[dict[str, str]]) -> str:
        """Simple chat completion (non-JSON)."""
        response = await self.provider.chat_completion(
            messages, temperature=0.5, max_tokens=1024,
        )
        return response

    async def draft_release_notes(self, release_context: str) -> str:
        """Draft release notes from context.

        R6-F01: an empty answer is an explicit upstream failure rather than a
        silent blank release note.
        """
        prompt = prompts.get("intelligence", "draft_release_notes", release_context=release_context)
        response = await self.provider.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=2048,
        )
        if not isinstance(response, str) or not response.strip():
            from app.ai.providers.base import AIEmptyResponseError

            raise AIEmptyResponseError("Upstream AI returned empty release notes")
        return response
