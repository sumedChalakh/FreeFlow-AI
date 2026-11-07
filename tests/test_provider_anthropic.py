"""Tests for Anthropic provider adapter (backend/providers/anthropic.py).

Validates:
- x-api-key and anthropic-version authentication and protocol headers.
- System message extraction to top-level 'system' parameter.
- Messages API wire-format translation and max_tokens requirement.
- Content block parsing and stop_reason normalization.
- Token usage normalization (input_tokens/output_tokens).
- Error normalization (401, 403, 404, 429, 400, 529 overloaded).
- Missing credentials rejection without network calls.
- Secret redaction and HTTP client lifecycle management.
"""

from typing import Any

import httpx
import pytest

from backend.providers.anthropic import AnthropicAdapter
from backend.providers.auth import HeaderApiKeyAuth, MissingAuth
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


@pytest.mark.anyio
async def test_anthropic_headers_and_auth():
    """Verify x-api-key and anthropic-version headers are set."""
    captured_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update(dict(request.headers))
        return httpx.Response(200, json={"data": []})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = AnthropicAdapter(api_key="sk-ant-test-token", http_client=mock_client)

    await adapter.list_models(ProviderContext())
    assert captured_headers.get("x-api-key") == "sk-ant-test-token"
    assert captured_headers.get("anthropic-version") == "2023-06-01"
    assert adapter.adapter_id == "anthropic"


@pytest.mark.anyio
async def test_anthropic_missing_credentials():
    """Verify MissingAuth handles unconfigured keys without network requests."""
    adapter = AnthropicAdapter(api_key=None)
    assert isinstance(adapter.default_auth, MissingAuth)

    health = await adapter.test_connection(ProviderContext())
    assert health.healthy is False
    assert "Credentials not configured" in (health.message or "")

    with pytest.raises(AuthenticationError):
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="claude-3-5-sonnet-20241022",
                messages=[ChatMessage(role="user", content="hi")],
            ),
        )


@pytest.mark.anyio
async def test_anthropic_payload_translation_system_and_messages():
    """Verify system messages are extracted to top-level system parameter."""
    captured_payload: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        assert request.url.path == "/v1/messages"
        captured_payload.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "id": "msg_01X7",
                "type": "message",
                "role": "assistant",
                "content": [{"type": "text", "text": "Anthropic response"}],
                "model": "claude-3-5-sonnet-20241022",
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 25, "output_tokens": 12},
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = AnthropicAdapter(api_key="sk-ant-test", http_client=mock_client)

    req = ChatCompletionRequest(
        model="claude-3-5-sonnet-20241022",
        messages=[
            ChatMessage(role="system", content="System instruction 1"),
            ChatMessage(role="system", content="System instruction 2"),
            ChatMessage(role="user", content="Hello Claude"),
        ],
        temperature=0.3,
    )

    resp = await adapter.complete_chat(ProviderContext(), req)
    assert resp.id == "msg_01X7"
    assert resp.provider_id == "anthropic"
    assert resp.model == "claude-3-5-sonnet-20241022"
    assert resp.choices[0].message.content == "Anthropic response"
    assert resp.choices[0].finish_reason == "stop"
    assert resp.usage is not None
    assert resp.usage.prompt_tokens == 25
    assert resp.usage.completion_tokens == 12
    assert resp.usage.total_tokens == 37

    # Verify wire payload structure
    assert captured_payload["model"] == "claude-3-5-sonnet-20241022"
    assert captured_payload["system"] == "System instruction 1\n\nSystem instruction 2"
    assert len(captured_payload["messages"]) == 1
    assert captured_payload["messages"][0] == {"role": "user", "content": "Hello Claude"}
    assert captured_payload["max_tokens"] == 4096  # default applied
    assert captured_payload["temperature"] == 0.3


