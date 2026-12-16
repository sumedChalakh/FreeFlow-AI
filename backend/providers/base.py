"""Base models, protocols, and interfaces for FreeFlow AI provider adapters.

These types define the shared contracts for model discovery, connection verification,
and chat completion across all provider implementations.
"""

import time
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from .auth import BearerTokenAuth, HeaderApiKeyAuth, ProviderAuth
from .errors import UnsupportedCapabilityError


class ChatMessage(BaseModel):
    """A single message within a chat completion request or response."""

    role: str = Field(..., description="Message role (e.g. 'system', 'user', 'assistant')")
    content: str = Field(..., description="Text content of the message")
    name: str | None = Field(default=None, description="Optional author identifier")


class ChatCompletionRequest(BaseModel):
    """Normalized chat completion request passed to provider adapters."""

    model_config = ConfigDict(extra="allow")

    model: str = Field(..., description="Target model identifier")
    messages: list[ChatMessage] = Field(
        ..., min_length=1, description="Ordered conversation history"
    )
    max_tokens: int | None = Field(
        default=None, ge=1, description="Upper bound on generated tokens"
    )
    temperature: float | None = Field(
        default=None, ge=0.0, le=2.0, description="Sampling temperature"
    )
    top_p: float | None = Field(
        default=None, ge=0.0, le=1.0, description="Nucleus sampling probability"
    )
    stream: bool = Field(default=False, description="Whether token streaming is requested")
    stop: list[str] | str | None = Field(default=None, description="Stop sequence(s)")
    disable_thinking: bool | None = Field(
        default=None,
        description=("Optional hint to disable reasoning tokens when supported by the adapter"),
    )


class UsageInfo(BaseModel):
    """Token consumption metadata.

    Per product requirements, missing provider counts are represented as None (unknown),
    never fabricated or defaulted to zero.
    """

    prompt_tokens: int | None = Field(default=None, description="Input tokens used, if reported")
    completion_tokens: int | None = Field(
        default=None, description="Generated tokens used, if reported"
    )
    total_tokens: int | None = Field(default=None, description="Total tokens used, if reported")
    is_estimated: bool = Field(default=False, description="Whether counts are locally estimated")

    @property
    def is_known(self) -> bool:
        """Indicates if any concrete token count was provided."""
        return self.total_tokens is not None or self.prompt_tokens is not None


class ChatChoice(BaseModel):
    """A generated choice within a chat completion response."""

    index: int = Field(default=0, description="Choice index")
    message: ChatMessage = Field(..., description="Generated assistant message")
    finish_reason: str | None = Field(default="stop", description="Reason generation terminated")


class ChatCompletionResponse(BaseModel):
    """Normalized chat completion response returned by provider adapters."""

    id: str = Field(..., description="Unique response identifier")
    provider_id: str = Field(..., description="ID of the provider fulfilling the request")
    model: str = Field(..., description="Model ID that generated the completion")
    choices: list[ChatChoice] = Field(..., min_length=1, description="Generated choices")
    created_at: int = Field(default_factory=lambda: int(time.time()), description="Unix timestamp")
    usage: UsageInfo | None = Field(default=None, description="Token usage, or None if omitted")


class ChatStreamChunk(BaseModel):
    """Normalized incremental chunk emitted during SSE streaming."""

    id: str = Field(..., description="Completion stream identifier")
    provider_id: str = Field(..., description="ID of the provider fulfilling the request")
    model: str = Field(..., description="Model ID generating the stream")
    delta_content: str = Field(default="", description="Incremental assistant text delta")
    delta_role: str | None = Field(default=None, description="Incremental role if emitted")
    finish_reason: str | None = Field(
        default=None, description="Terminal finish reason when stream completes"
    )
    usage: UsageInfo | None = Field(
        default=None, description="Token usage if reported by upstream stream"
    )
    created_at: int = Field(default_factory=lambda: int(time.time()), description="Unix timestamp")


class ModelCapability(BaseModel):
    """Capabilities supported by a specific model deployment."""

    supports_streaming: bool = Field(default=False, description="Supports SSE token streaming")
    supports_tools: bool = Field(default=False, description="Supports function/tool calling")
    supports_vision: bool = Field(default=False, description="Supports image/multimodal inputs")
    context_window: int | None = Field(
        default=None, ge=1, description="Context window tokens, if known"
    )


