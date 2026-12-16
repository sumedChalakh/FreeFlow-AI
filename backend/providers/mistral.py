"""Mistral AI provider adapter for FreeFlow AI.

Inherits from OpenAICompatibleAdapter to provide inference targeting the
official Mistral API (https://api.mistral.ai/v1).
"""

from typing import Any

import httpx
from pydantic import SecretStr

from .auth import BearerTokenAuth, MissingAuth, ProviderAuth
from .base import ModelCapability, ProviderContext, ProviderModel
from .openai_compatible import OpenAICompatibleAdapter

_KNOWN_MISTRAL_CAPABILITIES: dict[str, dict[str, Any]] = {
    "mistral-large-latest": {
        "context_window": 128000,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": False,
    },
    "mistral-medium-latest": {
        "context_window": 32768,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": False,
    },
    "mistral-small-latest": {
        "context_window": 32768,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": False,
    },
    "codestral-latest": {
        "context_window": 32768,
        "supports_streaming": True,
        "supports_tools": False,
        "supports_vision": False,
    },
    "pixtral-12b-2409": {
        "context_window": 128000,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": True,
    },
    "pixtral-large-latest": {
        "context_window": 128000,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": True,
    },
    "ministral-8b-latest": {
        "context_window": 128000,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": False,
    },
    "open-mistral-7b": {
        "context_window": 32768,
        "supports_streaming": True,
        "supports_tools": False,
        "supports_vision": False,
    },
}


class MistralAdapter(OpenAICompatibleAdapter):
    """Adapter for Mistral AI inference endpoints."""

    def __init__(
        self,
        api_key: str | SecretStr | None = None,
        default_base_url: str = "https://api.mistral.ai/v1",
        default_auth: ProviderAuth | None = None,
        extra_headers: dict[str, str] | None = None,
        http_client: httpx.AsyncClient | None = None,
        owns_http_client: bool = False,
    ) -> None:
        if default_auth is None:
            if api_key is not None:
                token = api_key if isinstance(api_key, SecretStr) else SecretStr(api_key)
                default_auth = BearerTokenAuth(token=token)
            else:
                default_auth = MissingAuth(
                    provider_id="mistral",
                    message="Mistral API key not configured",
                )

        super().__init__(
            adapter_id="mistral",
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

        # Mistral /models returns max_context_length
        context_window = raw_item.get("max_context_length") or raw_item.get("context_window")

        raw_caps = raw_item.get("capabilities")
        if isinstance(raw_caps, dict):
            supports_vision = bool(raw_caps.get("vision", False))
            supports_tools = bool(raw_caps.get("function_calling", False))
        else:
            supports_vision = "pixtral" in norm_id
            supports_tools = any(kw in norm_id for kw in ("large", "small", "pixtral", "ministral"))

        for prefix, caps in _KNOWN_MISTRAL_CAPABILITIES.items():
            if norm_id == prefix or norm_id.startswith(f"{prefix}-"):
                return ModelCapability(
                    supports_streaming=caps.get("supports_streaming", True),
                    supports_tools=supports_tools or caps.get("supports_tools", False),
                    supports_vision=supports_vision or caps.get("supports_vision", False),
                    context_window=context_window or caps.get("context_window"),
                )

        return ModelCapability(
            supports_streaming=True,
            supports_tools=supports_tools,
            supports_vision=supports_vision,
            context_window=context_window,
        )

    def _is_chat_model(self, model_id: str, raw_item: dict[str, Any]) -> bool:
        """Filter out embedding models and models without chat capability."""
        norm_id = model_id.lower()
        if "embed" in norm_id:
            return False
        raw_caps = raw_item.get("capabilities")
        return not (isinstance(raw_caps, dict) and raw_caps.get("completion_chat") is False)

    def _get_curated_models(self, context: ProviderContext) -> list[ProviderModel]:
        """Curated list of standard Mistral models used when live discovery is unavailable."""
        models: list[ProviderModel] = []
        for model_id, caps in _KNOWN_MISTRAL_CAPABILITIES.items():
            models.append(
                ProviderModel(
                    id=model_id,
                    provider_id=self.adapter_id,
                    display_name=f"Mistral {model_id}",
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
