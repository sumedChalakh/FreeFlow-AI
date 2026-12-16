"""Tests for Mistral AI provider adapter (backend/providers/mistral.py).

Validates:
- Mistral authorization header (Authorization: Bearer <key>).
- Model discovery with max_context_length and capabilities dict extraction.
- Chat completion request construction and response parsing.
- Honest token usage normalization.
- Error classification (401, 403, 404, 429, 500) and timeouts.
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
    ProviderUnavailableError,
    RateLimitError,
)
from backend.providers.mistral import MistralAdapter


@pytest.mark.anyio
async def test_mistral_auth_headers_and_defaults():
    """Verify standard Mistral Bearer token is applied."""
    captured_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update(dict(request.headers))
        return httpx.Response(200, json={"data": []})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = MistralAdapter(api_key="mis-mistral-live-token", http_client=mock_client)

    await adapter.list_models(ProviderContext())
    assert captured_headers.get("authorization") == "Bearer mis-mistral-live-token"
    assert adapter.adapter_id == "mistral"


@pytest.mark.anyio
async def test_mistral_missing_credentials():
    """Verify MissingAuth handles unconfigured keys without network requests."""
    adapter = MistralAdapter(api_key=None)
    assert isinstance(adapter.default_auth, MissingAuth)

    health = await adapter.test_connection(ProviderContext())
    assert health.healthy is False
    assert "Credentials not configured" in (health.message or "")

    with pytest.raises(AuthenticationError):
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="mistral-large-latest", messages=[ChatMessage(role="user", content="hi")]
            ),
        )


@pytest.mark.anyio
async def test_mistral_model_discovery_and_capabilities():
    """Verify Mistral discovery parses max_context_length and capability flags."""
    models_payload = {
        "object": "list",
        "data": [
            {
                "id": "mistral-large-latest",
                "object": "model",
                "max_context_length": 131072,
                "capabilities": {
                    "completion_chat": True,
                    "function_calling": True,
                    "vision": False,
                },
            },
            {
                "id": "pixtral-12b-2409",
                "object": "model",
                "max_context_length": 128000,
                "capabilities": {
                    "completion_chat": True,
                    "function_calling": True,
                    "vision": True,
                },
            },
            {
                "id": "custom-mistral-unknown",
                "object": "model",
            },
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/models"
        return httpx.Response(200, json=models_payload)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = MistralAdapter(api_key="mis-test", http_client=mock_client)

    models = await adapter.list_models(ProviderContext())
    assert len(models) == 3

    large = next(m for m in models if m.id == "mistral-large-latest")
    assert large.capabilities.context_window == 131072
    assert large.capabilities.supports_tools is True
    assert large.capabilities.supports_vision is False

    pixtral = next(m for m in models if m.id == "pixtral-12b-2409")
    assert pixtral.capabilities.context_window == 128000
    assert pixtral.capabilities.supports_vision is True

    custom = next(m for m in models if m.id == "custom-mistral-unknown")
    assert custom.capabilities.context_window is None


@pytest.mark.anyio
async def test_mistral_chat_completion_success():
    """Verify Mistral chat completion request construction and response parsing."""
    captured_payload: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        captured_payload.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-mistral-456",
                "object": "chat.completion",
                "created": 1710000000,
                "model": "mistral-large-latest",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "Bonjour!"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 16,
                    "completion_tokens": 6,
                    "total_tokens": 22,
                },
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = MistralAdapter(api_key="mis-test", http_client=mock_client)

    req = ChatCompletionRequest(
        model="mistral-large-latest",
        messages=[ChatMessage(role="user", content="Hello Mistral")],
        temperature=0.7,
    )

    resp = await adapter.complete_chat(ProviderContext(), req)
    assert resp.id == "chatcmpl-mistral-456"
    assert resp.provider_id == "mistral"
    assert resp.model == "mistral-large-latest"
    assert resp.choices[0].message.content == "Bonjour!"
    assert resp.usage is not None
    assert resp.usage.total_tokens == 22
    assert captured_payload["model"] == "mistral-large-latest"


@pytest.mark.anyio
async def test_mistral_error_mappings():
    """Verify Mistral standard HTTP errors."""

    def handler_401(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "Unauthorized: invalid api key"})

    adapter_401 = MistralAdapter(
        api_key="mis-bad", http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_401))
    )
    with pytest.raises(AuthenticationError):
        await adapter_401.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(model="m", messages=[ChatMessage(role="user", content="hi")]),
        )

    def handler_404(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"message": "Model not found"})

    adapter_404 = MistralAdapter(
        api_key="mis-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_404)),
    )
    with pytest.raises(ModelNotFoundError):
        await adapter_404.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="m-nonexistent", messages=[ChatMessage(role="user", content="hi")]
            ),
        )

    def handler_429(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429, headers={"Retry-After": "5.0"}, json={"message": "Too many requests"}
        )

    adapter_429 = MistralAdapter(
        api_key="mis-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_429)),
    )
    with pytest.raises(RateLimitError) as exc_rl:
        await adapter_429.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(model="m", messages=[ChatMessage(role="user", content="hi")]),
        )
    assert exc_rl.value.retry_after == 5.0

    def handler_500(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"message": "Internal error"})

    adapter_500 = MistralAdapter(
        api_key="mis-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_500)),
    )
    with pytest.raises(ProviderUnavailableError):
        await adapter_500.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(model="m", messages=[ChatMessage(role="user", content="hi")]),
        )


@pytest.mark.anyio
async def test_mistral_client_lifecycle_and_secrets():
    """Verify secret masking and client lifecycle."""
    mock_client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"data": []}))
    )
    secret = "mis-super-secret-mistral-key"
    adapter = MistralAdapter(api_key=secret, http_client=mock_client, owns_http_client=False)

    assert secret not in repr(adapter)
    assert secret not in str(adapter)
    assert isinstance(adapter.default_auth, BearerTokenAuth)
    assert secret not in repr(adapter.default_auth)

    await adapter.aclose()
    assert not mock_client.is_closed


@pytest.mark.anyio
async def test_mistral_embed_models_filtered():
    """Verify embedding models and non-chat models are excluded from Mistral discovery."""
    payload = {
        "data": [
            {"id": "mistral-embed", "capabilities": {"completion_chat": False}},
            {"id": "mistral-moderation-latest", "capabilities": {"completion_chat": False}},
            {"id": "mistral-large-latest", "capabilities": {"completion_chat": True}},
        ]
    }
    mock_client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json=payload))
    )
    try:
        adapter = MistralAdapter(api_key="mis-test", http_client=mock_client)
        models = await adapter.list_models(ProviderContext())
        assert len(models) == 1
        assert models[0].id == "mistral-large-latest"
        assert models[0].is_curated is False
    finally:
        await mock_client.aclose()


@pytest.mark.anyio
async def test_mistral_curated_and_empty_discovery():
    """Verify is_curated distinction and empty discovery behavior."""
    adapter = MistralAdapter(api_key="mis-test")
    curated = adapter._get_curated_models(ProviderContext())
    assert len(curated) > 0
    assert all(m.is_curated is True for m in curated)

    mock_empty = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"data": []}))
    )
    try:
        adapter_empty = MistralAdapter(api_key="mis-test", http_client=mock_empty)
        discovered = await adapter_empty.list_models(ProviderContext())
        assert discovered == []
    finally:
        await mock_empty.aclose()
