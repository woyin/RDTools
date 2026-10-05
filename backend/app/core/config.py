"""Configuration module for RDTools backend."""

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, model_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    YamlConfigSettingsSource,
)

from app.core.model_env import require_single_model, resolve_model_env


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
    allow_registration: bool = True


class DatabaseConfig(BaseModel):
    url: str = "sqlite+aiosqlite:///./rdtools.db"
    echo: bool = False
    pool_size: int = 10
    max_overflow: int = 20
    pool_pre_ping: bool = True
    pool_recycle: int = 3600


class OpenAIProviderConfig(BaseModel):
    api_base: str = ""
    api_key: str = ""
    model: str = ""


class GoogleProviderConfig(BaseModel):
    api_key: str = ""
    model: str = ""


class AnthropicProviderConfig(BaseModel):
    api_key: str = ""
    api_base: str = ""
    model: str = ""


class LocalProviderConfig(BaseModel):
    api_base: str = "http://localhost:11434/v1"
    api_key: str = ""
    model: str = ""


class AIProvidersConfig(BaseModel):
    openai: OpenAIProviderConfig = OpenAIProviderConfig()
    google: GoogleProviderConfig = GoogleProviderConfig()
    anthropic: AnthropicProviderConfig = AnthropicProviderConfig()
    local: LocalProviderConfig = LocalProviderConfig()


class EventsConfig(BaseModel):
    """R19: optional Redis pubsub for cross-process run-event hints.

    Empty URL = notification channel disabled; consumers poll the durable
    run_events table. Redis never holds the only copy of an event.
    """

    redis_url: str = ""


class EmailConfig(BaseModel):
    """JR-U09: SMTP delivery for notification emails via a durable outbox.

    Empty smtp_host = email disabled; notifications keep working in-app only
    and the admin status reports 邮件未配置. Credentials arrive through
    RDTOOLS_EMAIL__SMTP_USERNAME / RDTOOLS_EMAIL__SMTP_PASSWORD environment
    variables and are never echoed back by any endpoint.
    """

    smtp_host: str = ""
    smtp_port: int = 587
    smtp_tls: bool = True
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    app_base_url: str = "http://localhost:5173"


class ExecutionConfig(BaseModel):
    """Durable execution workers and independently pausable consumers."""

    job_dispatch: bool = False
    worker_inline: bool = False
    webhook_processing_enabled: bool = True


class EmbeddingConfig(BaseModel):
    """Semantic embedding configuration (JR-A03).

    Empty ``model`` means embeddings are disabled: no embedding network
    request is ever made and retrieval falls back to keyword ranking. A
    configured-but-failing model trips a circuit breaker for
    ``circuit_breaker_minutes`` during which no upstream requests are sent.
    """

    enabled: bool = True
    model: str = ""
    circuit_breaker_minutes: int = 10


class AIConfig(BaseModel):
    default_provider: str = "openai"
    providers: AIProvidersConfig = AIProvidersConfig()
    embedding: EmbeddingConfig = EmbeddingConfig()
    # TEST-ONLY (O01): answer AI calls with fixed responses for browser E2E.
    # Must never be enabled outside an isolated test stack; the production
    # safety validator rejects it.
    stub_responses: bool = False
    requirement_generation_v2: bool = True
    requirement_repair_enabled: bool = True
    # R4-G01: AI draft endpoints (report drafts) must fail within a bounded
    # window instead of hanging on a slow upstream provider.
    draft_timeout_seconds: int = 60
    # JR-AI08: report drafts run as background worker jobs. This is the total
    # wall-clock budget for one task — data assembly, every model call and
    # every retry included. A task that exceeds it fails with an explicit
    # error instead of lingering (or being killed by a reverse proxy).
    report_draft_task_timeout_seconds: int = 180


class ACPAgentConfig(BaseModel):
    """One reachable coding agent reachable via the Agent Client Protocol."""
    name: str = "claude-code"
    transport: str = "stdio"  # "stdio" | "sse"
    # stdio transport: command + args to launch the agent process.
    command: str = "claude"
    args: list[str] = []
    env: dict[str, str] = {}
    # sse transport: base URL of an already-running agent server.
    url: str = ""
    # Cap hint (tokens) forwarded to the agent; 0 = let agent decide.
    max_tokens: int = 0
    enabled: bool = False
    # Additional host environment variable names explicitly permitted in trusted local execution.
    allowed_env_keys: list[str] = []


