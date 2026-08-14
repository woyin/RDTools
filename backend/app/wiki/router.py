"""Wiki router: spaces, pages (with versioning), comments, and search."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select, or_, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.models.wiki import WikiSpace, WikiPage, WikiPageVersion, WikiComment
from app.wiki.schemas import (
    WikiCommentCreate,
    WikiCommentResponse,
    WikiPageCreate,
    WikiPageResponse,
    WikiPageTreeResponse,
    WikiPageUpdate,
    WikiPageVersionResponse,
    WikiSearchResult,
    WikiSpaceCreate,
    WikiSpaceResponse,
    WikiSpaceUpdate,
)

router = APIRouter(prefix="/wiki", tags=["wiki"])


# ---------------------------------------------------------------------------
# Helpers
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


def _build_page_tree(pages: list[WikiPage]) -> list[WikiPageTreeResponse]:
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


async def _space_project_id(db: AsyncSession, space_id: uuid.UUID) -> uuid.UUID:
    result = await db.execute(select(WikiSpace.project_id).where(WikiSpace.id == space_id))
    pid = result.scalar_one_or_none()
    if pid is None:
        raise HTTPException(status_code=404, detail="Wiki空间不存在")
    return pid

async def _page_project_id(db: AsyncSession, page_id: uuid.UUID) -> uuid.UUID:
    result = await db.execute(
        select(WikiSpace.project_id)
        .join(WikiPage, WikiPage.space_id == WikiSpace.id)
        .where(WikiPage.id == page_id)
    )
    pid = result.scalar_one_or_none()
    if pid is None:
        raise HTTPException(status_code=404, detail="Wiki页面不存在")
    return pid

# ===========================================================================
# Spaces
# ===========================================================================

@router.get("/spaces", response_model=list[WikiSpaceResponse])
async def list_spaces(
    project_id: uuid.UUID = Query(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.view
    )
    result = await db.execute(
        select(WikiSpace).where(WikiSpace.project_id == project_id)
    )
    return result.scalars().all()


@router.post(
    "/spaces", response_model=WikiSpaceResponse, status_code=status.HTTP_201_CREATED
)
async def create_space(
    data: WikiSpaceCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, data.project_id, PermissionResource.projects, PermissionAction.edit
    )
    space = WikiSpace(**data.model_dump())
    db.add(space)
    await db.flush()
    await db.refresh(space)
    return space


@router.get("/spaces/{space_id}", response_model=WikiSpaceResponse)
async def get_space(
    space_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(WikiSpace).where(WikiSpace.id == space_id))
    space = result.scalar_one_or_none()
    if not space:
        raise HTTPException(status_code=404, detail="Wiki空间不存在")
    await ensure_project_permission(
        db, current_user, space.project_id, PermissionResource.projects, PermissionAction.view
    )
    return space


@router.put("/spaces/{space_id}", response_model=WikiSpaceResponse)
async def update_space(
    space_id: uuid.UUID,
    data: WikiSpaceUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(WikiSpace).where(WikiSpace.id == space_id))
    space = result.scalar_one_or_none()
    if not space:
        raise HTTPException(status_code=404, detail="Wiki空间不存在")
    await ensure_project_permission(
        db, current_user, space.project_id, PermissionResource.projects, PermissionAction.edit
    )

    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(space, field, value)

    await db.flush()
    await db.refresh(space)
    return space


@router.delete("/spaces/{space_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_space(
    space_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(WikiSpace).where(WikiSpace.id == space_id))
    space = result.scalar_one_or_none()
    if not space:
        raise HTTPException(status_code=404, detail="Wiki空间不存在")
    await ensure_project_permission(
        db, current_user, space.project_id, PermissionResource.projects, PermissionAction.delete
    )

    await db.delete(space)
    await db.flush()


# ===========================================================================
# Pages
# ===========================================================================

@router.get("/pages", response_model=list[WikiPageResponse])
async def list_pages(
    space_id: uuid.UUID = Query(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pid = await _space_project_id(db, space_id)
    await ensure_project_permission(
        db, current_user, pid, PermissionResource.projects, PermissionAction.view
    )
    result = await db.execute(
        select(WikiPage).where(
            WikiPage.space_id == space_id, WikiPage.is_archived == False  # noqa: E712
        )
    )
    return [_page_response(p) for p in result.scalars().all()]


@router.get("/pages/tree", response_model=list[WikiPageTreeResponse])
async def get_page_tree(
    space_id: uuid.UUID = Query(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pid = await _space_project_id(db, space_id)
    await ensure_project_permission(
        db, current_user, pid, PermissionResource.projects, PermissionAction.view
    )
    result = await db.execute(
        select(WikiPage).where(
            WikiPage.space_id == space_id, WikiPage.is_archived == False  # noqa: E712
        )
    )
    pages = result.scalars().all()
    return _build_page_tree(list(pages))


@router.post(
    "/pages", response_model=WikiPageResponse, status_code=status.HTTP_201_CREATED
)
async def create_page(
    data: WikiPageCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pid = await _space_project_id(db, data.space_id)
    await ensure_project_permission(
        db, current_user, pid, PermissionResource.projects, PermissionAction.edit
    )
    page = WikiPage(
        **data.model_dump(),
        author_id=current_user.id,
    )
    db.add(page)
    await db.flush()
    await db.refresh(page)

    # Auto-create version 1
    version = WikiPageVersion(
        page_id=page.id,
        content=page.content or "",
        version_number=1,
        edited_by=current_user.id,
        edit_summary="初始版本",
    )
    db.add(version)
    await db.flush()

    return _page_response(page)


@router.get("/pages/{page_id}", response_model=WikiPageResponse)
async def get_page(
    page_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(WikiPage).where(WikiPage.id == page_id))
    page = result.scalar_one_or_none()
    if not page:
        raise HTTPException(status_code=404, detail="Wiki页面不存在")
    pid = await _page_project_id(db, page_id)
    await ensure_project_permission(
        db, current_user, pid, PermissionResource.projects, PermissionAction.view
    )
    return _page_response(page)


@router.put("/pages/{page_id}", response_model=WikiPageResponse)
async def update_page(
    page_id: uuid.UUID,
    data: WikiPageUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(WikiPage).where(WikiPage.id == page_id))
    page = result.scalar_one_or_none()
    if not page:
        raise HTTPException(status_code=404, detail="Wiki页面不存在")
    pid = await _page_project_id(db, page_id)
    await ensure_project_permission(
        db, current_user, pid, PermissionResource.projects, PermissionAction.edit
    )

    edit_summary = data.edit_summary
    update_data = data.model_dump(exclude_unset=True, exclude={"edit_summary"})

    content_changed = "content" in update_data and update_data["content"] != page.content

    for field, value in update_data.items():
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

        version = WikiPageVersion(
            page_id=page.id,
            content=page.content or "",
            version_number=next_version,
            edited_by=current_user.id,
            edit_summary=edit_summary,
        )
        db.add(version)
        await db.flush()

    await db.refresh(page)
    return _page_response(page)


@router.delete("/pages/{page_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_page(
    page_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(WikiPage).where(WikiPage.id == page_id))
    page = result.scalar_one_or_none()
    if not page:
        raise HTTPException(status_code=404, detail="Wiki页面不存在")
    pid = await _page_project_id(db, page_id)
    await ensure_project_permission(
        db, current_user, pid, PermissionResource.projects, PermissionAction.delete
    )

    page.is_archived = True
    await db.flush()


# ===========================================================================
# Versions
# ===========================================================================

@router.get(
    "/pages/{page_id}/versions", response_model=list[WikiPageVersionResponse]
)
async def list_page_versions(
    page_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pid = await _page_project_id(db, page_id)
    await ensure_project_permission(
        db, current_user, pid, PermissionResource.projects, PermissionAction.view
    )
    result = await db.execute(
        select(WikiPageVersion)
        .where(WikiPageVersion.page_id == page_id)
        .order_by(WikiPageVersion.version_number.desc())
    )
    return [_version_response(v) for v in result.scalars().all()]


@router.get(
    "/pages/{page_id}/versions/{version_id}",
    response_model=WikiPageVersionResponse,
)
async def get_page_version(
    page_id: uuid.UUID,
    version_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pid = await _page_project_id(db, page_id)
    await ensure_project_permission(
        db, current_user, pid, PermissionResource.projects, PermissionAction.view
    )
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


# ===========================================================================
# Comments
# ===========================================================================

@router.get(
    "/pages/{page_id}/comments", response_model=list[WikiCommentResponse]
)
async def list_comments(
    page_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pid = await _page_project_id(db, page_id)
    await ensure_project_permission(
        db, current_user, pid, PermissionResource.projects, PermissionAction.view
    )
    result = await db.execute(
        select(WikiComment)
        .where(WikiComment.page_id == page_id)
        .order_by(WikiComment.created_at)
    )
    return [_comment_response(c) for c in result.scalars().all()]


@router.post(
    "/pages/{page_id}/comments",
    response_model=WikiCommentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_comment(
    page_id: uuid.UUID,
    data: WikiCommentCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pid = await _page_project_id(db, page_id)
    await ensure_project_permission(
        db, current_user, pid, PermissionResource.projects, PermissionAction.view
    )
    # Verify page exists
    page_result = await db.execute(select(WikiPage).where(WikiPage.id == page_id))
    if not page_result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Wiki页面不存在")

    comment = WikiComment(
        page_id=page_id,
        author_id=current_user.id,
        **data.model_dump(),
    )
    db.add(comment)
    await db.flush()
    await db.refresh(comment)
    return _comment_response(comment)


@router.delete("/comments/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_comment(
    comment_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(WikiComment).where(WikiComment.id == comment_id)
    )
    comment = result.scalar_one_or_none()
    if not comment:
        raise HTTPException(status_code=404, detail="评论不存在")
    pid = await _page_project_id(db, comment.page_id)
    await ensure_project_permission(
        db, current_user, pid, PermissionResource.projects, PermissionAction.view
    )
    if comment.author_id != current_user.id:
        raise HTTPException(status_code=403, detail="只能删除自己的评论")

    await db.delete(comment)
    await db.flush()


# ===========================================================================
# Search
# ===========================================================================

@router.get("/search", response_model=list[WikiSearchResult])
async def search_pages(
    q: str = Query(..., min_length=1),
    project_id: uuid.UUID = Query(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.view
    )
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
