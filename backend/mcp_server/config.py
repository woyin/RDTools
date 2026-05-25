from functools import lru_cache
from typing import Any, ClassVar

from pydantic import BaseModel
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource

from app.core.config import get_settings


class MCPAuthConfig(BaseModel):
    require_auth: bool = True
    allow_api_key: bool = True
    allow_jwt: bool = True


class MCPConfig(BaseModel):
    enabled: bool = True
    host: str = "0.0.0.0"
    port: int = 8081
    auth: MCPAuthConfig = MCPAuthConfig()


class _YamlMcpSource(PydanticBaseSettingsSource):
    """Custom settings source that provides MCP config from YAML."""

    def get_field_value(
        self, field: Any, field_name: str
    ) -> tuple[Any, str, bool]:
        if field_name == "mcp":
            return self._yaml_mcp, field_name, True
        return None, field_name, False

    def __call__(self) -> dict[str, Any]:
        return {"mcp": self._yaml_mcp}

    _yaml_mcp: dict[str, Any]

    def __init__(self, settings_cls: type[BaseSettings], yaml_mcp: dict[str, Any]):
        super().__init__(settings_cls)
        self._yaml_mcp = yaml_mcp


class MCPSettings(BaseSettings):
    model_config = {
        "env_prefix": "RDTOOLS_MCP__",
        "env_nested_delimiter": "__",
    }

    mcp: MCPConfig = MCPConfig()

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        yaml_mcp = getattr(cls, "_yaml_mcp_data", {})
        return (
            init_settings,
            env_settings,
            _YamlMcpSource(settings_cls, yaml_mcp),
            dotenv_settings,
            file_secret_settings,
        )


@lru_cache
def get_mcp_settings() -> MCPSettings:
    base = get_settings()
    yaml_mcp = getattr(base, "_extra", {}).get("mcp", {})
    # Pass yaml data via class variable so the custom source can access it.
    MCPSettings._yaml_mcp_data = yaml_mcp  # type: ignore[attr-defined]
    return MCPSettings()
