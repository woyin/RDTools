"""Tests for mcp_server.tools._helpers module."""

import json
import uuid

import pytest

from mcp_server.tools._helpers import (
    format_confirmation,
    format_error,
    format_item,
    format_list,
    get_entity_or_error,
    parse_filters,
)


def test_format_list():
    items = [{"key": "RD-1", "title": "Test"}]
    result = format_list(items, page=1, total=1)
    parsed = json.loads(result)
    assert parsed["items"] == items
    assert parsed["page"] == 1
    assert parsed["total"] == 1


def test_format_item():
    item = {"key": "RD-1", "title": "Test"}
    result = format_item("WorkItem", item)
    parsed = json.loads(result)
    assert parsed["key"] == "RD-1"


def test_format_confirmation():
    result = format_confirmation("WorkItem", "RD-42", "created")
    assert "WorkItem" in result
    assert "RD-42" in result
    assert "created" in result


def test_format_error():
    result = format_error("项目不存在", "project_id", "invalid-uuid")
    assert "项目不存在" in result
    assert "project_id" in result


def test_format_error_without_field():
    result = format_error("未知错误")
    assert "未知错误" in result
    assert "字段" not in result


def test_parse_filters():
    filters = {"project_id": "abc", "status": None, "priority": "high"}
    result = parse_filters(filters)
    assert result == {"project_id": "abc", "priority": "high"}


@pytest.mark.asyncio
async def test_get_entity_or_error_not_found(db_session):
    from app.models.project import Project

    item, error = await get_entity_or_error(db_session, Project, uuid.uuid4())
    assert item is None
    assert error is not None
    assert "未找到" in error
