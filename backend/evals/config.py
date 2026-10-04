"""Read live evaluation provider configuration from runtime Settings."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from app.core.config import Settings


class EvalConfigError(ValueError):
    """An actionable, credential-free configuration error."""


@dataclass(frozen=True)
class ModelConfig:
    api_base: str
    model: str
    api_key: str = field(repr=False)

    @property
    def endpoint_host(self) -> str:
        return urlsplit(self.api_base).hostname or ""


def load_model_config() -> ModelConfig:
    """Read the authoritative runtime provider configuration via Settings."""
    try:
        settings = Settings()
    except ValueError as exc:
        raise EvalConfigError("运行时模型配置无效；请检查 .env 中的单一模型与 URL 配置") from exc
    provider = settings.ai.providers.openai
    base, key, selected = provider.api_base, provider.api_key, provider.model
    if not base or not key or not selected:
        raise EvalConfigError("需要在 .env 中配置 CPA_BASE_URL、CPA_API_KEY、CPA_MODELS，或对应 RDTOOLS 配置")
    if re.search(r"[\s,;\[\]\"']", selected):
        raise EvalConfigError("模型必须为单个标识；CPA_MODELS 必须指定单一模型")
    url = urlsplit(base)
    if (url.scheme not in {"http", "https"} or not url.hostname or url.username
            or url.password or url.query or url.fragment):
        raise EvalConfigError("BASE URL 必须为无凭据、查询参数或 fragment 的 HTTP(S) 地址")
    if url.scheme == "http" and url.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise EvalConfigError("远程模型端点必须使用 HTTPS")
    return ModelConfig(api_base=base.rstrip("/"), api_key=key, model=selected)
