"""Tests for core pagination utilities."""

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.pagination import (
    PaginationMeta,
    PaginationParams,
    build_pagination_meta,
    get_pagination_params,
)


class TestPaginationParams:
    def test_defaults(self):
        params = PaginationParams()
        assert params.page == 1
        assert params.page_size == 50
        assert params.offset == 0
        assert params.limit == 50

    def test_offset_calculation(self):
        params = PaginationParams(page=3, page_size=20)
        assert params.offset == 40

    def test_rejects_page_below_one(self):
        with pytest.raises(ValidationError):
            PaginationParams(page=0)

    def test_rejects_page_size_below_one(self):
        with pytest.raises(ValidationError):
            PaginationParams(page_size=0)

    def test_rejects_page_size_above_max(self):
        with pytest.raises(ValidationError):
            PaginationParams(page_size=201)

    def test_rejects_invalid_sort_order(self):
        with pytest.raises(ValidationError):
            PaginationParams(sort_order="sideways")


class TestBuildPaginationMeta:
    def test_single_page(self):
        meta = build_pagination_meta(PaginationParams(page=1, page_size=10), total_items=5)
        assert meta.total_pages == 1
        assert meta.has_next is False
        assert meta.has_prev is False
        assert meta.next_page is None
        assert meta.prev_page is None

    def test_exact_multiple(self):
        meta = build_pagination_meta(PaginationParams(page=1, page_size=10), total_items=10)
        assert meta.total_pages == 1
        assert meta.has_next is False

    def test_multi_page(self):
        meta = build_pagination_meta(PaginationParams(page=1, page_size=10), total_items=25)
        assert meta.total_pages == 3
        assert meta.has_next is True
        assert meta.has_prev is False
        assert meta.next_page == 2
        assert meta.prev_page is None

    def test_middle_page(self):
        meta = build_pagination_meta(PaginationParams(page=2, page_size=10), total_items=25)
        assert meta.has_next is True
        assert meta.has_prev is True
        assert meta.next_page == 3
        assert meta.prev_page == 1

    def test_last_page(self):
        meta = build_pagination_meta(PaginationParams(page=3, page_size=10), total_items=25)
        assert meta.has_next is False
        assert meta.has_prev is True
        assert meta.next_page is None
        assert meta.prev_page == 2

    def test_zero_items(self):
        meta = build_pagination_meta(PaginationParams(page=1, page_size=10), total_items=0)
        assert meta.total_pages == 1
        assert meta.total_items == 0
        assert meta.has_next is False

    def test_type_safety(self):
        meta = build_pagination_meta(PaginationParams(), total_items=5)
        assert isinstance(meta, PaginationMeta)


@pytest.fixture
def pagination_app():
    """A tiny FastAPI app that exposes get_pagination_params as a dependency."""
    test_app = FastAPI()

    @test_app.get("/items")
    async def list_items(
        params: PaginationParams = Depends(get_pagination_params),
    ):
        return {
            "page": params.page,
            "page_size": params.page_size,
            "offset": params.offset,
            "sort_by": params.sort_by,
            "sort_order": params.sort_order,
        }

    return test_app


class TestGetPaginationParams:
    def test_returns_params(self, pagination_app):
        client = TestClient(pagination_app)
        res = client.get("/items", params={
            "page": 2, "page_size": 25, "sort_by": "title", "sort_order": "asc",
        })
        assert res.status_code == 200
        body = res.json()
        assert body["page"] == 2
        assert body["page_size"] == 25
        assert body["offset"] == 25
        assert body["sort_by"] == "title"
        assert body["sort_order"] == "asc"

    def test_defaults(self, pagination_app):
        client = TestClient(pagination_app)
        res = client.get("/items")
        assert res.status_code == 200
        body = res.json()
        assert body["page"] == 1
        assert body["page_size"] == 50
        assert body["offset"] == 0
        assert body["sort_by"] is None
        assert body["sort_order"] == "desc"

    def test_invalid_sort_order_rejected(self, pagination_app):
        client = TestClient(pagination_app)
        res = client.get("/items", params={"sort_order": "sideways"})
        assert res.status_code == 422
