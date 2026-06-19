"""AI service for meeting intelligence and semantic search."""

from __future__ import annotations

from app.ai.services.base import BaseAIService
from app.core.observability.logging import get_logger

logger = get_logger("app.ai.services.intelligence")


class IntelligenceAIService(BaseAIService):
    """Handles meeting intelligence and semantic search operations."""

    async def extract_meeting_actions(
        self, meeting_notes: str, project_id: str | None = None
    ) -> dict:
        """Extract action items from meeting notes and optionally create work items."""
        prompt = (
            "你是一个会议记录分析专家。从以下会议纪要中提取所有行动项。\n\n"
            f"会议纪要：\n{meeting_notes}\n\n"
            "请提取每个行动项并输出 JSON：\n"
            '{"action_items": ['
            '{"title": "行动项标题", "description": "详细描述", '
            '"assignee_hint": "建议负责人（如有）", '
            '"priority": "high/medium/low", '
            '"type": "task/bug/requirement", '
            '"deadline_hint": "截止日期提示（如有）", '
            '"confidence": 0.9},'
            '], "decisions": ["决策1", "决策2"], "risks": ["风险1"]}'
        )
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
        prompt = (
            "你是一个搜索引擎专家。根据用户查询，对以下条目按相关性排序。\n\n"
            f"用户查询：{query}\n\n"
            f"候选条目：\n{items_text}\n\n"
            "请输出 JSON，按相关性从高到低排列（最多返回 10 个）：\n"
            '{"results": [{"index": 0, "score": 0.95, "reason": "匹配原因"}]}'
        )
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
        """Draft release notes from context."""
        prompt = (
            "你是一个发布说明撰写专家。根据以下发布信息撰写 Release Notes。\n"
            "使用 Markdown 格式，包含：新功能、改进、修复、已知问题。\n"
        )
        response = await self.provider.chat_completion(
            [{"role": "user", "content": f"{prompt}\n\n发布信息：{release_context}"}],
            temperature=0.3,
            max_tokens=2048,
        )
        return response
