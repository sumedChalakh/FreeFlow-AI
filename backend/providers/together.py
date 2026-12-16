"""Together AI provider adapter for FreeFlow AI.

Inherits from OpenAICompatibleAdapter to provide inference and discovery targeting
the Together AI REST API (https://api.together.ai/v1).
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

_CURATED_TOGETHER_MODELS: dict[str, dict[str, Any]] = {
    "meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo": {
        "display_name": "Meta Llama 3.1 8B Instruct Turbo",
        "context_window": 131072,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": False,
    },
}


class TogetherAdapter(OpenAICompatibleAdapter):
    """Adapter for Together AI inference and discovery API."""

    default_base_url: str = "https://api.together.ai/v1"
    chat_path: str = "/chat/completions"
    models_path: str | None = "/models"

    def __init__(
        self,
        api_key: str | SecretStr | None = None,
        default_base_url: str = "https://api.together.ai/v1",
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
                    provider_id="together",
                    message="Together AI API key not configured",
                )

        super().__init__(
            adapter_id="together",
            default_base_url=default_base_url,
            default_auth=default_auth,
            extra_headers=extra_headers,
            http_client=http_client,
            owns_http_client=owns_http_client,
        )

    def _resolve_base_url(self, context: ProviderContext) -> str:
        """Resolve base URL ensuring no duplicate /v1 segments."""
        raw = (context.base_url or self._default_base_url).rstrip("/")
        # If caller supplied bare domain (e.g. https://api.together.ai), append /v1 cleanly
        if raw in (
            "https://api.together.ai",
            "http://api.together.ai",
            "https://api.together.xyz",
            "http://api.together.xyz",
        ):
            return f"{raw}/v1"
        return raw

    def _build_headers(self, context: ProviderContext) -> dict[str, str]:
        """Build request headers ensuring Authorization cannot be spoofed via extra_headers."""
        headers: dict[str, str] = {"Content-Type": "application/json"}

        # Include adapter-level extra headers
        for k, v in self._extra_headers.items():
            if k.lower() != "authorization":
                headers[k] = v

        # Include context-level extra headers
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

        # 2. Vision capability: only when reliable metadata establishes it
        supports_vision = False
        arch = raw_item.get("architecture")
        if isinstance(arch, dict):
            input_mods = arch.get("input_modalities")
            if isinstance(input_mods, list):
                supports_vision = any(
                    isinstance(mod, str) and mod.lower() in ("image", "vision")
                    for mod in input_mods
                )
        caps = raw_item.get("capabilities")
        if not supports_vision and isinstance(caps, dict):
            if caps.get("vision") is True or caps.get("image_in") is True:
                supports_vision = True
        elif (
            not supports_vision
            and isinstance(caps, list)
            and any(isinstance(c, str) and c.lower() in ("vision", "image") for c in caps)
        ):
            supports_vision = True
        if not supports_vision and (
            raw_item.get("multimodal") is True or raw_item.get("is_multimodal") is True
        ):
            supports_vision = True

        # 3. Tool capability: only when reliable metadata establishes it
        supports_tools = False
        if isinstance(caps, dict):
            if caps.get("tools") is True or caps.get("function_calling") is True:
                supports_tools = True
        elif isinstance(caps, list) and any(
            isinstance(c, str) and c.lower() in ("tools", "function_calling") for c in caps
        ):
            supports_tools = True
        params = raw_item.get("supported_parameters")
        if (
            not supports_tools
            and isinstance(params, list)
            and any(isinstance(p, str) and p.lower() in ("tools", "functions") for p in params)
        ):
            supports_tools = True
        if not supports_tools and (
            raw_item.get("supports_tools") is True
            or raw_item.get("supports_function_calling") is True
        ):
            supports_tools = True

        return ModelCapability(
            supports_streaming=True,
            supports_tools=supports_tools,
            supports_vision=supports_vision,
            context_window=context_window,
        )

    def _is_chat_model(self, model_id: str, raw_item: dict[str, Any]) -> bool:
        """Filter models for /chat/completions using Together's type == 'chat' primary filter.

        Excludes 'language', 'embedding', 'image', 'code', and other non-chat models.
        """
        model_type = raw_item.get("type")
        if isinstance(model_type, str):
            return model_type.lower() == "chat"
        return False

    def _parse_models_response(self, data: Any) -> list[ProviderModel]:
        """Parse Together AI /models response into ProviderModel list."""
        raw_models: Any
        if isinstance(data, list):
            raw_models = data
        elif isinstance(data, dict):
            raw_models = data.get("data")
            if raw_models is None:
                raw_models = data.get("models")
        else:
            raw_models = None

        if not isinstance(raw_models, list):
            from .errors import MalformedResponseError

            raise MalformedResponseError(
                f"Provider {self.adapter_id!r} model discovery response missing model list",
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

            display_name = item.get("display_name") or item.get("name") or model_id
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
        for model_id, info in _CURATED_TOGETHER_MODELS.items():
            models.append(
                ProviderModel(
                    id=model_id,
                    provider_id=self.adapter_id,
                    display_name=info.get("display_name", f"Together AI {model_id}"),
                    capabilities=ModelCapability(
                        supports_streaming=info.get("supports_streaming", True),
                        supports_tools=info.get("supports_tools", True),
                        supports_vision=info.get("supports_vision", False),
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
        """Map Together AI errors to the ProviderError taxonomy."""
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
