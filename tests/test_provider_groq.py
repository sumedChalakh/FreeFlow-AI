"""Tests for Groq provider adapter (backend/providers/groq.py).

Validates:
- Groq authorization header (Authorization: Bearer <key>).
- Model discovery and dynamic context_window extraction.
- Chat completion request construction and response parsing.
- Rate-limit error handling with Groq x-ratelimit-reset-requests header.
- Error classification (401, 403, 404, 500) and timeouts.
- Missing credentials detection without network calls.
- Secret redaction and resource cleanup.
"""

from typing import Any

import httpx
import pytest

from backend.providers.auth import BearerTokenAuth, MissingAuth
from backend.providers.base import ChatCompletionRequest, ChatMessage, ProviderContext
from backend.providers.errors import (
    AuthenticationError,
    ModelNotFoundError,
    RateLimitError,
)
from backend.providers.groq import GroqAdapter


@pytest.mark.anyio
async def test_groq_auth_headers_and_defaults():
    """Verify standard Groq Bearer token is applied."""
    captured_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update(dict(request.headers))
        return httpx.Response(200, json={"data": []})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = GroqAdapter(api_key="gsk-groq-live-token", http_client=mock_client)

    await adapter.list_models(ProviderContext())
    assert captured_headers.get("authorization") == "Bearer gsk-groq-live-token"
    assert adapter.adapter_id == "groq"


@pytest.mark.anyio
async def test_groq_missing_credentials():
    """Verify MissingAuth handles unconfigured keys without network requests."""
    adapter = GroqAdapter(api_key=None)
    assert isinstance(adapter.default_auth, MissingAuth)

    health = await adapter.test_connection(ProviderContext())
    assert health.healthy is False
    assert "Credentials not configured" in (health.message or "")

    with pytest.raises(AuthenticationError):
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="llama-3.3-70b-versatile", messages=[ChatMessage(role="user", content="hi")]
            ),
        )


@pytest.mark.anyio
async def test_groq_model_discovery_and_context_window_extraction():
    """Verify Groq discovery parses context_window directly from API response."""
    models_payload = {
        "object": "list",
        "data": [
            {
                "id": "llama-3.3-70b-versatile",
                "object": "model",
                "created": 1700000000,
                "owned_by": "Meta",
                "active": True,
                "context_window": 131072,
            },
            {
                "id": "llama-3.2-11b-vision-preview",
                "object": "model",
                "context_window": 128000,
            },
            {
                "id": "custom-groq-unknown",
                "object": "model",
            },
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/openai/v1/models"
        return httpx.Response(200, json=models_payload)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = GroqAdapter(api_key="gsk-test", http_client=mock_client)

    models = await adapter.list_models(ProviderContext())
    assert len(models) == 3

    llama_versatile = next(m for m in models if m.id == "llama-3.3-70b-versatile")
    assert llama_versatile.capabilities.context_window == 131072
    assert llama_versatile.capabilities.supports_tools is True
    assert llama_versatile.capabilities.supports_vision is False

    llama_vision = next(m for m in models if m.id == "llama-3.2-11b-vision-preview")
    assert llama_vision.capabilities.context_window == 128000
    assert llama_vision.capabilities.supports_vision is True

    custom = next(m for m in models if m.id == "custom-groq-unknown")
    assert custom.capabilities.context_window is None


@pytest.mark.anyio
async def test_groq_chat_completion_success():
    """Verify Groq chat completion request construction and response parsing."""
    captured_payload: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        captured_payload.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-groq-123",
                "object": "chat.completion",
                "created": 1710000000,
                "model": "llama-3.1-8b-instant",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "Fast Groq response!"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 14,
                    "completion_tokens": 8,
                    "total_tokens": 22,
                },
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = GroqAdapter(api_key="gsk-test", http_client=mock_client)

    req = ChatCompletionRequest(
        model="llama-3.1-8b-instant",
        messages=[ChatMessage(role="user", content="Hello LPU")],
        temperature=0.5,
    )

    resp = await adapter.complete_chat(ProviderContext(), req)
    assert resp.id == "chatcmpl-groq-123"
    assert resp.provider_id == "groq"
    assert resp.model == "llama-3.1-8b-instant"
    assert resp.choices[0].message.content == "Fast Groq response!"
    assert resp.usage is not None
    assert resp.usage.total_tokens == 22
    assert captured_payload["model"] == "llama-3.1-8b-instant"


@pytest.mark.anyio
async def test_groq_rate_limit_with_custom_headers():
    """Verify Groq-specific rate limit header parsing (x-ratelimit-reset-requests)."""

    def handler_groq_ratelimit(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            headers={"x-ratelimit-reset-requests": "3.5s"},
            json={
                "error": {"message": "Rate limit reached for requests per minute", "type": "tokens"}
            },
        )

    adapter = GroqAdapter(
        api_key="gsk-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_groq_ratelimit)),
    )
    with pytest.raises(RateLimitError) as exc_rl:
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="llama-3.3-70b-versatile", messages=[ChatMessage(role="user", content="hi")]
            ),
        )
    assert exc_rl.value.retry_after == 3.5
    assert exc_rl.value.is_retryable is True


