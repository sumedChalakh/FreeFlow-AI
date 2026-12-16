"""Tests for OpenAI provider adapter (backend/providers/openai.py).

Validates:
- OpenAI authorization header and custom organization/project headers.
- Request payload construction for /chat/completions.
- Model discovery and capability parsing for standard OpenAI models.
- Missing credentials reporting without network calls.
- Honest token usage normalization.
- Error normalization (401, 403, 404, 429, 400, 500).
- Subclass cleanup and client lifecycle.
"""

from typing import Any

import httpx
import pytest

from backend.providers.auth import BearerTokenAuth, MissingAuth
from backend.providers.base import ChatCompletionRequest, ChatMessage, ProviderContext
from backend.providers.errors import (
    AuthenticationError,
    ContextLengthError,
    ModelNotFoundError,
    PermissionError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitError,
)
from backend.providers.openai import OpenAIAdapter


@pytest.mark.anyio
async def test_openai_auth_headers_and_project_org():
    """Verify Bearer token, OpenAI-Organization, and OpenAI-Project headers are sent."""
    captured_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update(dict(request.headers))
        return httpx.Response(200, json={"data": []})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = OpenAIAdapter(
        api_key="sk-openai-live-key",
        organization="org-freeflow",
        project="proj-gateway",
        http_client=mock_client,
    )

    await adapter.list_models(ProviderContext())
    assert captured_headers.get("authorization") == "Bearer sk-openai-live-key"
    assert captured_headers.get("openai-organization") == "org-freeflow"
    assert captured_headers.get("openai-project") == "proj-gateway"


@pytest.mark.anyio
async def test_openai_missing_credentials():
    """Verify MissingAuth is initialized when api_key is None."""
    adapter = OpenAIAdapter(api_key=None)
    assert isinstance(adapter.default_auth, MissingAuth)

    health = await adapter.test_connection(ProviderContext())
    assert health.healthy is False
    assert "Credentials not configured" in (health.message or "")

    with pytest.raises(AuthenticationError):
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="gpt-4o",
                messages=[ChatMessage(role="user", content="hello")],
            ),
        )


@pytest.mark.anyio
async def test_openai_model_discovery_and_capabilities():
    """Verify discovery parsing and capability mapping for known OpenAI models."""
    models_payload = {
        "object": "list",
        "data": [
            {"id": "gpt-4o", "object": "model", "created": 1715368132},
            {"id": "gpt-4o-mini", "object": "model", "created": 1715368132},
            {"id": "o1-preview", "object": "model", "created": 1715368132},
            {"id": "custom-finetuned", "object": "model", "created": 1715368132},
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/models"
        return httpx.Response(200, json=models_payload)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = OpenAIAdapter(api_key="sk-test", http_client=mock_client)

    models = await adapter.list_models(ProviderContext())
    assert len(models) == 4

    gpt4o = next(m for m in models if m.id == "gpt-4o")
    assert gpt4o.capabilities.context_window == 128000
    assert gpt4o.capabilities.supports_vision is True
    assert gpt4o.capabilities.supports_tools is True
    assert gpt4o.capabilities.supports_streaming is True

    o1 = next(m for m in models if m.id == "o1-preview")
    assert o1.capabilities.context_window == 200000

    custom = next(m for m in models if m.id == "custom-finetuned")
    assert custom.capabilities.context_window is None


@pytest.mark.anyio
async def test_openai_chat_completion_success():
    """Verify chat completion request construction and response parsing."""
    captured_body: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        captured_body.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-9abc",
                "object": "chat.completion",
                "created": 1710000000,
                "model": "gpt-4o-mini",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "Hi there!"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 5,
                    "total_tokens": 15,
                },
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = OpenAIAdapter(api_key="sk-test", http_client=mock_client)

    req = ChatCompletionRequest(
        model="gpt-4o-mini",
        messages=[
            ChatMessage(role="system", content="Be helpful"),
            ChatMessage(role="user", content="Hello"),
        ],
        temperature=0.2,
        max_tokens=50,
    )

    resp = await adapter.complete_chat(ProviderContext(), req)
    assert resp.id == "chatcmpl-9abc"
    assert resp.provider_id == "openai"
    assert resp.model == "gpt-4o-mini"
    assert resp.choices[0].message.content == "Hi there!"
    assert resp.usage is not None
    assert resp.usage.prompt_tokens == 10
    assert resp.usage.completion_tokens == 5
    assert resp.usage.total_tokens == 15

    assert captured_body["model"] == "gpt-4o-mini"
    assert len(captured_body["messages"]) == 2
    assert captured_body["temperature"] == 0.2
    assert captured_body["max_tokens"] == 50


@pytest.mark.anyio
async def test_openai_error_mappings():
    """Verify OpenAI error payloads map accurately to ProviderError classes."""

    # 401 Unauthorized
    def handler_401(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            json={
                "error": {"message": "Incorrect API key provided", "type": "invalid_request_error"}
            },
        )

    adapter = OpenAIAdapter(
        api_key="sk-bad",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_401)),
    )
    with pytest.raises(AuthenticationError) as exc:
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="gpt-4o", messages=[ChatMessage(role="user", content="hi")]
            ),
        )
    assert exc.value.status_code == 401
    assert "Incorrect API key" in exc.value.message

    # 403 Forbidden
    def handler_403(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={"error": {"message": "Country unsupported", "type": "unsupported_country_error"}},
        )

    adapter = OpenAIAdapter(
        api_key="sk-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_403)),
    )
    with pytest.raises(PermissionError):
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="gpt-4o", messages=[ChatMessage(role="user", content="hi")]
            ),
        )

    # 404 Model Not Found
    def handler_404(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            404,
            json={
                "error": {
                    "message": "The model `gpt-fake` does not exist",
                    "code": "model_not_found",
                }
            },
        )

    adapter = OpenAIAdapter(
        api_key="sk-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_404)),
    )
    with pytest.raises(ModelNotFoundError):
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="gpt-fake", messages=[ChatMessage(role="user", content="hi")]
            ),
        )

    # 429 Rate Limit with Retry-After
    def handler_429(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            headers={"Retry-After": "4.0"},
            json={"error": {"message": "Rate limit exceeded", "type": "requests"}},
        )

    adapter = OpenAIAdapter(
        api_key="sk-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_429)),
    )
    with pytest.raises(RateLimitError) as exc_rl:
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="gpt-4o", messages=[ChatMessage(role="user", content="hi")]
            ),
        )
    assert exc_rl.value.retry_after == 4.0
    assert exc_rl.value.is_retryable is True

    # 400 Context Length Exceeded
    def handler_400(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "error": {
                    "message": "Maximum context length is 128000 tokens",
                    "code": "context_length_exceeded",
                }
            },
        )

    adapter = OpenAIAdapter(
        api_key="sk-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_400)),
    )
    with pytest.raises(ContextLengthError) as exc_cl:
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="gpt-4o", messages=[ChatMessage(role="user", content="hi")]
            ),
        )
    assert exc_cl.value.is_retryable is False

    # 500 Server Error
    def handler_500(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            500,
            json={"error": {"message": "OpenAI internal server error"}},
        )

    adapter = OpenAIAdapter(
        api_key="sk-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_500)),
    )
    with pytest.raises(ProviderUnavailableError):
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="gpt-4o", messages=[ChatMessage(role="user", content="hi")]
            ),
        )


