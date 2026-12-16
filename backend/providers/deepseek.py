"""DeepSeek provider adapter for FreeFlow AI.

Inherits from OpenAICompatibleAdapter to provide chat completions and model
discovery targeting the official DeepSeek API (https://api.deepseek.com).
"""

from collections.abc import AsyncIterator
from typing import Any

import httpx
from pydantic import SecretStr

from .auth import BearerTokenAuth, MissingAuth, ProviderAuth
from .base import (
    ChatCompletionRequest,
    ChatCompletionResponse,
    ChatStreamChunk,
    ModelCapability,
    ProviderContext,
    ProviderModel,
)
from .errors import ContextLengthError, InvalidRequestError
from .openai_compatible import OpenAICompatibleAdapter

_CURATED_DEEPSEEK_MODELS: dict[str, dict[str, Any]] = {
    "deepseek-flash": {
        "display_name": "DeepSeek Flash",
        "context_window": 1048576,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": True,
    },
    "deepseek-v4-pro": {
        "display_name": "DeepSeek V4 Pro",
        "context_window": 1048576,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": False,
    },
}

_KNOWN_DEEPSEEK_MODELS: dict[str, dict[str, Any]] = {
    **_CURATED_DEEPSEEK_MODELS,
    "deepseek-chat": {
        "display_name": "DeepSeek Chat",
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": False,
    },
    "deepseek-reasoner": {
        "display_name": "DeepSeek Reasoner",
        "supports_streaming": True,
        "supports_tools": False,
        "supports_vision": False,
    },
}