class ContainerIsolationConfig(BaseModel):
    """Container resource quotas, network egress limits and lifecycle constraints (R23)."""
    image: str = "rdtools-coding-sandbox:0.1.0"
    proxy_image: str = "rdtools-model-proxy:0.1.0"
    cpu_limit: float = 2.0
    memory_limit: str = "4g"
    pids_limit: int = 200
    network_mode: Literal["none", "restricted", "bridge"] = "none"
    allowed_egress_hosts: list[str] = [
        "api.anthropic.com", "api.openai.com", "gateway.example.invalid",
    ]
    egress_network: str = "rdtools-sandbox-egress"
    credential_ttl_seconds: int = 1800


class CodeAgentConfig(BaseModel):
    """Configuration for invoking external coding agents (ACP)."""
    enabled: bool = False
    executor_mode: Literal["trusted_local", "container"] = "trusted_local"
    # Where cloned repositories / working copies live on the server.
    workspace_root: str = "./code_agent_workspaces"
    # Hard ceiling for a single coding-agent run (seconds).
    default_timeout_seconds: int = 1800
    # Named agents available for invocation.
    agents: dict[str, ACPAgentConfig] = {
        "claude-code": ACPAgentConfig()
    }
    default_agent: str = "claude-code"
    container: ContainerIsolationConfig = ContainerIsolationConfig()

    # ADR-0002 TTL sweeper: how long to keep a run's workspace on disk.
    # approval_window: time to keep a run awaiting approval (so the user
    #   can still approve and resume with the same workspace).
    # terminal_observation_window: time to keep a workspace after the run
    #   reaches a terminal state (completed/failed/cancelled/rejected).
    approval_window_hours: int = 24
    terminal_observation_window_hours: int = 1


class DeliveryConfig(BaseModel):
    """Persistent storage for immutable delivery evidence."""

    artifact_storage_root: str = "./uploads/delivery_artifacts"


class FeaturesConfig(BaseModel):
    """JR-B01: optional module switches behind the focused default navigation.

    Every flag defaults to False (hidden): the default UI shows only the core
    modules (项目、事项、迭代、报表、版本/发布、测试用例/执行、Wiki、审批与
    AI 草稿、通知、设置). Administrators re-enable a module with the
    RDTOOLS_FEATURES__<NAME> environment variable; hidden module routes stay
    mounted so no backend module code is removed.
    """

    insights: bool = False
    repos: bool = False
    traceability: bool = False
    gantt: bool = False
    lean_kanban: bool = False
    ai_agent: bool = False
    ai_sdlc: bool = False
    five_whys: bool = False
    value_map: bool = False
    pm_assessment: bool = False
    processes: bool = False
    defect_analysis: bool = False
    custom_dashboard: bool = False
    metrics: bool = False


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
    environment: str = "development"
    name: str = "RDTools"
    version: str = "0.1.0"
    debug: bool = True
    secret_key: str = "change-this-to-a-secure-random-string"
    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:5173"]
    rate_limiting_enabled: bool = True
    # Background execution currently runs in the web process (in-process
    # event mode), so exactly one worker may serve the application.
    web_concurrency: int = 1

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"


CONFIG_PATH = Path(__file__).parent.parent.parent / "config.yaml"

# Production safety rules: (predicate, violation message). The predicate
# returns True when the configuration is ACCEPTABLE.
_PROD_SAFETY_CHECKS: tuple[tuple[Any, str], ...] = (
    (lambda s: not s.app.debug, "app.debug must be false"),
    (
        lambda s: s.app.secret_key != "change-this-to-a-secure-random-string"
        and len(s.app.secret_key) >= 32,
        "app.secret_key must be changed and contain at least 32 characters",
    ),
    (
        lambda s: s.auth.jwt_secret != "change-this-to-a-secure-jwt-secret"
        and len(s.auth.jwt_secret) >= 32,
        "auth.jwt_secret must be changed and contain at least 32 characters",
    ),
    (lambda s: not s.database.url.startswith("sqlite"), "database.url must use PostgreSQL"),
    (lambda s: not s.ai.stub_responses, "ai.stub_responses is test-only and must be disabled"),
    (
        lambda s: not s.code_agent.enabled or s.code_agent.executor_mode == "container",
        "code_agent.executor_mode must be container when coding agents are enabled",
    ),
    (
        lambda s: not s.code_agent.enabled
        or s.code_agent.container.network_mode == "restricted",
        "code_agent.container.network_mode must be restricted when coding agents are enabled",
    ),
    (
        lambda s: s._restricted_agent_model_is_configured(),
        "coding agents require a configured allowlisted HTTPS OpenAI-compatible provider",
    ),
    (lambda s: not s.auth.allow_registration, "auth.allow_registration must be false"),
    (
        lambda s: bool(s.app.cors_origins)
        and all(origin != "*" and "localhost" not in origin for origin in s.app.cors_origins),
        "app.cors_origins must contain explicit production origins",
    ),
)


