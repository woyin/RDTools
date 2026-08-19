"""Wiki use-case module: spaces, pages (with versioning), comments, search.

Encapsulates authorization, persistence rules, and serialization so the
router only maps HTTP. Per ADR 0004 (use-case deep modules).
"""

from __future__ import annotations

import uuid

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.models.wiki import WikiComment, WikiPage, WikiPageVersion, WikiSpace
from app.wiki.schemas import (
    WikiCommentResponse,
    WikiPageResponse,
    WikiPageTreeResponse,
    WikiPageVersionResponse,
    WikiSearchResult,
)


# ---------------------------------------------------------------------------
# Serialization
# ---------------------------------------------------------------------------

def _page_response(page: WikiPage) -> WikiPageResponse:
    resp = WikiPageResponse.model_validate(page)
    if page.author:
        resp.author_name = page.author.full_name or page.author.username
    return resp


def _version_response(version: WikiPageVersion) -> WikiPageVersionResponse:
    resp = WikiPageVersionResponse.model_validate(version)
    if version.editor:
        resp.editor_name = version.editor.full_name or version.editor.username
    return resp


def _comment_response(comment: WikiComment) -> WikiCommentResponse:
    resp = WikiCommentResponse.model_validate(comment)
    if comment.author:
        resp.author_name = comment.author.full_name or comment.author.username
    return resp


def build_page_tree(pages: list[WikiPage]) -> list[WikiPageTreeResponse]:
    # Two-pass assembly: never touch WikiPage.children (lazy="select" raises
    # MissingGreenlet on async sessions); group nodes by parent_id instead.
    nodes = {page.id: WikiPageTreeResponse.model_validate(page) for page in pages}
    for page in pages:
        node = nodes[page.id]
        if page.author:
            node.author_name = page.author.full_name or page.author.username
        node.children = []
    roots: list[WikiPageTreeResponse] = []
    for page in pages:
        node = nodes[page.id]
        parent = nodes.get(page.parent_id) if page.parent_id else None
        if parent is not None:
            parent.children.append(node)
        else:
            roots.append(node)
    for node in nodes.values():
        node.children.sort(key=lambda child: child.sort_order)
    return sorted(roots, key=lambda node: node.sort_order)


# ---------------------------------------------------------------------------
# Authorization + loading
# ---------------------------------------------------------------------------

async def authorize_project(
    db: AsyncSession,
    user: User,
    project_id: uuid.UUID,
    action: PermissionAction,
) -> None:
    await ensure_project_permission(
        db, user, project_id, PermissionResource.projects, action
    )


async def space_project_id(db: AsyncSession, space_id: uuid.UUID) -> uuid.UUID:
    result = await db.execute(select(WikiSpace.project_id).where(WikiSpace.id == space_id))
    pid = result.scalar_one_or_none()
    if pid is None:
        raise HTTPException(status_code=404, detail="Wiki空间不存在")
    return pid


async def page_project_id(db: AsyncSession, page_id: uuid.UUID) -> uuid.UUID:
    result = await db.execute(
        select(WikiSpace.project_id)
        .join(WikiPage, WikiPage.space_id == WikiSpace.id)
        .where(WikiPage.id == page_id)
    )
    pid = result.scalar_one_or_none()
    if pid is None:
        raise HTTPException(status_code=404, detail="Wiki页面不存在")
    return pid


async def _get_space(db: AsyncSession, space_id: uuid.UUID) -> WikiSpace:
    result = await db.execute(select(WikiSpace).where(WikiSpace.id == space_id))
    space = result.scalar_one_or_none()
    if not space:
        raise HTTPException(status_code=404, detail="Wiki空间不存在")
    return space


async def _get_page(db: AsyncSession, page_id: uuid.UUID) -> WikiPage:
    result = await db.execute(select(WikiPage).where(WikiPage.id == page_id))
    page = result.scalar_one_or_none()
    if not page:
        raise HTTPException(status_code=404, detail="Wiki页面不存在")
    return page


async def get_comment(db: AsyncSession, comment_id: uuid.UUID) -> WikiComment:
    result = await db.execute(select(WikiComment).where(WikiComment.id == comment_id))
    comment = result.scalar_one_or_none()
    if not comment:
        raise HTTPException(status_code=404, detail="评论不存在")
    return comment


# ---------------------------------------------------------------------------
# Spaces
# ---------------------------------------------------------------------------

async def list_spaces(db: AsyncSession, project_id: uuid.UUID) -> list[WikiSpace]:
    result = await db.execute(select(WikiSpace).where(WikiSpace.project_id == project_id))
    return list(result.scalars().all())


async def create_space(db: AsyncSession, data: dict) -> WikiSpace:
    space = WikiSpace(**data)
    db.add(space)
    await db.flush()
    await db.refresh(space)
    return space


async def get_space(db: AsyncSession, space_id: uuid.UUID) -> WikiSpace:
    return await _get_space(db, space_id)


async def update_space(db: AsyncSession, space_id: uuid.UUID, update_data: dict) -> WikiSpace:
    space = await _get_space(db, space_id)
    for field, value in update_data.items():
        setattr(space, field, value)
    await db.flush()
    await db.refresh(space)
    return space


async def delete_space(db: AsyncSession, space_id: uuid.UUID) -> None:
    space = await _get_space(db, space_id)
    await db.delete(space)
    await db.flush()


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------

