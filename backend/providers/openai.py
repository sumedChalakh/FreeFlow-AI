"""OpenAI provider adapter for FreeFlow AI.

Inherits from OpenAICompatibleAdapter to provide chat completions and model
discovery targeting the official OpenAI API (https://api.openai.com/v1).
"""

from typing import Any

import httpx
from pydantic import SecretStr

from .auth import BearerTokenAuth, MissingAuth, ProviderAuth
from .base import ModelCapability, ProviderContext, ProviderModel
from .openai_compatible import OpenAICompatibleAdapter

_KNOWN_OPENAI_CAPABILITIES: dict[str, dict[str, Any]] = {
    "gpt-4o": {
        "context_window": 128000,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": True,
    },
    "gpt-4o-mini": {
        "context_window": 128000,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": True,
    },
    "gpt-4-turbo": {
        "context_window": 128000,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": True,
    },
    "gpt-4": {
        "context_window": 8192,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": False,
    },
    "gpt-3.5-turbo": {
        "context_window": 16385,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": False,
    },
    "o1": {
        "context_window": 200000,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": True,
    },
    "o1-mini": {
        "context_window": 128000,
        "supports_streaming": True,
        "supports_tools": False,
        "supports_vision": False,
    },
    "o3-mini": {
        "context_window": 200000,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": False,
    },
}


_NON_CHAT_PREFIXES: tuple[str, ...] = (
    "text-embedding",
    "whisper",
    "tts",
    "dall-e",
    "babbage",
    "davinci",
    "text-moderation",
    "moderation",
    "canary",
)


class OpenAIAdapter(OpenAICompatibleAdapter):
    """Adapter for official OpenAI inference endpoints."""

    def __init__(
        self,
        api_key: str | SecretStr | None = None,
        default_base_url: str = "https://api.openai.com/v1",
        default_auth: ProviderAuth | None = None,
        organization: str | None = None,
        project: str | None = None,
        http_client: httpx.AsyncClient | None = None,
        owns_http_client: bool = False,
    ) -> None:
        if default_auth is None:
            if api_key is not None:
                token = api_key if isinstance(api_key, SecretStr) else SecretStr(api_key)
                default_auth = BearerTokenAuth(token=token)
            else:
                default_auth = MissingAuth(
                    provider_id="openai",
                    message="OpenAI API key not configured",
                )

        extra_headers: dict[str, str] = {}
        if organization:
            extra_headers["OpenAI-Organization"] = organization
        if project:
            extra_headers["OpenAI-Project"] = project

        super().__init__(
            adapter_id="openai",
            default_base_url=default_base_url,
            default_auth=default_auth,
            extra_headers=extra_headers,
            http_client=http_client,
            owns_http_client=owns_http_client,
        )

    def _detect_model_capabilities(
        self, model_id: str, raw_item: dict[str, Any]
    ) -> ModelCapability:
        norm_id = model_id.lower()
        for prefix, caps in _KNOWN_OPENAI_CAPABILITIES.items():
            if norm_id == prefix or norm_id.startswith(f"{prefix}-"):
                return ModelCapability(
                    supports_streaming=caps.get("supports_streaming", True),
                    supports_tools=caps.get("supports_tools", False),
                    supports_vision=caps.get("supports_vision", False),
                    context_window=caps.get("context_window"),
                )

        # Fallback to general base class heuristic without fabricating unknown values
        return super()._detect_model_capabilities(model_id, raw_item)

    def _is_chat_model(self, model_id: str, raw_item: dict[str, Any]) -> bool:
        """Filter out embeddings, audio, image generation, and moderation models."""
        norm_id = model_id.lower()
        return not any(norm_id.startswith(prefix) for prefix in _NON_CHAT_PREFIXES)

    def _get_curated_models(self, context: ProviderContext) -> list[ProviderModel]:
        """Curated list of standard OpenAI models used when live discovery is unavailable."""
        models: list[ProviderModel] = []
        for model_id, caps in _KNOWN_OPENAI_CAPABILITIES.items():
            models.append(
                ProviderModel(
                    id=model_id,
                    provider_id=self.adapter_id,
                    display_name=f"OpenAI {model_id.upper()}",
                    capabilities=ModelCapability(
                        supports_streaming=caps.get("supports_streaming", True),
                        supports_tools=caps.get("supports_tools", False),
                        supports_vision=caps.get("supports_vision", False),
                        context_window=caps.get("context_window"),
                    ),
                    is_curated=True,
                )
            )
        return models
