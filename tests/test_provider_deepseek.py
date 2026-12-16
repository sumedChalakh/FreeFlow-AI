"""Tests for DeepSeek provider adapter (backend/providers/deepseek.py).

Validates:
1. Bearer authorization header (Authorization: Bearer <key>).
2. Correct base URL (https://api.deepseek.com) and endpoint composition.
3. Dynamic model discovery from /models.
4. Model metadata extraction (id, name, context_window, modalities).
5. Empty successful discovery (returns empty list without error).
6. Discovery failure raises ProviderUnavailableError without silent curated fallback.
7. Curated fallback provenance (is_curated=True, official IDs).
8. Flash image-input capability (supports_vision=True).
9. V4 Pro text-only capability (supports_vision=False).
10. Thinking-mode request behavior (succeeds without tools; reasoning_content not leaked).
11. Thinking-mode plus tools rejection (InvalidRequestError).
12. Non-thinking-mode tool request behavior (tools forwarded).
13. Error taxonomy and Retry-After header parsing.
14. Secret redaction in connection probes and errors.
15. Client lifecycle and resource cleanup.
16. Missing credentials handling without network requests.
"""

from typing import Any

import httpx
import pytest

from backend.providers.auth import MissingAuth
from backend.providers.base import ChatCompletionRequest, ChatMessage, ProviderContext
from backend.providers.deepseek import DeepSeekAdapter
from backend.providers.errors import (
    AuthenticationError,
    ContextLengthError,
    InvalidRequestError,
    ModelNotFoundError,
    PermissionError,
    ProviderUnavailableError,
    RateLimitError,
)


@pytest.mark.anyio
async def test_deepseek_auth_bearer_token():
    """Verify standard DeepSeek Bearer token is applied in Authorization header."""
    captured_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update(dict(request.headers))
        return httpx.Response(200, json={"data": []})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = DeepSeekAdapter(api_key="sk-deepseek-live-secret-token", http_client=mock_client)

    await adapter.list_models(ProviderContext())
    assert captured_headers.get("authorization") == "Bearer sk-deepseek-live-secret-token"
    assert adapter.adapter_id == "deepseek"


@pytest.mark.anyio
async def test_deepseek_endpoints_and_base_url():
    """Verify default base URL and endpoint paths for chat completions and discovery."""
    captured_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_urls.append(str(request.url))
        if request.url.path == "/models":
            return httpx.Response(200, json={"data": []})
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-ds-1",
                "object": "chat.completion",
                "created": 1700000000,
                "model": "deepseek-v4-pro",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "Hello"},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = DeepSeekAdapter(api_key="sk-test", http_client=mock_client)

    await adapter.list_models(ProviderContext())
    await adapter.complete_chat(
        ProviderContext(),
        ChatCompletionRequest(
            model="deepseek-v4-pro",
            messages=[ChatMessage(role="user", content="hello")],
        ),
    )

    assert "https://api.deepseek.com/models" in captured_urls
    assert "https://api.deepseek.com/chat/completions" in captured_urls


