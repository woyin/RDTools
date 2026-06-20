"""Configuration module for RDTools backend."""

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel
from pydantic_settings import BaseSettings


class MicrosoftAuthConfig(BaseModel):
    client_id: str = "your-microsoft-client-id"
    client_secret: str = "your-microsoft-client-secret"
    tenant_id: str = "your-microsoft-tenant-id"
    redirect_uri: str = "http://localhost:8000/api/v1/auth/microsoft/callback"


class GitHubAuthConfig(BaseModel):
    client_id: str = ""
    client_secret: str = ""


class OIDCAuthConfig(BaseModel):
    issuer: str = ""
    client_id: str = ""
    client_secret: str = ""
    token_url: str = ""
    profile_url: str = ""


class AuthConfig(BaseModel):
    provider: str = "microsoft"
    microsoft: MicrosoftAuthConfig = MicrosoftAuthConfig()
    github_client_id: str = ""
    github_client_secret: str = ""
    oidc_issuer: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    oidc_token_url: str = ""
    oidc_profile_url: str = ""
    jwt_secret: str = "change-this-to-a-secure-jwt-secret"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 1440


class DatabaseConfig(BaseModel):
    url: str = "sqlite+aiosqlite:///./rdtools.db"
    echo: bool = False
    pool_size: int = 10
    max_overflow: int = 20


class OpenAIProviderConfig(BaseModel):
    api_base: str = "https://gateway.example.invalid/v1"
    api_key: str = ""
    model: str = "gpt-5.4"


class GoogleProviderConfig(BaseModel):
    api_key: str = ""
    model: str = "gemini-2.5-pro"


class AnthropicProviderConfig(BaseModel):
    api_key: str = ""
    api_base: str = ""
    model: str = "claude-sonnet-4-20250514"


class LocalProviderConfig(BaseModel):
    api_base: str = "http://localhost:11434/v1"
    api_key: str = ""
    model: str = "llama3"


class AIProvidersConfig(BaseModel):
    openai: OpenAIProviderConfig = OpenAIProviderConfig()
    google: GoogleProviderConfig = GoogleProviderConfig()
    anthropic: AnthropicProviderConfig = AnthropicProviderConfig()
    local: LocalProviderConfig = LocalProviderConfig()


class AIConfig(BaseModel):
    default_provider: str = "openai"
    providers: AIProvidersConfig = AIProvidersConfig()



class ObservabilityConfig(BaseModel):
    """Configuration for observability features."""
    # Logging
    log_level: str = "INFO"
    json_logs: bool = True

    # Slow query detection
    slow_query_threshold_seconds: float = 1.0
    log_all_queries: bool = False

    # Metrics endpoint
    metrics_enabled: bool = True

    # Health check
    health_check_db: bool = True


class AppConfig(BaseModel):
    name: str = "RDTools"
    version: str = "0.1.0"
    debug: bool = True
    secret_key: str = "change-this-to-a-secure-random-string"
    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:5173"]
    rate_limiting_enabled: bool = True


def _load_yaml_config() -> dict[str, Any]:
    config_path = Path(__file__).parent.parent.parent / "config.yaml"
    if config_path.exists():
        with open(config_path, encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    return {}


class Settings(BaseSettings):
    app: AppConfig = AppConfig()
    database: DatabaseConfig = DatabaseConfig()
    auth: AuthConfig = AuthConfig()
    ai: AIConfig = AIConfig()
    observability: ObservabilityConfig = ObservabilityConfig()

    model_config = {
        "env_prefix": "RDTOOLS_",
        "env_nested_delimiter": "__",
        "extra": "allow",
    }

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._extra = {
            k: v for k, v in kwargs.items() if k not in type(self).model_fields
        }

    @classmethod
    def from_yaml(cls) -> "Settings":
        yaml_data = _load_yaml_config()
        return cls(**yaml_data)


@lru_cache
def get_settings() -> Settings:
    return Settings.from_yaml()