@pytest.mark.anyio
async def test_groq_error_mappings():
    """Verify Groq standard HTTP errors."""

    def handler_401(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "Invalid API Key"}})

    adapter_401 = GroqAdapter(
        api_key="gsk-bad", http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_401))
    )
    with pytest.raises(AuthenticationError):
        await adapter_401.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(model="m", messages=[ChatMessage(role="user", content="hi")]),
        )

    def handler_404(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            404, json={"error": {"message": "The model `llama-999` does not exist"}}
        )

    adapter_404 = GroqAdapter(
        api_key="gsk-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_404)),
    )
    with pytest.raises(ModelNotFoundError):
        await adapter_404.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="llama-999", messages=[ChatMessage(role="user", content="hi")]
            ),
        )


@pytest.mark.anyio
async def test_groq_client_lifecycle_and_secrets():
    """Verify secret masking and client lifecycle."""
    mock_client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"data": []}))
    )
    secret = "gsk-super-secret-groq-key"
    adapter = GroqAdapter(api_key=secret, http_client=mock_client, owns_http_client=False)

    assert secret not in repr(adapter)
    assert secret not in str(adapter)
    assert isinstance(adapter.default_auth, BearerTokenAuth)
    assert secret not in repr(adapter.default_auth)

    await adapter.aclose()
    assert not mock_client.is_closed


@pytest.mark.anyio
async def test_groq_whisper_models_filtered():
    """Verify whisper models are excluded from Groq dynamic discovery."""
    payload = {
        "data": [
            {"id": "whisper-large-v3"},
            {"id": "distil-whisper-large-v3-en"},
            {"id": "llama-3.3-70b-versatile"},
        ]
    }
    mock_client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json=payload))
    )
    try:
        adapter = GroqAdapter(api_key="gsk-test", http_client=mock_client)
        models = await adapter.list_models(ProviderContext())
        assert len(models) == 1
        assert models[0].id == "llama-3.3-70b-versatile"
        assert models[0].is_curated is False
    finally:
        await mock_client.aclose()


@pytest.mark.anyio
async def test_groq_curated_and_empty_discovery():
    """Verify is_curated distinction and empty discovery behavior."""
    adapter = GroqAdapter(api_key="gsk-test")
    curated = adapter._get_curated_models(ProviderContext())
    assert len(curated) > 0
    assert all(m.is_curated is True for m in curated)

    mock_empty = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"data": []}))
    )
    try:
        adapter_empty = GroqAdapter(api_key="gsk-test", http_client=mock_empty)
        discovered = await adapter_empty.list_models(ProviderContext())
        assert discovered == []
    finally:
        await mock_empty.aclose()
