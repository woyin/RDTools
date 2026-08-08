"""Tests for the AI prompt loader."""

import pytest

from app.ai.prompt_loader import PromptManager, _PLACEHOLDER_RE


@pytest.fixture
def manager():
    return PromptManager()


class TestPromptLoader:
    def test_loads_real_prompts_yaml(self, manager):
        domains = manager.list_domains()
        assert "requirement" in domains
        assert "nl_query" in domains

    def test_get_returns_formatted_template(self, manager):
        result = manager.get("requirement", "clarify", text="我的需求")
        assert "我的需求" in result
        assert "{text}" not in result

    def test_get_formats_multiple_placeholders(self, manager):
        result = manager.get("requirement", "split", requirement_type="business", text="t")
        assert "business" in result
        assert "t" in result

    def test_get_or_none_returns_template(self, manager):
        template = manager.get_or_none("requirement", "clarify")
        assert template is not None
        assert "{text}" in template

    def test_get_or_none_missing_domain(self, manager):
        assert manager.get_or_none("nonexistent", "x") is None

    def test_get_or_none_missing_prompt(self, manager):
        assert manager.get_or_none("requirement", "nonexistent_prompt") is None

    def test_list_prompts(self, manager):
        prompts = manager.list_prompts("requirement")
        assert "clarify" in prompts
        assert "split" in prompts

    def test_list_prompts_unknown_domain(self, manager):
        assert manager.list_prompts("unknown") == []

    def test_placeholder_regex_matches_identifiers(self):
        assert _PLACEHOLDER_RE.findall("a {text} b {analysis_types}") == ["text", "analysis_types"]

    def test_missing_argument_raises(self, manager):
        # get() with a placeholder not supplied raises KeyError inside the sub.
        with pytest.raises(Exception):
            manager.get("requirement", "clarify")
