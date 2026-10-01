"""Git integration service — GitHub/GitLab webhook handling."""

from __future__ import annotations

import json
import re
import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.integration import GitWorkItemLink, Integration, IntegrationEvent
from app.models.work_item import WorkItem
from app.work_items.keys import resolve_work_item_key

from app.core.observability.logging import get_logger

logger = get_logger("app.git_integration")

_WORK_ITEM_KEY_PATTERN = re.compile(r"\b([A-Z][A-Z0-9_]*-\d+)\b", re.IGNORECASE)
_LEGACY_RD_PATTERN = re.compile(r"\bRD-(\d+)\b", re.IGNORECASE)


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
                "url": c.get("url") or c.get("web_url"),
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
                "branch": (pr.get("head") or {}).get("ref", ""),
                "description": pr.get("body", "") or "",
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
                "branch": mr.get("source_branch", ""),
                "description": mr.get("description", "") or "",
            }
        return {
            "action": payload.get("action", ""),
            "pr_number": None,
            "title": "",
            "url": "",
            "branch": "",
            "description": "",
        }

    @staticmethod
    async def match_work_items(text: str, db: AsyncSession) -> list[WorkItem]:
        """Resolve every canonical or aliased project key contained in text."""
        items: list[WorkItem] = []
        seen: set[uuid.UUID] = set()
        for key in _WORK_ITEM_KEY_PATTERN.findall(text or ""):
            item = await resolve_work_item_key(db, key.upper())
            if item is not None and item.id not in seen:
                items.append(item)
                seen.add(item.id)
        # Preserve the early RD-<number>/source_summary convention for existing repositories.
        for match in _LEGACY_RD_PATTERN.finditer(text or ""):
            tag = f"RD-{match.group(1)}"
            legacy = await db.scalar(
                select(WorkItem).where(WorkItem.source_summary == tag)
            )
            if legacy is not None and legacy.id not in seen:
                items.append(legacy)
                seen.add(legacy.id)
        return items

    @staticmethod
    async def match_work_item_from_commit(
        message: str, db: AsyncSession
    ) -> WorkItem | None:
        """Resolve the first canonical key or retained legacy RD reference."""
        matches = await GitIntegrationService.match_work_items(message, db)
        return matches[0] if matches else None

    @staticmethod
    async def _save_link(
        db: AsyncSession,
        *,
        integration: Integration,
        work_item: WorkItem,
        link_type: str,
        external_id: str,
        title: str,
        url: str | None = None,
        branch: str | None = None,
        author: str | None = None,
        details: dict | None = None,
    ) -> GitWorkItemLink | None:
        external_id = external_id.strip()
        if not external_id:
            return None
        if url and not url.startswith(("https://", "http://")):
            url = None
        existing = await db.scalar(
            select(GitWorkItemLink).where(
                GitWorkItemLink.integration_id == integration.id,
                GitWorkItemLink.link_type == link_type,
                GitWorkItemLink.external_id == external_id,
                GitWorkItemLink.work_item_id == work_item.id,
            )
        )
        if existing is not None:
            return existing
        row = GitWorkItemLink(
            integration_id=integration.id,
            project_id=integration.project_id,
            work_item_id=work_item.id,
            link_type=link_type,
            external_id=external_id[:255],
            title=(title or external_id)[:500],
            url=url[:2000] if url else None,
            branch=branch[:255] if branch else None,
            author=author[:255] if author else None,
            details=details or {},
        )
        try:
            async with db.begin_nested():
                db.add(row)
                await db.flush()
        except IntegrityError:
            return await db.scalar(
                select(GitWorkItemLink).where(
                    GitWorkItemLink.integration_id == integration.id,
                    GitWorkItemLink.link_type == link_type,
                    GitWorkItemLink.external_id == external_id[:255],
                    GitWorkItemLink.work_item_id == work_item.id,
                )
            )
        return row

    async def handle_push(
        self, db: AsyncSession, integration_id: str, payload: dict
    ) -> dict:
        """Process a push and persist matching commit/branch links only."""
        commits = self.parse_push_commits(payload)
        integration = await db.get(Integration, uuid.UUID(integration_id))
        integration_project_id = integration.project_id if integration is not None else None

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

        if integration is None:
            raise ValueError("git_integration_not_found")

        matched = []
        for commit in commits:
            item_text = f"{commit['message']}\n{commit['branch']}"
            work_items = await self.match_work_items(item_text, db)
            if not work_items:
                continue
            for work_item in work_items:
                entry = {
                    "commit_sha": commit["commit_sha"],
                    "work_item_id": str(work_item.id),
                    "source_summary": work_item.source_summary,
                }
                if work_item.project_id != integration_project_id:
                    entry["skipped"] = "item_not_in_integration_project"
                    matched.append(entry)
                    continue
                if duplicate_delivery:
                    entry["skipped"] = "duplicate_delivery"
                    matched.append(entry)
                    continue

                await self._save_link(
                    db,
                    integration=integration,
                    work_item=work_item,
                    link_type="commit",
                    external_id=commit["commit_sha"],
                    title=commit["message"],
                    url=commit.get("url"),
                    branch=commit["branch"],
                    author=commit["author"],
                    details={"message": commit["message"]},
                )
                if commit["branch"]:
                    await self._save_link(
                        db,
                        integration=integration,
                        work_item=work_item,
                        link_type="branch",
                        external_id=commit["branch"],
                        title=commit["branch"],
                        branch=commit["branch"],
                        details={"commit_sha": commit["commit_sha"]},
                    )

                entry["linked"] = True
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
        integration = await db.get(Integration, uuid.UUID(integration_id))
        if integration is None:
            raise ValueError("git_integration_not_found")
        references = await self.match_work_items(
            "\n".join((
                str(pr_info.get("title") or ""),
                str(pr_info.get("description") or ""),
                str(pr_info.get("branch") or ""),
            )),
            db,
        )
        linked: list[dict] = []
        for item in references:
            if item.project_id != integration.project_id:
                continue
            pr_number = str(pr_info.get("pr_number") or "")
            if pr_number:
                await self._save_link(
                    db,
                    integration=integration,
                    work_item=item,
                    link_type="pull_request",
                    external_id=pr_number,
                    title=str(pr_info.get("title") or pr_number),
                    url=pr_info.get("url"),
                    branch=pr_info.get("branch"),
                    details={
                        "action": pr_info.get("action"),
                        "description": pr_info.get("description", ""),
                    },
                )
            branch = str(pr_info.get("branch") or "")
            if branch:
                await self._save_link(
                    db,
                    integration=integration,
                    work_item=item,
                    link_type="branch",
                    external_id=branch,
                    title=branch,
                    url=pr_info.get("url"),
                    branch=branch,
                    details={"pull_request": pr_number},
                )
            linked.append({"work_item_id": str(item.id), "key": item.key})
        pr_info["linked_work_items"] = linked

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
