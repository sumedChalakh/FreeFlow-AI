"""Perplexity provider adapter for FreeFlow AI.

Inherits from OpenAICompatibleAdapter to provide search-augmented inference
targeting the Perplexity Agent API (https://api.perplexity.ai/v1/agent).
Uses a provider-specific wire-format translation layer for request and response
normalization, and a curated catalog because Perplexity does not provide
a public dynamic /models endpoint.
"""

import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
from pydantic import SecretStr

from .auth import BearerTokenAuth, MissingAuth, ProviderAuth
from .base import (
    ChatChoice,
    ChatCompletionRequest,
    ChatCompletionResponse,
    ChatMessage,
    ChatStreamChunk,
    ModelCapability,
    ProviderContext,
    ProviderModel,
    UsageInfo,
)
from .errors import (
    ContextLengthError,
    InvalidRequestError,
    MalformedResponseError,
    ModelNotFoundError,
    ProviderUnavailableError,
    UnsupportedCapabilityError,
)
from .openai_compatible import OpenAICompatibleAdapter

_CURATED_PERPLEXITY_MODELS: dict[str, dict[str, Any]] = {
    "sonar": {
        "display_name": "Perplexity Sonar",
        "context_window": 128000,
        "supports_streaming": False,
        "supports_tools": False,
        "supports_vision": False,
    },
    "sonar-pro": {
        "display_name": "Perplexity Sonar Pro",
        "context_window": 200000,
        "supports_streaming": False,
        "supports_tools": False,
        "supports_vision": False,
    },
    "sonar-reasoning-pro": {
        "display_name": "Perplexity Sonar Reasoning Pro",
        "context_window": 128000,
        "supports_streaming": False,
        "supports_tools": False,
        "supports_vision": False,
    },
}

_MODEL_EFFORT_MAP: dict[str, str] = {
    "sonar": "fast",
    "sonar-pro": "fast",
    "sonar-reasoning-pro": "low",
}


