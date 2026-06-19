"""Git integration service — GitHub/GitLab webhook handling."""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.integration import IntegrationEvent
from app.models.work_item import WorkItem

from app.core.observability.logging import get_logger

logger = get_logger("app.git_integration")

_RD_PATTERN = re.compile(r"RD-(\d+)", re.IGNORECASE)


class GitIntegrationService:
    @staticmethod
    def parse_push_commits(payload: dict) -> list[dict]:
        """Extract commit info from a GitHub/GitLab push webhook payload."""
        commits = payload.get("commits", [])
        ref = payload.get("ref", "")
        branch = ref.replace("refs/heads/", "") if ref.startswith("refs/heads/") else ref
        result = []
        for c in commits:
            result.append({
                "commit_sha": c.get("id", ""),
                "message": c.get("message", ""),
                "author": c.get("author", {}).get("name", ""),
                "branch": branch,
            })
        return result

    @staticmethod
    def parse_pull_request(payload: dict) -> dict:
        """Extract PR info from GitHub/GitLab webhook payload."""
        # GitHub format
        if "pull_request" in payload:
            pr = payload["pull_request"]
            return {
                "action": payload.get("action", ""),
                "pr_number": pr.get("number", payload.get("number")),
                "title": pr.get("title", ""),
                "url": pr.get("html_url", ""),
            }
        # GitLab format
        if "merge_request" in payload or payload.get("object_kind") == "merge_request":
            mr = payload.get("merge_request", payload.get("object_attributes", {}))
            return {
                "action": payload.get("object_attributes", {}).get(
                    "action", mr.get("action", payload.get("state", ""))
                ),
                "pr_number": mr.get("iid", mr.get("number")),
                "title": mr.get("title", ""),
                "url": mr.get("url", mr.get("html_url", "")),
            }
        return {
            "action": payload.get("action", ""),
            "pr_number": None,
            "title": "",
            "url": "",
        }

    @staticmethod
    async def match_work_item_from_commit(
        message: str, db: AsyncSession
    ) -> WorkItem | None:
        """Parse 'RD-123' pattern from commit message and match by source_summary."""
        match = _RD_PATTERN.search(message)
        if not match:
            return None
        tag = f"RD-{match.group(1)}"
        result = await db.execute(
            select(WorkItem).where(WorkItem.source_summary == tag)
        )
        return result.scalar_one_or_none()

    async def handle_push(
        self, db: AsyncSession, integration_id: str, payload: dict
    ) -> dict:
        """Process push event: parse commits, match and update work items."""
        commits = self.parse_push_commits(payload)
        matched = []
        for commit in commits:
            work_item = await self.match_work_item_from_commit(
                commit["message"], db
            )
            if work_item:
                matched.append({
                    "commit_sha": commit["commit_sha"],
                    "work_item_id": str(work_item.id),
                    "source_summary": work_item.source_summary,
                })

        event = IntegrationEvent(
            integration_id=integration_id,
            event_type="push",
            external_id=payload.get("after", payload.get("checkout_sha", "")),
            payload=json.dumps(payload),
            processed=True,
            result=json.dumps({"commits_count": len(commits), "matched": matched}),
        )
        db.add(event)
        await db.flush()

        return {
            "commits_processed": len(commits),
            "work_items_matched": len(matched),
            "details": matched,
        }

    async def handle_pr_event(
        self, db: AsyncSession, integration_id: str, payload: dict
    ) -> dict:
        """Process pull request / merge request event."""
        pr_info = self.parse_pull_request(payload)

        event = IntegrationEvent(
            integration_id=integration_id,
            event_type="pull_request",
            external_id=str(pr_info.get("pr_number", "")),
            payload=json.dumps(payload),
            processed=True,
            result=json.dumps(pr_info),
        )
        db.add(event)
        await db.flush()

        return pr_info