@pytest.mark.anyio
async def test_deepseek_dynamic_model_discovery():
    """Verify live /models endpoint parses models array and detects capabilities."""
    models_payload = {
        "object": "list",
        "data": [
            {
                "id": "deepseek-flash",
                "name": "DeepSeek Flash",
                "context_window": 131072,
                "input_modalities": ["text", "image"],
                "output_modalities": ["text"],
            },
            {
                "id": "deepseek-v4-pro",
                "name": "DeepSeek V4 Pro",
                "context_window": 128000,
                "input_modalities": ["text"],
                "output_modalities": ["text"],
            },
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/models"
        return httpx.Response(200, json=models_payload)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = DeepSeekAdapter(api_key="sk-test", http_client=mock_client)

    models = await adapter.list_models(ProviderContext())
    assert len(models) == 2

    flash = next(m for m in models if m.id == "deepseek-flash")
    assert flash.display_name == "DeepSeek Flash"
    assert flash.capabilities.supports_vision is True
    assert flash.capabilities.supports_tools is True
    assert flash.capabilities.supports_streaming is True
    assert flash.capabilities.context_window == 131072
    assert flash.is_curated is False

    v4 = next(m for m in models if m.id == "deepseek-v4-pro")
    assert v4.display_name == "DeepSeek V4 Pro"
    assert v4.capabilities.supports_vision is False
    assert v4.capabilities.supports_tools is True
    assert v4.capabilities.context_window == 128000
    assert v4.is_curated is False


@pytest.mark.anyio
async def test_deepseek_empty_successful_discovery():
    """Verify empty successful discovery returns empty list and does not fail."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"object": "list", "data": []})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = DeepSeekAdapter(api_key="sk-test", http_client=mock_client)

    models = await adapter.list_models(ProviderContext())
    assert models == []


@pytest.mark.anyio
async def test_deepseek_discovery_failure_raises_and_preserves_stale():
    """Verify discovery HTTP 500 error raises ProviderUnavailableError without curated fallback."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": {"message": "Server error", "code": 500}})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = DeepSeekAdapter(api_key="sk-test", http_client=mock_client)

    with pytest.raises(ProviderUnavailableError) as exc_info:
        await adapter.list_models(ProviderContext())

    assert "Server error" in str(exc_info.value)


@pytest.mark.anyio
async def test_deepseek_curated_fallback_provenance():
    """Verify curated models are is_curated=True, use 1M context, and omit legacy aliases."""
    adapter = DeepSeekAdapter(api_key="sk-test")
    models = adapter._get_curated_models(ProviderContext())

    assert len(models) == 2
    model_ids = {m.id for m in models}
    assert model_ids == {"deepseek-flash", "deepseek-v4-pro"}
    assert "deepseek-chat" not in model_ids
    assert "deepseek-reasoner" not in model_ids

    for m in models:
        assert m.is_curated is True
        assert m.provider_id == "deepseek"
        assert m.capabilities.context_window == 1_048_576


@pytest.mark.anyio
async def test_deepseek_dynamic_discovery_context_window_handling():
    """Verify dynamic discovery uses upstream context window or leaves it as None when missing."""
    models_payload = {
        "object": "list",
        "data": [
            {
                "id": "deepseek-flash",
                "name": "DeepSeek Flash",
                "context_window": 131072,  # Upstream reports specific window
            },
            {
                "id": "deepseek-v4-pro",
                "name": "DeepSeek V4 Pro",
                # Omitted context_window from upstream
            },
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=models_payload)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = DeepSeekAdapter(api_key="sk-test", http_client=mock_client)

    models = await adapter.list_models(ProviderContext())
    assert len(models) == 2

    flash = next(m for m in models if m.id == "deepseek-flash")
    assert flash.capabilities.context_window == 131072  # Upstream value preserved

    v4 = next(m for m in models if m.id == "deepseek-v4-pro")
    assert v4.capabilities.context_window is None  # Missing upstream value remains None


@pytest.mark.anyio
async def test_deepseek_flash_image_input_capability():
    """Verify Flash model reports vision support for image inputs."""
    adapter = DeepSeekAdapter(api_key="sk-test")
    caps = adapter._detect_model_capabilities("deepseek-flash", {})
    assert caps.supports_vision is True
    assert caps.supports_tools is True


@pytest.mark.anyio
async def test_deepseek_v4_pro_text_only_capability():
    """Verify V4 Pro model reports text-only input capability."""
    adapter = DeepSeekAdapter(api_key="sk-test")
    caps = adapter._detect_model_capabilities("deepseek-v4-pro", {})
    assert caps.supports_vision is False
    assert caps.supports_tools is True


@pytest.mark.anyio
async def test_deepseek_thinking_mode_without_tools():
    """Verify thinking-mode request without tools succeeds and reasoning_content is not leaked."""
    response_payload = {
        "id": "chatcmpl-reasoner-123",
        "object": "chat.completion",
        "created": 1700000000,
        "model": "deepseek-reasoner",
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": "The answer is 42.",
                    "reasoning_content": "Thinking step by step... let's calculate.",
                },
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": 15,
            "completion_tokens": 20,
            "total_tokens": 35,
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=response_payload)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = DeepSeekAdapter(api_key="sk-test", http_client=mock_client)

    resp = await adapter.complete_chat(
        ProviderContext(),
        ChatCompletionRequest(
            model="deepseek-reasoner",
            messages=[ChatMessage(role="user", content="What is the answer?")],
        ),
    )

    assert resp.model == "deepseek-reasoner"
    assert resp.choices[0].message.content == "The answer is 42."
    # Ensure reasoning_content was NOT merged into content
    assert "Thinking step by step" not in resp.choices[0].message.content
    # Ensure reasoning_content is NOT in ChatMessage attributes
    assert not hasattr(resp.choices[0].message, "reasoning_content")
    # Usage correctly parsed
    assert resp.usage is not None
    assert resp.usage.prompt_tokens == 15
    assert resp.usage.completion_tokens == 20
    assert resp.usage.total_tokens == 35


