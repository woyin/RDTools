"""Unit tests for wiki use-case helpers.

Covers pure page-tree assembly (``build_page_tree``) and the 404 branches of
page/comment loading that integration tests don't exercise directly.
"""

import uuid
from datetime import datetime

import pytest
from fastapi import HTTPException

from app.models.user import User
from app.models.wiki import WikiPage
from app.wiki.service import _get_page, build_page_tree, create_comment


def _page(title: str, *, parent_id: uuid.UUID | None = None, sort_order: int = 0, author: User | None = None) -> WikiPage:
    page = WikiPage(
        id=uuid.uuid4(),
        space_id=uuid.uuid4(),
        parent_id=parent_id,
        title=title,
        content="",
        author_id=uuid.uuid4(),
        sort_order=sort_order,
        is_archived=False,
        created_at=datetime(2026, 1, 1),
        updated_at=datetime(2026, 1, 1),
    )
    # Transient objects don't have a loaded relationship; the tree builder
    # only reads `author` and assigns `children` on the response nodes.
    if author is not None:
        page.author = author
    return page


class TestBuildPageTree:
    def test_nests_children_sorted_by_sort_order(self):
        root = _page("Root", sort_order=1)
        child_b = _page("Child B", parent_id=root.id, sort_order=2)
        child_a = _page("Child A", parent_id=root.id, sort_order=1)
        tree = build_page_tree([child_b, child_a, root])

        assert len(tree) == 1
        assert tree[0].title == "Root"
        assert [c.title for c in tree[0].children] == ["Child A", "Child B"]

    def test_grandchild_nesting(self):
        root = _page("Root")
        child = _page("Child", parent_id=root.id)
        grandchild = _page("Grandchild", parent_id=child.id)
        tree = build_page_tree([grandchild, child, root])

        assert tree[0].children[0].children[0].title == "Grandchild"

    def test_unknown_parent_is_treated_as_root(self):
        orphan = _page("Orphan", parent_id=uuid.uuid4())
        tree = build_page_tree([orphan])

        assert len(tree) == 1
        assert tree[0].title == "Orphan"
        assert tree[0].children == []

    def test_roots_sorted_by_sort_order(self):
        b = _page("B", sort_order=2)
        a = _page("A", sort_order=1)
        tree = build_page_tree([b, a])

        assert [p.title for p in tree] == ["A", "B"]

    def test_author_name_is_populated(self):
        author = User(full_name="Alice", username="alice")
        tree = build_page_tree([_page("P", author=author)])

        assert tree[0].author_name == "Alice"


class TestLoadErrors:
    @pytest.mark.asyncio
    async def test_get_page_404(self, db_session):
        with pytest.raises(HTTPException) as exc_info:
            await _get_page(db_session, uuid.uuid4())
        assert exc_info.value.status_code == 404
        assert exc_info.value.detail == "Wiki页面不存在"

    @pytest.mark.asyncio
    async def test_create_comment_404_when_page_missing(self, db_session, seed_user):
        with pytest.raises(HTTPException) as exc_info:
            await create_comment(db_session, seed_user, uuid.uuid4(), {"content": "hi"})
        assert exc_info.value.status_code == 404
        assert exc_info.value.detail == "Wiki页面不存在"
