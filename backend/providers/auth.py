"""Authentication models and strategies for FreeFlow AI provider adapters.

Implements secret-safe, asynchronous, request-oriented authentication strategies.
Supports Bearer tokens, custom headers, NoAuth, and explicit MissingAuth.
"""

from abc import ABC, abstractmethod

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr


class ProviderAuth(BaseModel, ABC):
    """Abstract base contract for provider authentication.

    Receives the actual httpx.Request and applies authentication headers or
    parameters asynchronously before execution.
    """

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    @property
    def has_credentials(self) -> bool:
        """Whether valid credential material is present."""
        return True

    @abstractmethod
    async def apply(self, request: httpx.Request) -> httpx.Request:
        """Apply authentication to the outgoing HTTP request."""
        ...


class NoAuth(ProviderAuth):
    """Explicit unauthenticated strategy.

    When explicitly configured, prevents an adapter from falling back to default
    credentials.
    """

    @property
    def has_credentials(self) -> bool:
        return True

    async def apply(self, request: httpx.Request) -> httpx.Request:
        return request

    def __repr__(self) -> str:
        return "NoAuth()"

    def __str__(self) -> str:
        return "NoAuth()"


class MissingAuth(ProviderAuth):
    """Explicit representation of missing or unconfigured credentials.

    Used when a provider requires authentication but no key was supplied in
    the environment or context.
    """

    provider_id: str = Field(default="unknown", description="ID of provider lacking credentials")
    message: str = Field(default="Credentials not configured", description="Diagnostic detail")

    @property
    def has_credentials(self) -> bool:
        return False

    async def apply(self, request: httpx.Request) -> httpx.Request:
        from .errors import AuthenticationError

        raise AuthenticationError(
            f"Authentication failed: {self.message} for provider {self.provider_id!r}",
            provider_id=self.provider_id,
        )

    def __repr__(self) -> str:
        return f"MissingAuth(provider_id={self.provider_id!r})"

    def __str__(self) -> str:
        return f"MissingAuth(provider_id={self.provider_id!r})"


class BearerTokenAuth(ProviderAuth):
    """Standard HTTP Authorization Bearer token strategy."""

    token: SecretStr = Field(..., description="Secret bearer token")

    @property
    def has_credentials(self) -> bool:
        return bool(self.token.get_secret_value().strip())

    async def apply(self, request: httpx.Request) -> httpx.Request:
        request.headers["Authorization"] = f"Bearer {self.token.get_secret_value()}"
        return request

    def __repr__(self) -> str:
        return "BearerTokenAuth(token=SecretStr('**********'))"

    def __str__(self) -> str:
        return "BearerTokenAuth(token=SecretStr('**********'))"


class HeaderApiKeyAuth(ProviderAuth):
    """Custom API-key header strategy (e.g. x-api-key, api-key, x-goog-api-key)."""

    header_name: str = Field(..., description="HTTP header name")
    api_key: SecretStr = Field(..., description="Secret API key")

    @property
    def has_credentials(self) -> bool:
        return bool(self.header_name.strip() and self.api_key.get_secret_value().strip())

    async def apply(self, request: httpx.Request) -> httpx.Request:
        request.headers[self.header_name] = self.api_key.get_secret_value()
        return request

    def __repr__(self) -> str:
        return (
            f"HeaderApiKeyAuth(header_name={self.header_name!r}, api_key=SecretStr('**********'))"
        )

    def __str__(self) -> str:
        return (
            f"HeaderApiKeyAuth(header_name={self.header_name!r}, api_key=SecretStr('**********'))"
        )