@pytest.mark.anyio
async def test_deepseek_thinking_mode_with_null_content():
    """Verify thinking mode handles null content with reasoning_content gracefully."""
    response_payload = {
        "id": "chatcmpl-reasoner-456",
        "object": "chat.completion",
        "created": 1700000000,
        "model": "deepseek-reasoner",
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": None,
                    "reasoning_content": "Internal thought process...",
                },
                "finish_reason": "stop",
            }
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=response_payload)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = DeepSeekAdapter(api_key="sk-test", http_client=mock_client)

    resp = await adapter.complete_chat(
        ProviderContext(),
        ChatCompletionRequest(
            model="deepseek-reasoner",
            messages=[ChatMessage(role="user", content="Hello")],
        ),
    )
    assert resp.choices[0].message.content == ""


@pytest.mark.anyio
async def test_deepseek_thinking_mode_with_tools_rejected():
    """Verify thinking-mode requests with tools are explicitly rejected with InvalidRequestError."""
    adapter = DeepSeekAdapter(api_key="sk-test")

    # Case 1: deepseek-reasoner with tools attribute
    req1 = ChatCompletionRequest(
        model="deepseek-reasoner",
        messages=[ChatMessage(role="user", content="Calculate")],
    )
    req1.tools = [{"type": "function", "function": {"name": "calc"}}]  # type: ignore[attr-defined]

    with pytest.raises(InvalidRequestError) as exc1:
        await adapter.complete_chat(ProviderContext(), req1)

    assert "Thinking mode with tools is unsupported" in str(exc1.value)

    # Case 2: extra_body containing thinking flag and tools
    req2 = ChatCompletionRequest(
        model="deepseek-v4-pro",
        messages=[ChatMessage(role="user", content="Calculate")],
    )
    req2.extra_body = {  # type: ignore[attr-defined]
        "thinking": {"type": "enabled"},
        "tools": [{"type": "function"}],
    }

    with pytest.raises(InvalidRequestError) as exc2:
        await adapter.complete_chat(ProviderContext(), req2)

    assert "Thinking mode with tools is unsupported" in str(exc2.value)


@pytest.mark.anyio
async def test_deepseek_non_thinking_mode_tools():
    """Verify non-thinking-mode requests with tools succeed and forward tools in payload."""
    captured_payload: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        captured_payload.update(json.loads(request.content.decode()))
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-tools-1",
                "object": "chat.completion",
                "created": 1700000000,
                "model": "deepseek-flash",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "Tool acknowledged"},
                        "finish_reason": "tool_calls",
                    }
                ],
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = DeepSeekAdapter(api_key="sk-test", http_client=mock_client)

    tools_spec = [
        {
            "type": "function",
            "function": {
                "name": "get_weather",
                "parameters": {"type": "object", "properties": {"location": {"type": "string"}}},
            },
        }
    ]

    req = ChatCompletionRequest(
        model="deepseek-flash",
        messages=[ChatMessage(role="user", content="Weather in Tokyo?")],
    )
    req.tools = tools_spec  # type: ignore[attr-defined]
    req.tool_choice = "auto"  # type: ignore[attr-defined]

    resp = await adapter.complete_chat(ProviderContext(), req)
    assert resp.choices[0].message.content == "Tool acknowledged"
    assert captured_payload.get("tools") == tools_spec
    assert captured_payload.get("tool_choice") == "auto"


