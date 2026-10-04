"""Tests for the production-safety settings validator."""

import pytest

from app.core.config import Settings


def _prod_settings() -> Settings:
    s = Settings()
    s.app.environment = "production"
    s.app.debug = False
    s.app.secret_key = "x" * 40
    s.auth.jwt_secret = "y" * 40
    s.database.url = "postgresql+asyncpg://user:pw@db/prod"
    s.auth.allow_registration = False
    s.app.cors_origins = ["https://app.example.com"]
    return s


def test_production_validator_accepts_safe_config():
    assert _prod_settings().validate_production_safety() is not None


def test_production_code_agent_requires_explicit_container_execution():
    s = _prod_settings()
    s.code_agent.enabled = True
    s.code_agent.executor_mode = "container"
    s.code_agent.container.network_mode = "restricted"
    s.ai.providers.openai.api_key = "test-model-key"
    s.ai.providers.openai.model = "test-model"
    s.ai.providers.openai.api_base = "https://api.openai.com/v1"
    assert s.validate_production_safety() is s


def test_dev_config_skips_validation():
    s = Settings()
    s.app.environment = "development"
    assert s.validate_production_safety() is s


@pytest.mark.parametrize(
    "mutate, expected",
    [
        (lambda s: setattr(s.app, "debug", True), "app.debug"),
        (lambda s: setattr(s.app, "secret_key", "short"), "app.secret_key"),
        (lambda s: setattr(s.auth, "jwt_secret", "short"), "auth.jwt_secret"),
        (lambda s: setattr(s.database, "url", "sqlite+aiosqlite:///./prod.db"), "database.url"),
        (lambda s: setattr(s.code_agent, "enabled", True), "code_agent.executor_mode"),
        (lambda s: setattr(s.auth, "allow_registration", True), "allow_registration"),
        (lambda s: setattr(s.app, "cors_origins", ["*"]), "cors_origins"),
        (lambda s: setattr(s.app, "cors_origins", []), "cors_origins"),
    ],
)
def test_production_validator_rejects_unsafe(mutate, expected):
    s = _prod_settings()
    mutate(s)
    with pytest.raises(ValueError, match=expected):
        s.validate_production_safety()


def test_production_code_agent_rejects_unrestricted_container_network():
    s = _prod_settings()
    s.code_agent.enabled = True
    s.code_agent.executor_mode = "container"
    s.code_agent.container.network_mode = "bridge"
    with pytest.raises(ValueError, match="network_mode must be restricted"):
        s.validate_production_safety()


def test_production_code_agent_requires_allowlisted_model_credentials():
    s = _prod_settings()
    s.code_agent.enabled = True
    s.code_agent.executor_mode = "container"
    s.code_agent.container.network_mode = "restricted"
    with pytest.raises(ValueError, match="configured allowlisted HTTPS"):
        s.validate_production_safety()


def test_default_web_concurrency_is_one():
    assert Settings().app.web_concurrency == 1


def test_multi_worker_config_rejected_in_any_environment(monkeypatch):
    monkeypatch.setenv("WEB_CONCURRENCY", "4")
    with pytest.raises(ValueError, match="web_concurrency must be 1"):
        Settings()


def test_explicit_nested_env_rejected_too(monkeypatch):
    monkeypatch.setenv("RDTOOLS_APP__WEB_CONCURRENCY", "2")
    with pytest.raises(ValueError, match="resume tasks"):
        Settings()


def test_web_concurrency_one_env_accepted(monkeypatch):
    monkeypatch.setenv("WEB_CONCURRENCY", "1")
    assert Settings().app.web_concurrency == 1


def test_explicit_app_setting_wins_over_web_concurrency_env(monkeypatch):
    monkeypatch.setenv("WEB_CONCURRENCY", "3")
    s = Settings(app={"web_concurrency": 1})
    assert s.app.web_concurrency == 1