@pytest.mark.anyio
async def test_openai_transport_timeout_and_network_error():
    """Verify transport-level timeout and connection failures map correctly."""

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Read timed out")

    adapter_timeout = OpenAIAdapter(
        api_key="sk-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler)),
    )
    with pytest.raises(ProviderTimeoutError):
        await adapter_timeout.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="gpt-4o", messages=[ChatMessage(role="user", content="hi")]
            ),
        )

    def connect_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused")

    adapter_connect = OpenAIAdapter(
        api_key="sk-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(connect_handler)),
    )
    with pytest.raises(ProviderUnavailableError):
        await adapter_connect.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="gpt-4o", messages=[ChatMessage(role="user", content="hi")]
            ),
        )


@pytest.mark.anyio
async def test_openai_client_lifecycle_and_secret_redaction():
    """Verify injected HTTP client is not closed on aclose() and secrets are not leaked in repr."""
    mock_client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"data": []}))
    )
    secret = "sk-super-secret-openai-token"
    adapter = OpenAIAdapter(api_key=secret, http_client=mock_client, owns_http_client=False)

    assert secret not in repr(adapter)
    assert secret not in str(adapter)
    assert isinstance(adapter.default_auth, BearerTokenAuth)
    assert secret not in repr(adapter.default_auth)

    await adapter.aclose()
    assert not mock_client.is_closed


@pytest.mark.anyio
async def test_openai_non_chat_models_filtered():
    """Verify non-chat models (embedding, audio, tts, dall-e) are excluded from discovery."""
    models_payload = {
        "data": [
            {"id": "text-embedding-3-small"},
            {"id": "text-embedding-ada-002"},
            {"id": "whisper-1"},
            {"id": "dall-e-3"},
            {"id": "tts-1"},
            {"id": "babbage-002"},
            {"id": "gpt-4o"},
        ]
    }
    mock_client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json=models_payload))
    )
    try:
        adapter = OpenAIAdapter(api_key="sk-test", http_client=mock_client)
        models = await adapter.list_models(ProviderContext())
        assert len(models) == 1
        assert models[0].id == "gpt-4o"
        assert models[0].is_curated is False
    finally:
        await mock_client.aclose()


@pytest.mark.anyio
async def test_openai_curated_and_empty_discovery():
    """Verify is_curated distinction and empty discovery behavior."""
    adapter = OpenAIAdapter(api_key="sk-test")
    curated = adapter._get_curated_models(ProviderContext())
    assert len(curated) > 0
    assert all(m.is_curated is True for m in curated)

    mock_empty = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"data": []}))
    )
    try:
        adapter_empty = OpenAIAdapter(api_key="sk-test", http_client=mock_empty)
        discovered = await adapter_empty.list_models(ProviderContext())
        assert discovered == []
    finally:
        await mock_empty.aclose()
