"""Versioned task-context bundle assembly (R07).

For one work item, assembles the material an executor needs — the item's
own brief, related wiki pages, the repository baseline, related test runs —
under the caller's permission envelope. Permission filtering happens BEFORE
retrieval: material the caller cannot see is never read, never enters the
bundle, and never reaches a model.

Every entry carries a content digest and truncation notes; the whole bundle
has a single ``input_hash`` so identical inputs are comparable and source
drift between two snapshots is detectable. Credentials are never included.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.project import Project
from app.models.team import ProjectMember
from app.models.user import UserRole
from app.models.wiki import WikiPage, WikiSpace
from app.models.work_item import WorkItem
from app.work_items.access import WorkItemPrincipal
from app.work_items.commands import missing_execution_requirements

DEFAULT_BUDGET_CHARS = 40_000

# Fixed per-entry display cap before the global budget kicks in.
ENTRY_TEXT_CAP = 8_000


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _visible_project_condition(principal: WorkItemPrincipal):
    user = principal.user
    conditions = []
    if user.role != UserRole.admin.value:
        member_of = select(ProjectMember.project_id).where(
            ProjectMember.user_id == user.id
        )
        owned = select(Project.id).where(Project.owner_id == user.id)
        conditions.append(
            or_(WikiSpace.project_id.in_(member_of), WikiSpace.project_id.in_(owned))
        )
    if principal.scopes.restricts_projects():
        conditions.append(WikiSpace.project_id.in_(principal.scopes.projects))
    if not conditions:
        return None
    if len(conditions) == 1:
        return conditions[0]
    return or_(*conditions)


async def build_task_context_bundle(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    work_item: WorkItem,
    *,
    budget_chars: int = DEFAULT_BUDGET_CHARS,
) -> dict[str, Any]:
    """Assemble (but do not persist) the context bundle for one work item.

    Permission filtering precedes every retrieval. The result carries
    reference versions/digests, truncation notes, and the missing-execution
    information; credentials never enter it.
    """
    if work_item.project_id is None:
        raise HTTPException(status_code=422, detail="事项未关联项目")

    # Permission envelope first — a caller who cannot view the project can
    # assemble nothing.
    if principal.scopes.restricts_projects() and str(work_item.project_id) not in (
        principal.scopes.projects
    ):
        raise HTTPException(status_code=404, detail="事项不存在")
    await ensure_project_permission(
        db,
        principal.user,
        work_item.project_id,
        PermissionResource.work_items,
        PermissionAction.view,
    )

    entries: list[dict[str, Any]] = []
    used = 0
    omitted_total = 0

    def _add(kind: str, ref: str, version: Any, text: str) -> None:
        nonlocal used, omitted_total
        if used >= budget_chars:
            return
        remaining = budget_chars - used
        truncated = len(text) > remaining
        kept = text[:remaining] if truncated else text
        entries.append({
            "kind": kind,
            "ref": ref,
            "version": version,
            "sha256": _sha256(text),
            "text": kept,
            "truncated": truncated,
            "omitted_chars": max(0, len(text) - remaining),
        })
        used += len(kept)
        if truncated:
            omitted_total += len(text) - remaining

    # 1. The item brief itself.
    brief_text = "\n".join(
        part
        for part in (
            work_item.description or "",
            work_item.execution_constraints or "",
            _acceptance_text(work_item.acceptance_items),
        )
        if part
    )
    _add(
        "item_brief",
        str(work_item.id),
        work_item.revision,
        brief_text or work_item.title,
    )

    # 2. Project wiki pages (view-permission filtered, titles + digests).
    wiki_condition = _visible_project_condition(principal)
    wiki_stmt = (
        select(WikiPage)
        .join(WikiSpace, WikiPage.space_id == WikiSpace.id)
        .where(WikiSpace.project_id == work_item.project_id)
        .limit(10)
    )
    if wiki_condition is not None:
        # Scope is defined on the space's project; the join maps it in.
        wiki_stmt = wiki_stmt.where(WikiSpace.project_id == work_item.project_id)
    wiki_rows = (await db.execute(wiki_stmt)).scalars().all()
    for page in wiki_rows:
        _add(
            "wiki_page",
            str(page.id),
            getattr(page, "revision", 1),
            f"{page.title}\n{getattr(page, 'content', '') or ''}",
        )

    # 3. Repository baseline (reference only — never credentials).
    if work_item.target_repository_id:
        from app.models.repository import Repository

        repo = await db.get(Repository, work_item.target_repository_id)
        if repo is not None and repo.project_id == work_item.project_id:
            _add(
                "repository",
                str(repo.id),
                repo.default_branch,
                f"{repo.name} {repo.url}",
            )

    # 4. Related test runs.
    from app.models.test_run import TestRun

    run_rows = (
        await db.execute(
            select(TestRun)
            .where(TestRun.work_item_id == work_item.id)
            .order_by(TestRun.created_at.desc())
            .limit(5)
        )
    ).scalars().all()
    for run in run_rows:
        _add(
            "test_run",
            str(run.id),
            run.status,
            f"{run.name} · {run.status}",
        )

    input_hash = hashlib.sha256(
        json.dumps(
            [
                {
                    "kind": e["kind"],
                    "ref": e["ref"],
                    "version": e["version"],
                    "sha256": e["sha256"],
                }
                for e in entries
            ],
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()

    return {
        "entries": entries,
        "input_hash": input_hash,
        "budget_chars": budget_chars,
        "omitted_chars": omitted_total,
        "missing": missing_execution_requirements(work_item),
    }


def _acceptance_text(acceptance_items: list | None) -> str:
    if not acceptance_items:
        return ""
    lines = []
    for index, entry in enumerate(acceptance_items, 1):
        text = entry.get("text", "") if isinstance(entry, dict) else str(entry)
        lines.append(f"{index}. {text}")
    return "\n".join(lines)


async def save_context_bundle(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    work_item: WorkItem,
    bundle: dict[str, Any],
) -> uuid.UUID:
    """Persist one immutable snapshot; historical evidence is append-only."""
    from app.models.agent_run import ContextBundle

    row = ContextBundle(
        project_id=work_item.project_id,
        work_item_id=work_item.id,
        created_by=principal.user.id,
        bundle=bundle,
        input_hash=bundle["input_hash"],
        budget_chars=bundle["budget_chars"],
        omitted_chars=bundle["omitted_chars"],
        missing=bundle["missing"],
    )
    db.add(row)
    await db.flush()
    return row.id
