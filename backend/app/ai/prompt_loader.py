"""Load AI prompts from YAML with caching and formatting."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import yaml

_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


class PromptManager:
    """Loads and formats AI prompts from prompts.yaml."""

    def __init__(self, yaml_path: str | Path | None = None) -> None:
        self._path = Path(yaml_path) if yaml_path else Path(__file__).parent / "prompts.yaml"

    @staticmethod
    @lru_cache(maxsize=1)
    def _load_yaml(path: str | Path) -> dict:
        with open(path, encoding="utf-8") as f:
            return yaml.safe_load(f)

    @property
    def _data(self) -> dict:
        return self._load_yaml(self._path)

    def get(self, domain: str, name: str, **kwargs: str | int | float) -> str:
        """Load and format a prompt template with the given kwargs."""
        template: str = self._data[domain][name]
        return _PLACEHOLDER_RE.sub(lambda m: str(kwargs[m.group(1)]), template)

    def get_or_none(self, domain: str, name: str) -> str | None:
        """Return the raw template or None if missing."""
        try:
            return self._data[domain][name]
        except KeyError:
            return None

    def list_domains(self) -> list[str]:
        """Return all domain names."""
        return list(self._data.keys())

    def list_prompts(self, domain: str) -> list[str]:
        """Return all prompt names for a domain."""
        return list(self._data.get(domain, {}).keys())


prompts = PromptManager()
