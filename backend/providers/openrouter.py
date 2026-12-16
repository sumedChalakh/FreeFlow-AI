"""OpenRouter provider adapter for FreeFlow AI.

Inherits from OpenAICompatibleAdapter to provide multi-model aggregation targeting
the OpenRouter API (https://openrouter.ai/api/v1).
"""

from typing import Any

import httpx
from pydantic import SecretStr

from .auth import BearerTokenAuth, MissingAuth, ProviderAuth
from .base import (
    ModelCapability,
    ProviderContext,
    ProviderModel,
)
from .errors import ContextLengthError
from .openai_compatible import OpenAICompatibleAdapter

_CURATED_OPENROUTER_MODELS: dict[str, dict[str, Any]] = {
    "openrouter/auto": {
        "display_name": "OpenRouter Auto (Best for Prompt)",
        "context_window": 128000,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": True,
    },
}


class OpenRouterAdapter(OpenAICompatibleAdapter):
    """Adapter for OpenRouter aggregated inference API."""

    default_base_url: str = "https://openrouter.ai/api/v1"
    chat_path: str = "/chat/completions"
    models_path: str | None = "/models"

    def __init__(
        self,
        api_key: str | SecretStr | None = None,
        default_base_url: str = "https://openrouter.ai/api/v1",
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
                    provider_id="openrouter",
                    message="OpenRouter API key not configured",
                )

        super().__init__(
            adapter_id="openrouter",
            default_base_url=default_base_url,
            default_auth=default_auth,
            extra_headers=extra_headers,
            http_client=http_client,
            owns_http_client=owns_http_client,
        )

    def _resolve_base_url(self, context: ProviderContext) -> str:
        """Resolve base URL ensuring no duplicate /api/v1 or /v1 segments."""
        raw = (context.base_url or self._default_base_url).rstrip("/")
        # If caller supplied bare domain (e.g. https://openrouter.ai), append /api/v1 cleanly
        if raw == "https://openrouter.ai" or raw == "http://openrouter.ai":
            return f"{raw}/api/v1"
        return raw

    def _build_headers(self, context: ProviderContext) -> dict[str, str]:
        """Build request headers supporting attribution while protecting Authorization."""
        headers: dict[str, str] = {"Content-Type": "application/json"}

        # Include adapter-level extra headers
        for k, v in self._extra_headers.items():
            if k.lower() != "authorization":
                headers[k] = v

        # Include context-level extra headers (e.g. HTTP-Referer, X-Title)
        for k, v in context.extra_headers.items():
            if k.lower() != "authorization":
                headers[k] = v

        return headers

    def _detect_model_capabilities(
        self, model_id: str, raw_item: dict[str, Any]
    ) -> ModelCapability:
        """Detect capabilities strictly from upstream metadata rather than model name heuristics."""
        # 1. Context window from context_length
        raw_context = raw_item.get("context_length")
        context_window: int | None = None
        if raw_context is not None:
            try:
                context_window = int(raw_context)
            except (ValueError, TypeError):
                context_window = None

        # 2. Vision capability from architecture.input_modalities containing 'image'
        supports_vision = False
        arch = raw_item.get("architecture")
        if isinstance(arch, dict):
            input_mods = arch.get("input_modalities")
            if isinstance(input_mods, list):
                supports_vision = any(
                    isinstance(mod, str) and mod.lower() in ("image", "vision")
                    for mod in input_mods
                )

        # 3. Tool capability from supported_parameters containing 'tools'
        supports_tools = False
        params = raw_item.get("supported_parameters")
        if isinstance(params, list):
            supports_tools = any(
                isinstance(param, str) and param.lower() == "tools" for param in params
            )

        return ModelCapability(
            supports_streaming=True,
            supports_tools=supports_tools,
            supports_vision=supports_vision,
            context_window=context_window,
        )

    def _is_chat_model(self, model_id: str, raw_item: dict[str, Any]) -> bool:
        """Filter out non-chat models using evidence-based metadata checks."""
        norm_id = model_id.lower()
        if "embedding" in norm_id or "embed" in norm_id:
            return False

        # If architecture explicitly provides output modalities, verify text output is supported
        arch = raw_item.get("architecture")
        if isinstance(arch, dict):
            output_mods = arch.get("output_modalities")
            if isinstance(output_mods, list) and output_mods:
                has_text = any(
                    isinstance(mod, str) and mod.lower() == "text" for mod in output_mods
                )
                if not has_text:
                    return False

        return True

    def _parse_models_response(self, data: dict[str, Any]) -> list[ProviderModel]:
        """Parse OpenRouter /models response into ProviderModel list."""
        raw_models = data.get("data")
        if raw_models is None:
            raw_models = data.get("models")

        if not isinstance(raw_models, list):
            from .errors import MalformedResponseError

            raise MalformedResponseError(
                f"Provider {self.adapter_id!r} model discovery response missing 'data' list",
                provider_id=self.adapter_id,
            )

        models: list[ProviderModel] = []
        for item in raw_models:
            if not isinstance(item, dict):
                continue
            model_id = item.get("id") or item.get("name")
            if not model_id or not isinstance(model_id, str):
                continue
            if not self._is_chat_model(model_id, item):
                continue

            display_name = item.get("name") or item.get("display_name") or model_id
            caps = self._detect_model_capabilities(model_id, item)
            models.append(
                ProviderModel(
                    id=model_id,
                    provider_id=self.adapter_id,
                    display_name=display_name,
                    capabilities=caps,
                    is_local=self.is_local,
                    is_curated=False,
                )
            )
        return models

    def _get_curated_models(self, context: ProviderContext) -> list[ProviderModel]:
        """Minimal curated models used only when live discovery is unavailable."""
        models: list[ProviderModel] = []
        for model_id, info in _CURATED_OPENROUTER_MODELS.items():
            models.append(
                ProviderModel(
                    id=model_id,
                    provider_id=self.adapter_id,
                    display_name=info.get("display_name", f"OpenRouter {model_id}"),
                    capabilities=ModelCapability(
                        supports_streaming=info.get("supports_streaming", True),
                        supports_tools=info.get("supports_tools", True),
                        supports_vision=info.get("supports_vision", True),
                        context_window=info.get("context_window"),
                    ),
                    is_curated=True,
                )
            )
        return models

    def _normalize_error(
        self,
        *,
        status_code: int,
        message: str,
        err_type: str | None,
        err_code: str | None,
        retry_after: float | None,
        details: dict[str, Any],
    ) -> None:
        """Map OpenRouter errors to the ProviderError taxonomy."""
        lowered = message.lower()
        lowered_code = (err_code or "").lower()
        if status_code == 400 and (
            "context" in lowered_code
            or "context length" in lowered
            or "context window" in lowered
            or "maximum context" in lowered
        ):
            raise ContextLengthError(
                message,
                provider_id=self.adapter_id,
                status_code=400,
                details=details,
            )
        super()._normalize_error(
            status_code=status_code,
            message=message,
            err_type=err_type,
            err_code=err_code,
            retry_after=retry_after,
            details=details,
        )
