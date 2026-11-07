"""Provider abstraction package for FreeFlow AI.

Provides the common interface, typed request/response models, normalized error hierarchy,
and mock implementations for AI providers.
"""

from .anthropic import AnthropicAdapter
from .auth import (
    BearerTokenAuth,
    HeaderApiKeyAuth,
    MissingAuth,
    NoAuth,
    ProviderAuth,
)
from .base import (
    ChatChoice,
    ChatCompletionRequest,
    ChatCompletionResponse,
    ChatMessage,
    ConnectionHealth,
    ModelCapability,
    ProviderAdapter,
    ProviderContext,
    ProviderModel,
    UsageInfo,
)
from .errors import (
    AuthenticationError,
    ContextLengthError,
    ErrorCategory,
    InvalidRequestError,
    MalformedResponseError,
    ModelNotFoundError,
    PermissionError,
    ProviderError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitError,
    UnsupportedCapabilityError,
)
from .gemini import GeminiAdapter
from .groq import GroqAdapter
from .mistral import MistralAdapter
from .mock import MockProviderAdapter
from .ollama import OllamaAdapter, detect_ollama_capabilities
from .openai import OpenAIAdapter
from .openai_compatible import OpenAICompatibleAdapter
from .registry import ProviderRegistry, registry

__all__ = [
    "AnthropicAdapter",
    "AuthenticationError",
    "BearerTokenAuth",
    "ChatChoice",
    "ChatCompletionRequest",
    "ChatCompletionResponse",
    "ChatMessage",
    "ConnectionHealth",
    "ContextLengthError",
    "ErrorCategory",
    "GeminiAdapter",
    "GroqAdapter",
    "HeaderApiKeyAuth",
    "InvalidRequestError",
    "MalformedResponseError",
    "MissingAuth",
    "MistralAdapter",
    "ModelCapability",
    "ModelNotFoundError",
    "MockProviderAdapter",
    "NoAuth",
    "OllamaAdapter",
    "OpenAIAdapter",
    "OpenAICompatibleAdapter",
    "PermissionError",
    "ProviderAdapter",
    "ProviderAuth",
    "ProviderContext",
    "ProviderError",
    "ProviderModel",
    "ProviderRegistry",
    "ProviderTimeoutError",
    "ProviderUnavailableError",
    "RateLimitError",
    "UnsupportedCapabilityError",
    "UsageInfo",
    "detect_ollama_capabilities",
    "registry",
]
