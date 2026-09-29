"""Search Pydantic schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.work_items.schemas import WorkItemResponse


class SearchRequest(BaseModel):
    q: str
    entity_types: list[str] | None = None  # work_item, requirement, wiki_page, issue, comment
    project_id: uuid.UUID | None = None
    limit: int = 50
    offset: int = 0
    search_type: str = "keyword"  # keyword, semantic, hybrid


class SearchResultItem(BaseModel):
    entity_type: str
    entity_id: uuid.UUID
    title: str
    source_version: str | None = None
    snippet: str | None = None
    project_id: uuid.UUID | None = None
    status: str | None = None
    updated_at: datetime | None = None
    score: float = 0.0


class SearchResponse(BaseModel):
    query: str
    total: int
    results: list[SearchResultItem]
    # JR-A03: which ranking actually ran — keyword | hybrid.
    retrieval_mode: str = "keyword"


class RqlSearchRequest(BaseModel):
    """JR-U05: RQL 查询请求。"""

    rql: str
    page: int = 1
    page_size: int = 25


class RqlSearchResponse(BaseModel):
    """JR-U05: RQL 查询结果（条目结构与工作事项列表一致）。"""

    rql: str
    total: int
    page: int
    page_size: int
    items: list[WorkItemResponse] = []