class PerplexityAdapter(OpenAICompatibleAdapter):
    """Adapter for Perplexity search-augmented inference via the Agent API."""

    default_base_url: str = "https://api.perplexity.ai"
    chat_path: str = "/v1/agent"
    models_path: str | None = None
    health_probe_path: str | None = None
    supports_streaming: bool = False

    def stream_chat(
        self,
        context: ProviderContext,
        request: ChatCompletionRequest,
    ) -> AsyncIterator[ChatStreamChunk]:
        """Perplexity adapter does not support streaming."""
        raise UnsupportedCapabilityError(
            "Streaming is not supported by Perplexity adapter",
            provider_id=self.adapter_id,
        )

    def __init__(
        self,
        api_key: str | SecretStr | None = None,
        default_base_url: str = "https://api.perplexity.ai",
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
                    provider_id="perplexity",
                    message="Perplexity API key not configured",
                )

        super().__init__(
            adapter_id="perplexity",
            default_base_url=default_base_url,
            default_auth=default_auth,
            extra_headers=extra_headers,
            http_client=http_client,
            owns_http_client=owns_http_client,
        )

    def _resolve_base_url(self, context: ProviderContext) -> str:
        """Resolve base URL ensuring no duplicate path segments."""
        return (context.base_url or self._default_base_url).rstrip("/")

    def _build_headers(self, context: ProviderContext) -> dict[str, str]:
        """Build request headers ensuring Authorization cannot be overridden via extra_headers."""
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

    def _get_curated_models(self, context: ProviderContext) -> list[ProviderModel]:
        """Curated model catalog for Perplexity.

        Perplexity does not document a public dynamic /models endpoint,
        so discovery is curated-only and all models are marked is_curated=True.
        """
        models: list[ProviderModel] = []
        for model_id, info in _CURATED_PERPLEXITY_MODELS.items():
            models.append(
                ProviderModel(
                    id=model_id,
                    provider_id=self.adapter_id,
                    display_name=info.get("display_name", f"Perplexity {model_id}"),
                    capabilities=ModelCapability(
                        supports_streaming=info.get("supports_streaming", False),
                        supports_tools=info.get("supports_tools", False),
                        supports_vision=info.get("supports_vision", False),
                        context_window=info.get("context_window"),
                    ),
                    is_curated=True,
                )
            )
        return models

    def _build_chat_payload(self, request: ChatCompletionRequest) -> dict[str, Any]:
        """Translate normalized request into Perplexity Agent API (/v1/agent) wire format.

        Translates legacy model aliases into documented effort levels ('fast' or 'low'),
        extracts system messages into top-level instructions, structures multi-turn turns
        under 'input', and strictly rejects streaming requests before network access.
        """
        if request.stream:
            raise InvalidRequestError(
                "Streaming is not supported by Perplexity adapter",
                provider_id=self.adapter_id,
            )

        effort = _MODEL_EFFORT_MAP.get(request.model)
        if effort is None:
            raise ModelNotFoundError(
                f"Model {request.model!r} not supported by Perplexity adapter",
                provider_id=self.adapter_id,
            )

        system_parts: list[str] = []
        input_items: list[dict[str, Any]] = []

        for msg in request.messages:
            if msg.role == "system":
                if msg.content:
                    system_parts.append(msg.content)
                continue

            if msg.role not in ("user", "assistant"):
                raise InvalidRequestError(
                    f"Unsupported message role {msg.role!r} for Perplexity adapter",
                    provider_id=self.adapter_id,
                )

            input_items.append(
                {
                    "type": "message",
                    "role": msg.role,
                    "content": msg.content,
                }
            )

        if not input_items:
            raise InvalidRequestError(
                "Perplexity request requires at least one user or assistant message in input",
                provider_id=self.adapter_id,
            )

        payload: dict[str, Any] = {
            "effort": effort,
            "input": input_items,
            "stream": False,
        }

        if system_parts:
            payload["instructions"] = "\n\n".join(system_parts)

        if request.max_tokens is not None:
            payload["max_output_tokens"] = request.max_tokens

        if request.temperature is not None:
            payload["temperature"] = request.temperature

        if request.top_p is not None:
            payload["top_p"] = request.top_p

        return payload

    def _parse_chat_response(self, data: dict[str, Any]) -> ChatCompletionResponse:
        """Parse Perplexity Agent API (/v1/agent) response into standard ChatCompletionResponse."""
        if not isinstance(data, dict):
            raise MalformedResponseError(
                f"Provider {self.adapter_id!r} response must be a JSON object",
                provider_id=self.adapter_id,
            )

        # Handle lifecycle status failures according to provider error conventions
        lifecycle_status = data.get("status")
        if lifecycle_status == "failed":
            error_info = data.get("error")
            err_code = None
            if isinstance(error_info, dict):
                err_msg = error_info.get("message") or "Perplexity agent run failed"
                err_code = error_info.get("code")
            elif isinstance(error_info, str):
                err_msg = error_info
            else:
                err_msg = data.get("failure_reason") or "Perplexity agent run failed"

            if err_code == 400 or "invalid" in str(err_msg).lower():
                raise InvalidRequestError(
                    f"Perplexity agent run failed: {err_msg}",
                    provider_id=self.adapter_id,
                    details=data,
                )
            raise ProviderUnavailableError(
                f"Perplexity agent run failed: {err_msg}",
                provider_id=self.adapter_id,
                details=data,
            )

        response_id = data.get("id") or f"agent-{uuid.uuid4().hex[:12]}"
        model_id = data.get("model") or "sonar"

        output_items = data.get("output")
        if output_items is None and "output_text" not in data:
            raise MalformedResponseError(
                f"Provider {self.adapter_id!r} response missing 'output' array",
                provider_id=self.adapter_id,
                details=data,
            )

        if output_items is not None and not isinstance(output_items, list):
            raise MalformedResponseError(
                f"Provider {self.adapter_id!r} response 'output' field must be an array",
                provider_id=self.adapter_id,
                details=data,
            )

        text_parts: list[str] = []
        raw_finish_reason: str | None = None

        if isinstance(output_items, list):
            for item in output_items:
                if not isinstance(item, dict):
                    continue

                item_type = item.get("type")
                item_role = item.get("role")

                # Skip retrieval results and citation metadata objects
                if item_type in ("search_results", "web_search", "citations"):
                    continue

                # Process assistant message output items
                if item_type == "message" or item_role == "assistant":
                    if "finish_reason" in item and item["finish_reason"]:
                        raw_finish_reason = str(item["finish_reason"])

                    content = item.get("content")
                    if isinstance(content, str):
                        text_parts.append(content)
                    elif isinstance(content, list):
                        for block in content:
                            if isinstance(block, dict):
                                if block.get("type") in ("text", "output_text"):
                                    text_val = block.get("text", "")
                                    if isinstance(text_val, str):
                                        text_parts.append(text_val)
                                elif "text" in block and isinstance(block["text"], str):
                                    text_parts.append(block["text"])
                            elif isinstance(block, str):
                                text_parts.append(block)
                    elif "text" in item and isinstance(item["text"], str):
                        text_parts.append(item["text"])

        # Fallback to top-level output_text if output items yielded no text
        if not text_parts and isinstance(data.get("output_text"), str) and data["output_text"]:
            text_parts.append(data["output_text"])

        extracted_text = "".join(text_parts)
        if not extracted_text:
            raise MalformedResponseError(
                f"Provider {self.adapter_id!r} response contained no assistant text in output",
                provider_id=self.adapter_id,
                details=data,
            )

        # Root-level finish_reason overrides item-level if present
        if "finish_reason" in data and data["finish_reason"]:
            raw_finish_reason = str(data["finish_reason"])

        # Normalize finish reason: map lifecycle statuses and reasons
        # to standard FreeFlow finish reasons. Never assign "completed",
        # "incomplete", or "failed" directly to finish_reason.
        norm_reason = (raw_finish_reason or "").lower()
        norm_status = (str(lifecycle_status) if lifecycle_status else "").lower()

        inc_details = data.get("incomplete_details")
        inc_reason = (
            str(inc_details.get("reason", "")).lower() if isinstance(inc_details, dict) else ""
        )

        if (
            norm_reason in ("length", "max_tokens", "max_output_tokens")
            or norm_status == "incomplete"
            or inc_reason in ("length", "max_tokens", "max_output_tokens")
        ):
            finish_reason = "length"
        else:
            finish_reason = "stop"

        # Usage parsing
        usage: UsageInfo | None = None
        raw_usage = data.get("usage")
        if isinstance(raw_usage, dict):
            prompt_tokens = raw_usage.get("input_tokens")
            if prompt_tokens is None:
                prompt_tokens = raw_usage.get("prompt_tokens")
            completion_tokens = raw_usage.get("output_tokens")
            if completion_tokens is None:
                completion_tokens = raw_usage.get("completion_tokens")

            total_tokens = raw_usage.get("total_tokens")
            if total_tokens is None and prompt_tokens is not None and completion_tokens is not None:
                total_tokens = prompt_tokens + completion_tokens

            usage = UsageInfo(
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                is_estimated=False,
            )

        created_val = data.get("created_at") or data.get("created")
        created_at = int(created_val) if isinstance(created_val, (int, float)) else int(time.time())

        return ChatCompletionResponse(
            id=str(response_id),
            provider_id=self.adapter_id,
            model=str(model_id),
            choices=[
                ChatChoice(
                    index=0,
                    message=ChatMessage(
                        role="assistant",
                        content=extracted_text,
                    ),
                    finish_reason=finish_reason,
                )
            ],
            created_at=created_at,
            usage=usage,
        )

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
        """Map Perplexity errors to the ProviderError taxonomy."""
        lowered = message.lower()
        lowered_code = (err_code or "").lower()
        if status_code == 400 and (
            "context" in lowered_code
            or "context length" in lowered
            or "context window" in lowered
            or "maximum context" in lowered
            or "prompt exceeds" in lowered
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
