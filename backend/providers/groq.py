"""Groq provider adapter for FreeFlow AI.

Inherits from OpenAICompatibleAdapter to provide fast LPU inference targeting
the Groq Cloud API (https://api.groq.com/openai/v1).
"""

import contextlib
from typing import Any

import httpx
from pydantic import SecretStr

from .auth import BearerTokenAuth, MissingAuth, ProviderAuth
from .base import ModelCapability, ProviderContext, ProviderModel
from .openai_compatible import OpenAICompatibleAdapter

_KNOWN_GROQ_CAPABILITIES: dict[str, dict[str, Any]] = {
    "llama-3.3-70b-versatile": {
        "context_window": 128000,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": False,
    },
    "llama-3.1-70b-versatile": {
        "context_window": 128000,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": False,
    },
    "llama-3.1-8b-instant": {
        "context_window": 128000,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": False,
    },
    "llama-3.2-11b-vision-preview": {
        "context_window": 128000,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": True,
    },
    "llama-3.2-90b-vision-preview": {
        "context_window": 128000,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": True,
    },
    "mixtral-8x7b-32768": {
        "context_window": 32768,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": False,
    },
    "gemma2-9b-it": {
        "context_window": 8192,
        "supports_streaming": True,
        "supports_tools": False,
        "supports_vision": False,
    },
    "deepseek-r1-distill-llama-70b": {
        "context_window": 128000,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": False,
    },
}


class GroqAdapter(OpenAICompatibleAdapter):
    """Adapter for Groq LPU inference endpoints."""

    def __init__(
        self,
        api_key: str | SecretStr | None = None,
        default_base_url: str = "https://api.groq.com/openai/v1",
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
                    provider_id="groq",
                    message="Groq API key not configured",
                )

        super().__init__(
            adapter_id="groq",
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

        # Check raw_item for context_window if provided by Groq API
        context_window = raw_item.get("context_window")

        for prefix, caps in _KNOWN_GROQ_CAPABILITIES.items():
            if norm_id == prefix or norm_id.startswith(f"{prefix}-"):
                return ModelCapability(
                    supports_streaming=caps.get("supports_streaming", True),
                    supports_tools=caps.get("supports_tools", False),
                    supports_vision=caps.get("supports_vision", False),
                    context_window=context_window or caps.get("context_window"),
                )

        supports_vision = "vision" in norm_id
        supports_tools = any(kw in norm_id for kw in ("versatile", "instant", "llama-3", "mixtral"))

        return ModelCapability(
            supports_streaming=True,
            supports_tools=supports_tools,
            supports_vision=supports_vision,
            context_window=context_window,
        )

    def _handle_error_response(self, response: httpx.Response) -> None:
        """Extend standard error handling to parse Groq-specific rate limit headers."""
        if response.status_code == 429 and "Retry-After" not in response.headers:
            raw_reset = response.headers.get("x-ratelimit-reset-requests")
            if raw_reset:
                try:
                    retry_after = float(raw_reset.rstrip("s"))
                    details: dict[str, Any] = {}
                    with contextlib.suppress(Exception):
                        details = response.json()
                    msg = "Groq rate limit reached"
                    if isinstance(details.get("error"), dict):
                        msg = details["error"].get("message") or msg
                    from .errors import RateLimitError

                    raise RateLimitError(
                        msg,
                        provider_id=self.adapter_id,
                        status_code=429,
                        retry_after=retry_after,
                        details=details,
                    )
                except ValueError:
                    pass

        super()._handle_error_response(response)

    def _is_chat_model(self, model_id: str, raw_item: dict[str, Any]) -> bool:
        """Filter out audio transcription models like whisper."""
        return "whisper" not in model_id.lower()

    def _get_curated_models(self, context: ProviderContext) -> list[ProviderModel]:
        """Curated list of standard Groq models used when live discovery is unavailable."""
        models: list[ProviderModel] = []
        for model_id, caps in _KNOWN_GROQ_CAPABILITIES.items():
            models.append(
                ProviderModel(
                    id=model_id,
                    provider_id=self.adapter_id,
                    display_name=f"Groq {model_id}",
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
