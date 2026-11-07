"""Tests for provider authentication strategies and ProviderContext integration.

Validates:
- NoAuth produces no authentication headers.
- BearerTokenAuth sets Authorization: Bearer <token>.
- HeaderApiKeyAuth sets custom header and value.
- MissingAuth represents missing credentials and rejects execution without network calls.
- Secrets are masked in __repr__, __str__, and Pydantic serialization.
- Backward compatibility for ProviderContext(api_key=...) and ctx.api_key accessor.
- Explicit NoAuth is distinguished from unspecified (None) auth.
"""

import httpx
import pytest
from pydantic import SecretStr

from backend.providers.auth import (
    BearerTokenAuth,
    HeaderApiKeyAuth,
    MissingAuth,
    NoAuth,
)
from backend.providers.base import ProviderContext
from backend.providers.errors import AuthenticationError


@pytest.mark.anyio
async def test_no_auth_produces_no_headers():
    """Verify NoAuth leaves request headers untouched."""
    auth = NoAuth()
    assert auth.has_credentials is True

    req = httpx.Request("GET", "https://api.test/v1/models")
    req = await auth.apply(req)
    assert "Authorization" not in req.headers
    assert repr(auth) == "NoAuth()"
    assert str(auth) == "NoAuth()"


@pytest.mark.anyio
async def test_bearer_token_auth_headers():
    """Verify BearerTokenAuth applies standard Authorization header."""
    auth = BearerTokenAuth(token="sk-secret-token-12345")
    assert auth.has_credentials is True

    req = httpx.Request("GET", "https://api.test/v1/models")
    req = await auth.apply(req)
    assert req.headers["Authorization"] == "Bearer sk-secret-token-12345"


@pytest.mark.anyio
async def test_header_api_key_auth_headers():
    """Verify HeaderApiKeyAuth sets configured header name and value."""
    auth = HeaderApiKeyAuth(header_name="x-api-key", api_key="ant-secret-key-67890")
    assert auth.has_credentials is True

    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    req = await auth.apply(req)
    assert req.headers["x-api-key"] == "ant-secret-key-67890"
    assert "Authorization" not in req.headers


@pytest.mark.anyio
async def test_missing_auth_detects_unconfigured_credentials():
    """Verify MissingAuth indicates missing credentials and raises AuthenticationError on apply."""
    auth = MissingAuth(provider_id="openai", message="OPENAI_API_KEY environment variable missing")
    assert auth.has_credentials is False

    req = httpx.Request("GET", "https://api.openai.com/v1/models")
    with pytest.raises(AuthenticationError) as exc_info:
        await auth.apply(req)

    assert "OPENAI_API_KEY environment variable missing" in str(exc_info.value)
    assert exc_info.value.provider_id == "openai"


def test_auth_secret_redaction_in_repr_and_str():
    """Verify raw secret tokens never appear in repr or str outputs."""
    raw_secret = "super-secret-token-should-never-be-printed"

    bearer = BearerTokenAuth(token=raw_secret)
    assert raw_secret not in repr(bearer)
    assert raw_secret not in str(bearer)
    assert "**********" in repr(bearer)

    custom = HeaderApiKeyAuth(header_name="x-goog-api-key", api_key=raw_secret)
    assert raw_secret not in repr(custom)
    assert raw_secret not in str(custom)
    assert "**********" in repr(custom)


def test_auth_empty_token_indicates_no_credentials():
    """Verify empty or whitespace strings indicate missing credentials."""
    empty_bearer = BearerTokenAuth(token="   ")
    assert empty_bearer.has_credentials is False

    empty_custom = HeaderApiKeyAuth(header_name="x-key", api_key="")
    assert empty_custom.has_credentials is False


def test_provider_context_legacy_api_key_kwargs():
    """Verify ProviderContext(api_key=...) backward compatibility."""
    ctx = ProviderContext(base_url="https://api.test", api_key="legacy-key-xyz")
    assert ctx.base_url == "https://api.test"
    assert ctx.auth is not None
    assert isinstance(ctx.auth, BearerTokenAuth)
    assert ctx.api_key == "legacy-key-xyz"
    assert ctx.has_credentials is True


def test_provider_context_legacy_api_key_accessor_with_custom_header():
    """Verify legacy ctx.api_key accessor returns value from HeaderApiKeyAuth as well."""
    ctx = ProviderContext(
        auth=HeaderApiKeyAuth(header_name="x-api-key", api_key="custom-secret-key")
    )
    assert ctx.api_key == "custom-secret-key"
    assert ctx.has_credentials is True


def test_provider_context_unspecified_auth_is_none():
    """Verify default ProviderContext() leaves auth=None to allow adapter default inheritance."""
    ctx = ProviderContext()
    assert ctx.auth is None
    assert ctx.api_key is None
    assert ctx.has_credentials is False


def test_provider_context_explicit_no_auth():
    """Verify explicit NoAuth() in context is preserved and distinguishable from None."""
    ctx = ProviderContext(auth=NoAuth())
    assert ctx.auth is not None
    assert isinstance(ctx.auth, NoAuth)
    assert ctx.api_key is None
    assert ctx.has_credentials is True


def test_provider_context_serialization_does_not_leak_secrets():
    """Verify ProviderContext and auth models mask secrets and never leak in dumps or repr."""
    secret = "secret-token-that-must-not-leak-in-model-dump"
    ctx = ProviderContext(api_key=secret)

    # Context repr must never expose the raw secret
    assert secret not in repr(ctx)
    assert secret not in str(ctx)

    # Auth model dump preserves SecretStr masking
    assert isinstance(ctx.auth, BearerTokenAuth)
    auth_dump = ctx.auth.model_dump()
    assert isinstance(auth_dump["token"], SecretStr)
    assert auth_dump["token"].get_secret_value() == secret
    assert str(auth_dump["token"]) == "**********"

    # Context dump must never contain the plaintext secret
    context_dump = ctx.model_dump()
    assert secret not in str(context_dump)