class ModelEnvSettingsSource(PydanticBaseSettingsSource):
    """Model settings from backend/.env and repo root .env (JR-A01).

    Resolution (process env > backend/.env > repo root .env; native
    names > CPA aliases) lives in app.core.model_env. Precedence vs the
    other sources comes from source order: explicit process-env
    variables already won inside the resolution, and this source sits
    below ``env_settings`` and above the YAML file so Compose behavior
    (which passes CPA_*/RDTOOLS_* through the process env) is unchanged.
    """

    def get_field_value(self, field: Any, field_name: str) -> tuple[Any, str, bool]:
        return None, field_name, False

    def __call__(self) -> dict[str, Any]:
        resolved = resolve_model_env()
        if resolved["model"]:
            require_single_model(resolved["model"])
        openai: dict[str, str] = {
            key: resolved[key]
            for key in ("api_base", "api_key", "model")
            if resolved[key]
        }
        if not openai:
            return {}
        return {"ai": {"providers": {"openai": openai}}}


class Settings(BaseSettings):
    app: AppConfig = AppConfig()
    database: DatabaseConfig = DatabaseConfig()
    auth: AuthConfig = AuthConfig()
    ai: AIConfig = AIConfig()
    events: EventsConfig = EventsConfig()
    email: EmailConfig = EmailConfig()
    execution: ExecutionConfig = ExecutionConfig()
    code_agent: CodeAgentConfig = CodeAgentConfig()
    delivery: DeliveryConfig = DeliveryConfig()
    observability: ObservabilityConfig = ObservabilityConfig()
    features: FeaturesConfig = FeaturesConfig()

    model_config = {
        "env_prefix": "RDTOOLS_",
        "env_nested_delimiter": "__",
        "extra": "allow",
        "yaml_file": CONFIG_PATH,
        "yaml_file_encoding": "utf-8",
    }

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (
            init_settings,
            env_settings,
            ModelEnvSettingsSource(settings_cls),
            dotenv_settings,
            YamlConfigSettingsSource(settings_cls),
            file_secret_settings,
        )

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._extra = {
            k: v for k, v in kwargs.items() if k not in type(self).model_fields
        }

    @model_validator(mode="before")
    @classmethod
    def _mirror_web_concurrency_env(cls, data: Any) -> Any:
        """Expose the conventional WEB_CONCURRENCY variable to the app config.

        The entrypoint and Compose files speak WEB_CONCURRENCY; mirroring it
        here lets the single-worker rule fail fast wherever Settings is built.
        Explicit ``app.web_concurrency`` (or RDTOOLS_APP__WEB_CONCURRENCY)
        still wins over the environment variable.
        """
        if not isinstance(data, dict):
            return data
        env_value = os.environ.get("WEB_CONCURRENCY")
        if env_value is None:
            return data
        app_config = data.get("app")
        if isinstance(app_config, dict):
            app_config.setdefault("web_concurrency", env_value)
        elif app_config is None:
            data["app"] = {"web_concurrency": env_value}
        return data

    @model_validator(mode="after")
    def validate_single_web_worker(self) -> "Settings":
        if self.app.web_concurrency != 1:
            raise ValueError(
                f"app.web_concurrency must be 1, got {self.app.web_concurrency}: "
                "background execution currently runs inside the web process, and "
                "multiple workers cannot share in-process timers or resume tasks "
                "interrupted by a process exit. Set WEB_CONCURRENCY=1; dedicated "
                "worker support is tracked separately."
            )
        return self

    def _restricted_agent_model_is_configured(self) -> bool:
        if not self.code_agent.enabled:
            return True
        provider = self.ai.providers.openai
        if not provider.api_key or not provider.model:
            return False
        from app.code_agent.model_proxy import validate_upstream_base_url

        try:
            validate_upstream_base_url(
                provider.api_base,
                set(self.code_agent.container.allowed_egress_hosts),
            )
        except ValueError:
            return False
        return True

    @model_validator(mode="after")
    def validate_production_safety(self) -> "Settings":
        if not self.app.is_production:
            return self
        errors = [message for check, message in _PROD_SAFETY_CHECKS if not check(self)]
        if errors:
            raise ValueError("Unsafe production configuration: " + "; ".join(errors))
        return self

    @classmethod
    def from_yaml(cls) -> "Settings":
        return cls()


@lru_cache
def get_settings() -> Settings:
    return Settings.from_yaml()
