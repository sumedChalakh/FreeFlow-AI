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
    ChatStreamChunk,
    ConnectionHealth,
    ModelCapability,
    ProviderAdapter,
    ProviderContext,
    ProviderModel,
    UsageInfo,
)
from .credentials import (
    CredentialStore,
    CredentialStoreDisabledError,
    CredentialStoreError,
    CredentialStoreUnavailableError,
    EnvOnlyCredentialStore,
    KeyringCredentialStore,
    create_credential_store,
)
from .deepseek import DeepSeekAdapter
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
from .factory import (
    SUPPORTED_PROVIDERS,
    ProviderConfig,
    ProviderFactory,
    default_factory,
    initialize_providers,
)
from .gemini import GeminiAdapter
from .groq import GroqAdapter
from .mistral import MistralAdapter
from .mock import MockProviderAdapter
from .ollama import OllamaAdapter, detect_ollama_capabilities
from .openai import OpenAIAdapter
from .openai_compatible import OpenAICompatibleAdapter
from .openrouter import OpenRouterAdapter
from .perplexity import PerplexityAdapter
from .registry import ProviderRegistry, registry
from .together import TogetherAdapter

__all__ = [
    "AnthropicAdapter",
    "AuthenticationError",
    "BearerTokenAuth",
    "ChatChoice",
    "ChatCompletionRequest",
    "ChatCompletionResponse",
    "ChatMessage",
    "ChatStreamChunk",
    "ConnectionHealth",
    "ContextLengthError",
    "CredentialStore",
    "CredentialStoreDisabledError",
    "CredentialStoreError",
    "CredentialStoreUnavailableError",
    "DeepSeekAdapter",
    "EnvOnlyCredentialStore",
    "ErrorCategory",
    "GeminiAdapter",
    "GroqAdapter",
    "HeaderApiKeyAuth",
    "InvalidRequestError",
    "KeyringCredentialStore",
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
    "OpenRouterAdapter",
    "PermissionError",
    "PerplexityAdapter",
    "ProviderAdapter",
    "ProviderAuth",
    "ProviderContext",
    "ProviderError",
    "ProviderModel",
    "ProviderRegistry",
    "ProviderTimeoutError",
    "ProviderUnavailableError",
    "RateLimitError",
    "SUPPORTED_PROVIDERS",
    "TogetherAdapter",
    "UnsupportedCapabilityError",
    "UsageInfo",
    "create_credential_store",
    "default_factory",
    "detect_ollama_capabilities",
    "initialize_providers",
    "registry",
    "ProviderConfig",
    "ProviderFactory",
]