async def list_pages(db: AsyncSession, space_id: uuid.UUID) -> list[WikiPageResponse]:
    result = await db.execute(
        select(WikiPage).where(
            WikiPage.space_id == space_id, WikiPage.is_archived == False  # noqa: E712
        )
    )
    return [_page_response(p) for p in result.scalars().all()]


async def get_page_tree(db: AsyncSession, space_id: uuid.UUID) -> list[WikiPageTreeResponse]:
    result = await db.execute(
        select(WikiPage).where(
            WikiPage.space_id == space_id, WikiPage.is_archived == False  # noqa: E712
        )
    )
    return build_page_tree(list(result.scalars().all()))


async def create_page(
    db: AsyncSession, user: User, data: dict
) -> WikiPageResponse:
    page = WikiPage(**data, author_id=user.id)
    db.add(page)
    await db.flush()
    await db.refresh(page)

    # Auto-create version 1
    db.add(WikiPageVersion(
        page_id=page.id,
        content=page.content or "",
        version_number=1,
        edited_by=user.id,
        edit_summary="初始版本",
    ))
    await db.flush()

    return _page_response(page)


async def get_page(db: AsyncSession, page_id: uuid.UUID) -> WikiPageResponse:
    return _page_response(await _get_page(db, page_id))


async def update_page(
    db: AsyncSession, user: User, page_id: uuid.UUID, data: dict
) -> WikiPageResponse:
    page = await _get_page(db, page_id)

    edit_summary = data.pop("edit_summary", None)
    content_changed = "content" in data and data["content"] != page.content

    for field, value in data.items():
        setattr(page, field, value)
    await db.flush()

    # Create a new version when content changes
    if content_changed:
        latest = await db.execute(
            select(func.coalesce(func.max(WikiPageVersion.version_number), 0)).where(
                WikiPageVersion.page_id == page_id
            )
        )
        next_version = (latest.scalar() or 0) + 1
        db.add(WikiPageVersion(
            page_id=page.id,
            content=page.content or "",
            version_number=next_version,
            edited_by=user.id,
            edit_summary=edit_summary,
        ))
        await db.flush()

    await db.refresh(page)
    return _page_response(page)


async def delete_page(db: AsyncSession, page_id: uuid.UUID) -> None:
    page = await _get_page(db, page_id)
    page.is_archived = True
    await db.flush()


# ---------------------------------------------------------------------------
# Versions
# ---------------------------------------------------------------------------

async def list_page_versions(
    db: AsyncSession, page_id: uuid.UUID
) -> list[WikiPageVersionResponse]:
    result = await db.execute(
        select(WikiPageVersion)
        .where(WikiPageVersion.page_id == page_id)
        .order_by(WikiPageVersion.version_number.desc())
    )
    return [_version_response(v) for v in result.scalars().all()]


async def get_page_version(
    db: AsyncSession, page_id: uuid.UUID, version_id: uuid.UUID
) -> WikiPageVersionResponse:
    result = await db.execute(
        select(WikiPageVersion).where(
            WikiPageVersion.id == version_id,
            WikiPageVersion.page_id == page_id,
        )
    )
    version = result.scalar_one_or_none()
    if not version:
        raise HTTPException(status_code=404, detail="版本不存在")
    return _version_response(version)


# ---------------------------------------------------------------------------
# Comments
# ---------------------------------------------------------------------------

async def list_comments(db: AsyncSession, page_id: uuid.UUID) -> list[WikiCommentResponse]:
    result = await db.execute(
        select(WikiComment)
        .where(WikiComment.page_id == page_id)
        .order_by(WikiComment.created_at)
    )
    return [_comment_response(c) for c in result.scalars().all()]


async def create_comment(
    db: AsyncSession, user: User, page_id: uuid.UUID, data: dict
) -> WikiCommentResponse:
    # Verify page exists
    page_result = await db.execute(select(WikiPage).where(WikiPage.id == page_id))
    if not page_result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Wiki页面不存在")

    comment = WikiComment(page_id=page_id, author_id=user.id, **data)
    db.add(comment)
    await db.flush()
    await db.refresh(comment)
    return _comment_response(comment)


async def delete_comment(
    db: AsyncSession, user: User, comment_id: uuid.UUID
) -> None:
    comment = await get_comment(db, comment_id)
    if comment.author_id != user.id:
        raise HTTPException(status_code=403, detail="只能删除自己的评论")
    await db.delete(comment)
    await db.flush()


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------

async def search_pages(
    db: AsyncSession, q: str, project_id: uuid.UUID
) -> list[WikiSearchResult]:
    pattern = f"%{q}%"
    result = await db.execute(
        select(
            WikiPage.id.label("page_id"),
            WikiPage.title,
            WikiSpace.name.label("space_name"),
            func.substr(WikiPage.content, 1, 200).label("snippet"),
            WikiPage.updated_at,
        )
        .join(WikiSpace, WikiPage.space_id == WikiSpace.id)
        .where(
            WikiSpace.project_id == project_id,
            WikiPage.is_archived == False,  # noqa: E712
            or_(
                WikiPage.title.ilike(pattern),
                WikiPage.content.ilike(pattern),
            ),
        )
        .order_by(WikiPage.updated_at.desc())
    )
    return [WikiSearchResult(**row._mapping) for row in result.all()]
