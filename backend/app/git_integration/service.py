"""Git integration service — GitHub/GitLab webhook handling."""

from __future__ import annotations

import json
import re
import uuid

from typing import cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.integration import Integration, IntegrationEvent
from app.models.user import User
from app.models.work_item import WorkItem
from app.work_items.status import WorkItemStatusRejected, change_work_item_status

from app.core.observability.logging import get_logger

logger = get_logger("app.git_integration")

_RD_PATTERN = re.compile(r"RD-(\d+)", re.IGNORECASE)


class _SystemActor:
    """Identity for integration-driven transitions (no human user).

    Structurally satisfies the fields the status use case touches (id for
    the audit attribution, actor_type); permission checks are skipped for
    this internal path.
    """

    id: uuid.UUID | None = None
    actor_type: str = "system"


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
        """Process push event: parse commits, match and advance work items.

        Advancement runs through the governed status use case with a system
        actor scoped to the integration's own project: a forged reference to
        another project's item is recorded as unprocessed, invalid workflow
        moves leave the status untouched, and a duplicate delivery (same
        head SHA) never re-advances or re-audits.
        """
        commits = self.parse_push_commits(payload)
        integration = await db.get(Integration, uuid.UUID(integration_id))
        integration_project_id = (
            integration.project_id if integration is not None else None
        )

        external_id = payload.get("after", payload.get("checkout_sha", ""))
        duplicate_delivery = False
        if external_id:
            existing = await db.execute(
                select(IntegrationEvent).where(
                    IntegrationEvent.integration_id == uuid.UUID(integration_id),
                    IntegrationEvent.event_type == "push",
                    IntegrationEvent.external_id == external_id,
                )
            )
            duplicate_delivery = existing.scalar_one_or_none() is not None

        matched = []
        for commit in commits:
            work_item = await self.match_work_item_from_commit(
                commit["message"], db
            )
            if not work_item:
                continue
            entry = {
                "commit_sha": commit["commit_sha"],
                "work_item_id": str(work_item.id),
                "source_summary": work_item.source_summary,
            }
            if duplicate_delivery:
                entry["skipped"] = "duplicate_delivery"
                matched.append(entry)
                continue
            if (
                integration_project_id is None
                or work_item.project_id != integration_project_id
            ):
                # A reference to an item outside this integration's project
                # is not trusted: record why, change nothing.
                entry["skipped"] = "item_not_in_integration_project"
                matched.append(entry)
                continue

            before_status = work_item.status
            next_status = (
                "in_progress" if before_status == "ready_for_planning" else None
            )
            if next_status is None:
                entry["skipped"] = f"no_transition_from_{before_status}"
                matched.append(entry)
                continue
            try:
                updated = await change_work_item_status(
                    db,
                    cast(User, _SystemActor()),
                    work_item.id,
                    next_status,
                    work_item=work_item,
                    check_permission=False,
                    entrypoint="git_integration",
                    actor_type="system",
                )
                entry["status"] = updated.status
            except WorkItemStatusRejected as exc:
                entry["skipped"] = f"invalid_transition: {exc}"
            matched.append(entry)

        event = IntegrationEvent(
            integration_id=uuid.UUID(integration_id),
            event_type="push",
            external_id=external_id,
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