@pytest.mark.anyio
async def test_anthropic_stop_reason_and_usage_normalization():
    """Verify stop_reason mappings and honest usage parsing."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "msg_stop",
                "content": [{"type": "text", "text": "Token limit reached"}],
                "stop_reason": "max_tokens",
                "usage": {"input_tokens": 50},  # output_tokens omitted
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = AnthropicAdapter(api_key="sk-ant-test", http_client=mock_client)

    resp = await adapter.complete_chat(
        ProviderContext(),
        ChatCompletionRequest(
            model="claude-3-haiku-20240307", messages=[ChatMessage(role="user", content="hi")]
        ),
    )
    assert resp.choices[0].finish_reason == "length"
    assert resp.usage is not None
    assert resp.usage.prompt_tokens == 50
    assert resp.usage.completion_tokens is None
    assert resp.usage.total_tokens is None
    assert resp.usage.is_known is True


@pytest.mark.anyio
async def test_anthropic_error_mappings():
    """Verify Anthropic specific error types map accurately."""

    # 401 authentication_error
    def handler_401(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            json={
                "type": "error",
                "error": {"type": "authentication_error", "message": "invalid x-api-key"},
            },
        )

    adapter = AnthropicAdapter(
        api_key="sk-ant-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_401)),
    )
    with pytest.raises(AuthenticationError):
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(model="c", messages=[ChatMessage(role="user", content="hi")]),
        )

    # 403 permission_error
    def handler_403(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={
                "type": "error",
                "error": {"type": "permission_error", "message": "workspace access denied"},
            },
        )

    adapter = AnthropicAdapter(
        api_key="sk-ant-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_403)),
    )
    with pytest.raises(PermissionError):
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(model="c", messages=[ChatMessage(role="user", content="hi")]),
        )

    # 404 not_found_error
    def handler_404(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            404,
            json={
                "type": "error",
                "error": {"type": "not_found_error", "message": "model not found"},
            },
        )

    adapter = AnthropicAdapter(
        api_key="sk-ant-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_404)),
    )
    with pytest.raises(ModelNotFoundError):
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(model="c", messages=[ChatMessage(role="user", content="hi")]),
        )

    # 429 rate_limit_error with Retry-After
    def handler_429(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            headers={"Retry-After": "6.0"},
            json={
                "type": "error",
                "error": {"type": "rate_limit_error", "message": "rate limit reached"},
            },
        )

    adapter = AnthropicAdapter(
        api_key="sk-ant-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_429)),
    )
    with pytest.raises(RateLimitError) as exc_rl:
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(model="c", messages=[ChatMessage(role="user", content="hi")]),
        )
    assert exc_rl.value.retry_after == 6.0
    assert exc_rl.value.is_retryable is True

    # 529 overloaded_error
    def handler_529(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            529,
            json={
                "type": "error",
                "error": {
                    "type": "overloaded_error",
                    "message": "Anthropic API is currently overloaded",
                },
            },
        )

    adapter = AnthropicAdapter(
        api_key="sk-ant-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_529)),
    )
    with pytest.raises(ProviderUnavailableError) as exc_un:
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(model="c", messages=[ChatMessage(role="user", content="hi")]),
        )
    assert exc_un.value.status_code == 529
    assert exc_un.value.is_retryable is True

    # 400 Context Length Exceeded
    def handler_400(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "type": "error",
                "error": {
                    "type": "invalid_request_error",
                    "message": "prompt exceeds 200000 maximum tokens",
                },
            },
        )

    adapter = AnthropicAdapter(
        api_key="sk-ant-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_400)),
    )
    with pytest.raises(ContextLengthError):
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(model="c", messages=[ChatMessage(role="user", content="hi")]),
        )


@pytest.mark.anyio
async def test_anthropic_transport_timeout_and_network_error():
    """Verify transport-level timeout and connection failures map correctly."""

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Read timed out")

    adapter_timeout = AnthropicAdapter(
        api_key="sk-ant-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler)),
    )
    with pytest.raises(ProviderTimeoutError):
        await adapter_timeout.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(model="c", messages=[ChatMessage(role="user", content="hi")]),
        )

    def connect_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused")

    adapter_connect = AnthropicAdapter(
        api_key="sk-ant-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(connect_handler)),
    )
    with pytest.raises(ProviderUnavailableError):
        await adapter_connect.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(model="c", messages=[ChatMessage(role="user", content="hi")]),
        )


@pytest.mark.anyio
async def test_anthropic_client_lifecycle_and_secret_redaction():
    """Verify injected HTTP client is not closed on aclose() and secrets are not leaked in repr."""
    mock_client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"data": []}))
    )
    secret = "sk-ant-super-secret-key-12345"
    adapter = AnthropicAdapter(api_key=secret, http_client=mock_client, owns_http_client=False)

    assert secret not in repr(adapter)
    assert secret not in str(adapter)
    assert isinstance(adapter.default_auth, HeaderApiKeyAuth)
    assert secret not in repr(adapter.default_auth)

    await adapter.aclose()
    assert not mock_client.is_closed