class ProviderModel(BaseModel):
    """Metadata representing a model available through an adapter."""

    id: str = Field(..., description="Model identifier used in API requests")
    provider_id: str = Field(..., description="Adapter/provider managing this model")
    display_name: str = Field(..., description="Human-readable model name")
    capabilities: ModelCapability = Field(
        default_factory=ModelCapability, description="Model features"
    )
    is_local: bool = Field(
        default=False, description="True if hosted on local hardware (e.g. Ollama)"
    )
    is_curated: bool = Field(
        default=False,
        description="True if model metadata is statically curated rather than dynamically verified",
    )


class ConnectionHealth(BaseModel):
    """Result of a provider connectivity / health check."""

    healthy: bool = Field(..., description="Whether the provider is reachable and operational")
    message: str | None = Field(default=None, description="Diagnostic summary or safe error detail")
    latency_ms: float | None = Field(
        default=None, ge=0.0, description="Roundtrip check latency in milliseconds"
    )


class ProviderContext(BaseModel):
    """Runtime execution context provided to an adapter call.

    Supplies endpoints and credentials without exposing them in unredacted logs.
    Supports secret-safe ProviderAuth strategies with backward compatibility
    for legacy api_key kwargs and accessors.
    """

    base_url: str | None = Field(
        default=None, description="Custom base URL for the provider endpoint"
    )
    timeout_seconds: float = Field(
        default=30.0, gt=0.0, description="Request timeout ceiling in seconds"
    )
    auth: ProviderAuth | None = Field(
        default=None,
        description="Authentication strategy; None indicates default adapter credentials apply",
    )
    extra_headers: dict[str, str] = Field(default_factory=dict, description="Additional headers")

    def __init__(
        self,
        base_url: str | None = None,
        timeout_seconds: float = 30.0,
        auth: ProviderAuth | None = None,
        extra_headers: dict[str, str] | None = None,
        api_key: str | None = None,
        **data: Any,
    ) -> None:
        if api_key is not None and auth is None:
            auth = BearerTokenAuth(token=SecretStr(api_key))
        super().__init__(
            base_url=base_url,
            timeout_seconds=timeout_seconds,
            auth=auth,
            extra_headers=extra_headers if extra_headers is not None else {},
            **data,
        )

    @model_validator(mode="before")
    @classmethod
    def _convert_legacy_api_key(cls, data: Any) -> Any:
        """Backward-compatible conversion for legacy api_key parameter."""
        if isinstance(data, dict):
            api_key = data.pop("api_key", None)
            if api_key is not None and "auth" not in data:
                if isinstance(api_key, str) and api_key:
                    data["auth"] = BearerTokenAuth(token=SecretStr(api_key))
                elif isinstance(api_key, ProviderAuth):
                    data["auth"] = api_key
        return data

    @property
    def api_key(self) -> str | None:
        """Legacy accessor returning plaintext credential if set on supported auth."""
        if self.auth is None:
            return None
        if isinstance(self.auth, BearerTokenAuth):
            return self.auth.token.get_secret_value()
        if isinstance(self.auth, HeaderApiKeyAuth):
            return self.auth.api_key.get_secret_value()
        return None

    @property
    def has_credentials(self) -> bool:
        """Indicates whether valid credentials are configured on this context."""
        if self.auth is not None:
            return self.auth.has_credentials
        return False


class ProviderAdapter(ABC):
    """Abstract base protocol for all FreeFlow AI provider adapters.

    Every concrete adapter (mock, Ollama, OpenAI, Anthropic, etc.) implements this interface.
    Core routing and higher-level gateways call this contract without vendor-specific branching.
    """

    enabled: bool = True
    is_local: bool = False
    supports_streaming: bool = False

    @property
    @abstractmethod
    def adapter_id(self) -> str:
        """Unique identifier of the adapter (e.g., 'mock', 'ollama', 'openai')."""
        ...

    @abstractmethod
    async def list_models(self, context: ProviderContext) -> list[ProviderModel]:
        """Discover models provided by this adapter."""
        ...

    @abstractmethod
    async def test_connection(self, context: ProviderContext) -> ConnectionHealth:
        """Perform a safe health/connectivity probe."""
        ...

    @abstractmethod
    async def complete_chat(
        self,
        context: ProviderContext,
        request: ChatCompletionRequest,
    ) -> ChatCompletionResponse:
        """Execute a non-streaming chat completion."""
        ...

    def stream_chat(
        self,
        context: ProviderContext,
        request: ChatCompletionRequest,
    ) -> AsyncIterator[ChatStreamChunk]:
        """Execute a streaming chat completion emitting normalized ChatStreamChunk items."""
        raise UnsupportedCapabilityError(
            f"Provider {self.adapter_id!r} does not support streaming",
            provider_id=self.adapter_id,
        )