class DeepSeekAdapter(OpenAICompatibleAdapter):
    """Adapter for DeepSeek API endpoints."""

    default_base_url: str = "https://api.deepseek.com"
    chat_path: str = "/chat/completions"
    models_path: str | None = "/models"

    def __init__(
        self,
        api_key: str | SecretStr | None = None,
        default_base_url: str = "https://api.deepseek.com",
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
                    provider_id="deepseek",
                    message="DeepSeek API key not configured",
                )

        super().__init__(
            adapter_id="deepseek",
            default_base_url=default_base_url,
            default_auth=default_auth,
            extra_headers=extra_headers,
            http_client=http_client,
            owns_http_client=owns_http_client,
        )

    def _is_thinking_request(self, request: ChatCompletionRequest) -> bool:
        """Detect whether the completion request invokes DeepSeek thinking mode."""
        norm_model = request.model.lower()
        if "reasoner" in norm_model or "r1" in norm_model:
            return True
        if getattr(request, "thinking", None):
            return True
        extra = getattr(request, "extra_body", None)
        return bool(isinstance(extra, dict) and extra.get("thinking"))

    def _has_tools(self, request: ChatCompletionRequest) -> bool:
        """Detect whether the completion request includes tool calling structures."""
        if getattr(request, "tools", None):
            return True
        if getattr(request, "tool_choice", None):
            return True
        if getattr(request, "functions", None):
            return True
        extra = getattr(request, "extra_body", None)
        return bool(
            isinstance(extra, dict)
            and (extra.get("tools") or extra.get("tool_choice") or extra.get("functions"))
        )

    async def complete_chat(
        self,
        context: ProviderContext,
        request: ChatCompletionRequest,
    ) -> ChatCompletionResponse:
        """Execute chat completion with DeepSeek thinking mode guardrails.

        Rejects thinking mode requests with tools because FreeFlow AI's public
        ChatMessage model does not preserve reasoning_content across multi-turn
        tool loops, which DeepSeek strictly requires.
        """
        if self._is_thinking_request(request) and self._has_tools(request):
            raise InvalidRequestError(
                "Thinking mode with tools is unsupported because FreeFlow AI does not "
                "preserve reasoning_content across multi-turn tool turns",
                provider_id=self.adapter_id,
            )
        return await super().complete_chat(context, request)

    async def stream_chat(
        self,
        context: ProviderContext,
        request: ChatCompletionRequest,
    ) -> AsyncIterator[ChatStreamChunk]:
        """Execute streaming chat completion with DeepSeek thinking mode guardrails."""
        if self._is_thinking_request(request) and self._has_tools(request):
            raise InvalidRequestError(
                "Thinking mode with tools is unsupported because FreeFlow AI does not "
                "preserve reasoning_content across multi-turn tool turns",
                provider_id=self.adapter_id,
            )
        async for chunk in super().stream_chat(context, request):
            yield chunk

    def _build_chat_payload(self, request: ChatCompletionRequest) -> dict[str, Any]:
        """Build chat completion payload, forwarding tools and options when present."""
        payload = super()._build_chat_payload(request)
        tools = getattr(request, "tools", None)
        if tools is not None:
            payload["tools"] = tools
        tool_choice = getattr(request, "tool_choice", None)
        if tool_choice is not None:
            payload["tool_choice"] = tool_choice
        return payload

    def _parse_chat_response(self, data: dict[str, Any]) -> ChatCompletionResponse:
        """Parse chat completion response.

        Never adds reasoning_content to ChatMessage or ChatCompletionResponse,
        and never merges reasoning_content into assistant content. Ensures content
        is a valid string even if DeepSeek returns content: null with reasoning_content.
        """
        raw_choices = data.get("choices")
        if isinstance(raw_choices, list):
            for choice_data in raw_choices:
                if isinstance(choice_data, dict):
                    msg_data = choice_data.get("message")
                    if isinstance(msg_data, dict) and msg_data.get("content") is None:
                        msg_data["content"] = ""

        return super()._parse_chat_response(data)

    def _detect_model_capabilities(
        self, model_id: str, raw_item: dict[str, Any]
    ) -> ModelCapability:
        """Detect capabilities for DeepSeek models."""
        norm_id = model_id.lower()
        context_window = raw_item.get("context_window")

        input_modalities = raw_item.get("input_modalities")
        has_image_input = False
        if isinstance(input_modalities, list):
            has_image_input = any(
                mod in ("image", "vision") for mod in input_modalities if isinstance(mod, str)
            )

        for prefix, caps in _KNOWN_DEEPSEEK_MODELS.items():
            if norm_id == prefix or norm_id.startswith(f"{prefix}-"):
                vision = has_image_input or caps.get("supports_vision", False)
                return ModelCapability(
                    supports_streaming=caps.get("supports_streaming", True),
                    supports_tools=caps.get("supports_tools", True),
                    supports_vision=vision,
                    context_window=context_window,
                )

        supports_vision = (
            has_image_input
            or "flash" in norm_id
            or "vision" in norm_id
            or bool(raw_item.get("supports_vision"))
        )
        supports_tools = "reasoner" not in norm_id and "r1" not in norm_id

        return ModelCapability(
            supports_streaming=True,
            supports_tools=supports_tools,
            supports_vision=supports_vision,
            context_window=context_window,
        )

    def _parse_models_response(self, data: dict[str, Any]) -> list[ProviderModel]:
        """Parse DeepSeek /models response into ProviderModel list."""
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

    def _is_chat_model(self, model_id: str, raw_item: dict[str, Any]) -> bool:
        """Filter out non-chat models."""
        norm_id = model_id.lower()
        return "embed" not in norm_id and "moderation" not in norm_id

    def _get_curated_models(self, context: ProviderContext) -> list[ProviderModel]:
        """Curated list of standard DeepSeek models used when live discovery is unavailable."""
        models: list[ProviderModel] = []
        for model_id, info in _CURATED_DEEPSEEK_MODELS.items():
            models.append(
                ProviderModel(
                    id=model_id,
                    provider_id=self.adapter_id,
                    display_name=info.get("display_name", f"DeepSeek {model_id}"),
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
        """Map DeepSeek errors to the ProviderError taxonomy."""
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
