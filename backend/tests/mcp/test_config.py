import pytest
from app.core.config import get_settings
from mcp_server.config import MCPConfig, get_mcp_settings


def test_mcp_config_defaults():
    config = MCPConfig()
    assert config.enabled is True
    assert config.host == "0.0.0.0"
    assert config.port == 8081
    assert config.auth.require_auth is True
    assert config.auth.allow_api_key is True
    assert config.auth.allow_jwt is True


def test_mcp_config_from_yaml():
    settings = get_mcp_settings()
    assert settings.mcp.enabled is True
    assert settings.mcp.port == 8081


def test_mcp_config_env_override(monkeypatch):
    monkeypatch.setenv("RDTOOLS_MCP__MCP__PORT", "9999")
    get_mcp_settings.cache_clear()
    settings = get_mcp_settings()
    assert settings.mcp.port == 9999
    get_mcp_settings.cache_clear()
    get_settings.cache_clear()