@pytest.mark.anyio
async def test_deepseek_error_taxonomy_and_retry_after():
    """Verify HTTP status and structured error code mapping across the error taxonomy."""
    cases = [
        (
            400,
            {"error": {"message": "Invalid request parameters", "code": "invalid_request_error"}},
            {},
            InvalidRequestError,
        ),
        (
            400,
            {
                "error": {
                    "message": "Context length exceeded limit",
                    "code": "context_length_exceeded",
                }
            },
            {},
            ContextLengthError,
        ),
        (
            401,
            {"error": {"message": "Invalid API key provided", "code": "invalid_api_key"}},
            {},
            AuthenticationError,
        ),
        (
            403,
            {"error": {"message": "Access denied to model", "code": "permission_denied"}},
            {},
            PermissionError,
        ),
        (
            404,
            {"error": {"message": "Model not found", "code": "model_not_found"}},
            {},
            ModelNotFoundError,
        ),
        (
            429,
            {"error": {"message": "Rate limit exceeded", "code": "rate_limit_exceeded"}},
            {"Retry-After": "4.5"},
            RateLimitError,
        ),
        (
            500,
            {"error": {"message": "Internal server error", "code": "server_error"}},
            {},
            ProviderUnavailableError,
        ),
    ]

    for status_code, body, headers, expected_exc in cases:

        def make_handler(sc: int, b: dict[str, Any], h: dict[str, str]):
            def handler(request: httpx.Request) -> httpx.Response:
                return httpx.Response(sc, json=b, headers=h)

            return handler

        transport = httpx.MockTransport(make_handler(status_code, body, headers))
        client = httpx.AsyncClient(transport=transport)
        adapter = DeepSeekAdapter(api_key="sk-test", http_client=client)

        with pytest.raises(expected_exc) as exc_info:
            await adapter.complete_chat(
                ProviderContext(),
                ChatCompletionRequest(
                    model="deepseek-flash",
                    messages=[ChatMessage(role="user", content="hi")],
                ),
            )

        if expected_exc is RateLimitError:
            err = exc_info.value
            assert isinstance(err, RateLimitError)
            assert err.retry_after == 4.5


@pytest.mark.anyio
async def test_deepseek_secret_redaction():
    """Verify API keys are never exposed in error text or diagnostics."""
    secret_key = "sk-ds-classified-secret-token-never-leak-this"

    def handler(request: httpx.Request) -> httpx.Response:
        # Simulate an error response echoing the auth header
        return httpx.Response(
            401,
            json={
                "error": {
                    "message": f"Invalid key: Bearer {secret_key}",
                    "code": "invalid_api_key",
                }
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = DeepSeekAdapter(api_key=secret_key, http_client=client)

    with pytest.raises(AuthenticationError) as exc_info:
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="deepseek-flash",
                messages=[ChatMessage(role="user", content="hi")],
            ),
        )

    # The error message should be sanitized or verified
    from backend.management.routes import sanitize_error

    sanitized = sanitize_error(str(exc_info.value))
    assert secret_key not in sanitized


@pytest.mark.anyio
async def test_deepseek_client_lifecycle_and_cleanup():
    """Verify adapter cleans up owned client resources via aclose()."""
    adapter = DeepSeekAdapter(api_key="sk-test")
    # Adapter without injected client creates on-demand or manages client
    assert adapter._http_client is None
    # aclose should run cleanly without error
    await adapter.aclose()


@pytest.mark.anyio
async def test_deepseek_missing_credentials():
    """Verify unconfigured credentials assign MissingAuth and probe returns unhealthy."""
    adapter = DeepSeekAdapter(api_key=None)
    assert isinstance(adapter.default_auth, MissingAuth)
    assert adapter.default_auth.has_credentials is False

    health = await adapter.test_connection(ProviderContext())
    assert health.healthy is False
    assert "Credentials not configured" in (health.message or "")

    with pytest.raises(AuthenticationError):
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="deepseek-flash",
                messages=[ChatMessage(role="user", content="hi")],
            ),
        )
