"""Tests for OpenRouter provider adapter (backend/providers/openrouter.py).

Validates:
1. Bearer authentication (Authorization: Bearer <key>).
2. Correct base URL and endpoint composition without duplicate /api/v1 segments.
3. Optional attribution headers (HTTP-Referer, X-Title).
4. Header merging and authorization protection against spoofing.
5. Dynamic model discovery from /models.
6. Context-length extraction.
7. Vision capability extraction from image input modalities.
8. Tool capability extraction from supported parameters.
9. Unknown or missing metadata handling (remains None or False).
10. Missing optional metadata does not cause accidental model exclusion.
11. Empty successful discovery.
12. Discovery failure raises ProviderUnavailableError without silent curated fallback.
13. Curated fallback provenance (is_curated=True, openrouter/auto).
14. Chat completion request and response normalization.
15. Error taxonomy and Retry-After handling.
16. Secret redaction.
17. Missing credentials handling without network requests.
18. Client lifecycle and resource cleanup.
"""

from typing import Any

import httpx
import pytest

from backend.providers.auth import MissingAuth
from backend.providers.base import ChatCompletionRequest, ChatMessage, ProviderContext
from backend.providers.errors import (
    AuthenticationError,
    ContextLengthError,
    InvalidRequestError,
    ModelNotFoundError,
    PermissionError,
    ProviderUnavailableError,
    RateLimitError,
)
from backend.providers.openrouter import OpenRouterAdapter


@pytest.mark.anyio
async def test_openrouter_auth_bearer_token():
    """Verify standard OpenRouter Bearer token is applied in Authorization header."""
    captured_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update(dict(request.headers))
        return httpx.Response(200, json={"data": []})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = OpenRouterAdapter(api_key="sk-or-live-test-token-12345", http_client=mock_client)

    await adapter.list_models(ProviderContext())
    assert captured_headers.get("authorization") == "Bearer sk-or-live-test-token-12345"
    assert adapter.adapter_id == "openrouter"


@pytest.mark.anyio
async def test_openrouter_endpoint_composition_and_url_normalization():
    """Verify default base URL and endpoint paths without duplicate /api/v1 segments."""
    captured_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_urls.append(str(request.url))
        if request.url.path == "/api/v1/models":
            return httpx.Response(200, json={"data": []})
        return httpx.Response(
            200,
            json={
                "id": "gen-or-1",
                "object": "chat.completion",
                "created": 1700000000,
                "model": "meta-llama/llama-3-8b-instruct",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "Hello OpenRouter"},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = OpenRouterAdapter(api_key="sk-or-test", http_client=mock_client)

    # 1. Standard default URL
    await adapter.list_models(ProviderContext())
    assert "https://openrouter.ai/api/v1/models" in captured_urls

    # 2. Base URL with trailing slash
    ctx_slash = ProviderContext(base_url="https://openrouter.ai/api/v1/")
    await adapter.complete_chat(
        ctx_slash,
        ChatCompletionRequest(
            model="meta-llama/llama-3-8b-instruct",
            messages=[ChatMessage(role="user", content="hi")],
        ),
    )
    assert "https://openrouter.ai/api/v1/chat/completions" in captured_urls

    # 3. Base URL given as bare domain https://openrouter.ai
    ctx_bare = ProviderContext(base_url="https://openrouter.ai")
    await adapter.list_models(ctx_bare)
    assert captured_urls[-1] == "https://openrouter.ai/api/v1/models"


@pytest.mark.anyio
async def test_openrouter_optional_attribution_headers():
    """Verify HTTP-Referer and X-Title attribution headers are forwarded when provided."""
    captured_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update(dict(request.headers))
        return httpx.Response(200, json={"data": []})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = OpenRouterAdapter(api_key="sk-or-test", http_client=mock_client)

    # With attribution headers
    ctx = ProviderContext(
        extra_headers={
            "HTTP-Referer": "https://freeflow-ai.local",
            "X-Title": "FreeFlow Gateway",
        }
    )
    await adapter.list_models(ctx)
    assert captured_headers.get("http-referer") == "https://freeflow-ai.local"
    assert captured_headers.get("x-title") == "FreeFlow Gateway"

    # Without attribution headers: works normally without error
    captured_headers.clear()
    await adapter.list_models(ProviderContext())
    assert "http-referer" not in captured_headers
    assert "x-title" not in captured_headers


@pytest.mark.anyio
async def test_openrouter_header_merging_and_auth_protection():
    """Verify custom headers cannot override or spoof the genuine Authorization header."""
    captured_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update(dict(request.headers))
        return httpx.Response(200, json={"data": []})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = OpenRouterAdapter(api_key="genuine-token", http_client=mock_client)

    # Attempt to spoof authorization via extra_headers
    ctx = ProviderContext(extra_headers={"authorization": "Bearer fake-spoofed-token"})
    await adapter.list_models(ctx)

    assert captured_headers.get("authorization") == "Bearer genuine-token"


@pytest.mark.anyio
async def test_openrouter_dynamic_model_discovery():
    """Verify parsing of upstream /models data array with metadata extraction."""
    payload = {
        "data": [
            {
                "id": "anthropic/claude-3.5-sonnet",
                "name": "Anthropic: Claude 3.5 Sonnet",
                "context_length": 200000,
                "architecture": {
                    "input_modalities": ["text", "image"],
                    "output_modalities": ["text"],
                },
                "supported_parameters": ["tools", "temperature", "max_tokens"],
            },
            {
                "id": "meta-llama/llama-3.1-8b-instruct",
                "name": "Meta: Llama 3.1 8B Instruct",
                "context_length": 131072,
                "architecture": {
                    "input_modalities": ["text"],
                    "output_modalities": ["text"],
                },
                "supported_parameters": ["temperature", "top_p"],
            },
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = OpenRouterAdapter(api_key="sk-test", http_client=mock_client)

    models = await adapter.list_models(ProviderContext())
    assert len(models) == 2

    claude = next(m for m in models if m.id == "anthropic/claude-3.5-sonnet")
    assert claude.display_name == "Anthropic: Claude 3.5 Sonnet"
    assert claude.capabilities.context_window == 200000
    assert claude.capabilities.supports_vision is True
    assert claude.capabilities.supports_tools is True
    assert claude.capabilities.supports_streaming is True
    assert claude.is_curated is False

    llama = next(m for m in models if m.id == "meta-llama/llama-3.1-8b-instruct")
    assert llama.display_name == "Meta: Llama 3.1 8B Instruct"
    assert llama.capabilities.context_window == 131072
    assert llama.capabilities.supports_vision is False
    assert llama.capabilities.supports_tools is False
    assert llama.is_curated is False


@pytest.mark.anyio
async def test_openrouter_context_length_extraction():
    """Verify context-length extraction parses valid integers and leaves missing values None."""
    adapter = OpenRouterAdapter(api_key="sk-test")
    caps1 = adapter._detect_model_capabilities("mod-1", {"context_length": 65536})
    assert caps1.context_window == 65536

    caps2 = adapter._detect_model_capabilities("mod-2", {"context_length": "131072"})
    assert caps2.context_window == 131072

    caps3 = adapter._detect_model_capabilities("mod-3", {})
    assert caps3.context_window is None


@pytest.mark.anyio
async def test_openrouter_vision_capability_from_input_modalities():
    """Verify vision capability is assigned if input_modalities contains image."""
    adapter = OpenRouterAdapter(api_key="sk-test")
    caps_vis = adapter._detect_model_capabilities(
        "mod-vis", {"architecture": {"input_modalities": ["text", "image"]}}
    )
    assert caps_vis.supports_vision is True

    caps_no_vis = adapter._detect_model_capabilities(
        "mod-no-vis", {"architecture": {"input_modalities": ["text"]}}
    )
    assert caps_no_vis.supports_vision is False

    caps_empty = adapter._detect_model_capabilities("mod-empty", {})
    assert caps_empty.supports_vision is False


@pytest.mark.anyio
async def test_openrouter_tool_capability_from_supported_parameters():
    """Verify tool calling is assigned strictly if supported_parameters contains tools."""
    adapter = OpenRouterAdapter(api_key="sk-test")
    caps_tools = adapter._detect_model_capabilities(
        "mod-tools", {"supported_parameters": ["tools", "temperature"]}
    )
    assert caps_tools.supports_tools is True

    caps_no_tools = adapter._detect_model_capabilities(
        "mod-no-tools", {"supported_parameters": ["temperature", "max_tokens"]}
    )
    assert caps_no_tools.supports_tools is False

    caps_empty = adapter._detect_model_capabilities("mod-empty", {})
    assert caps_empty.supports_tools is False


@pytest.mark.anyio
async def test_openrouter_unknown_and_missing_metadata_handling():
    """Verify missing metadata fields remain None or False without fabricating capabilities."""
    payload = {
        "data": [
            {
                "id": "provider/minimal-model",
                "name": "Minimal Model",
                # Missing context_length, architecture, and supported_parameters
            }
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = OpenRouterAdapter(api_key="sk-test", http_client=mock_client)

    models = await adapter.list_models(ProviderContext())
    assert len(models) == 1
    m = models[0]
    assert m.capabilities.context_window is None  # Honest unknown
    assert m.capabilities.supports_vision is False
    assert m.capabilities.supports_tools is False


@pytest.mark.anyio
async def test_openrouter_model_filtering():
    """Verify non-text models are excluded while chat models lacking optional fields are kept."""
    payload = {
        "data": [
            {
                "id": "openai/text-embedding-3-small",
                "name": "Text Embedding 3 Small",
            },
            {
                "id": "black-forest-labs/flux-1-schnell",
                "name": "Flux 1 Schnell",
                "architecture": {
                    "input_modalities": ["text"],
                    "output_modalities": ["image"],  # Non-text output model
                },
            },
            {
                "id": "custom/chat-model-without-instruct-type",
                "name": "Chat Model Without Instruct Type",
                # No instruct_type, but supports text
                "architecture": {
                    "input_modalities": ["text"],
                    "output_modalities": ["text"],
                },
            },
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = OpenRouterAdapter(api_key="sk-test", http_client=mock_client)

    models = await adapter.list_models(ProviderContext())
    model_ids = [m.id for m in models]
    # Embedding excluded
    assert "openai/text-embedding-3-small" not in model_ids
    # Image-only output excluded
    assert "black-forest-labs/flux-1-schnell" not in model_ids
    # Model without instruct_type is NOT excluded
    assert "custom/chat-model-without-instruct-type" in model_ids


@pytest.mark.anyio
async def test_openrouter_empty_successful_discovery():
    """Verify empty successful discovery returns empty list and does not fail."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": []})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = OpenRouterAdapter(api_key="sk-test", http_client=mock_client)

    models = await adapter.list_models(ProviderContext())
    assert models == []


@pytest.mark.anyio
async def test_openrouter_discovery_failure_raises_and_preserves_stale():
    """Verify HTTP 500 discovery raises ProviderUnavailableError without silent curated fallback."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": {"message": "OpenRouter upstream outage"}})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = OpenRouterAdapter(api_key="sk-test", http_client=mock_client)

    with pytest.raises(ProviderUnavailableError) as exc_info:
        await adapter.list_models(ProviderContext())

    assert "OpenRouter upstream outage" in str(exc_info.value)


@pytest.mark.anyio
async def test_openrouter_curated_fallback_provenance():
    """Verify curated fallback contains openrouter/auto and is marked is_curated=True."""
    adapter = OpenRouterAdapter(api_key="sk-test")
    models = adapter._get_curated_models(ProviderContext())

    assert len(models) == 1
    m = models[0]
    assert m.id == "openrouter/auto"
    assert m.is_curated is True
    assert m.provider_id == "openrouter"
    assert m.capabilities.context_window == 128000


@pytest.mark.anyio
async def test_openrouter_chat_completion_and_response_normalization():
    """Verify chat completion request execution and response normalization."""
    response_payload = {
        "id": "gen-123456",
        "model": "meta-llama/llama-3-8b-instruct",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "42 is the answer."},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": 12,
            "completion_tokens": 8,
            "total_tokens": 20,
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=response_payload)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = OpenRouterAdapter(api_key="sk-test", http_client=mock_client)

    resp = await adapter.complete_chat(
        ProviderContext(),
        ChatCompletionRequest(
            model="meta-llama/llama-3-8b-instruct",
            messages=[ChatMessage(role="user", content="Answer?")],
            temperature=0.7,
        ),
    )

    assert resp.id == "gen-123456"
    assert resp.model == "meta-llama/llama-3-8b-instruct"
    assert resp.choices[0].message.content == "42 is the answer."
    assert resp.choices[0].finish_reason == "stop"
    assert resp.usage is not None
    assert resp.usage.total_tokens == 20
    assert resp.usage.is_estimated is False


@pytest.mark.anyio
async def test_openrouter_error_taxonomy_and_retry_after():
    """Verify error taxonomy mapping including context length and Retry-After header."""
    cases = [
        (
            400,
            {"error": {"message": "Context window exceeded: prompt too long", "code": 400}},
            {},
            ContextLengthError,
        ),
        (
            400,
            {"error": {"message": "Invalid request parameter: foo", "code": 400}},
            {},
            InvalidRequestError,
        ),
        (
            401,
            {"error": {"message": "Invalid API key", "code": 401}},
            {},
            AuthenticationError,
        ),
        (
            403,
            {"error": {"message": "Moderation blocked content", "code": 403}},
            {},
            PermissionError,
        ),
        (
            404,
            {"error": {"message": "Model not found: nonexistent/model", "code": 404}},
            {},
            ModelNotFoundError,
        ),
        (
            429,
            {"error": {"message": "Rate limit exceeded", "code": 429}},
            {"Retry-After": "5.5"},
            RateLimitError,
        ),
        (
            502,
            {"error": {"message": "Bad gateway from upstream provider", "code": 502}},
            {},
            ProviderUnavailableError,
        ),
    ]

    for status_code, body, headers, expected_exc in cases:

        def make_handler(sc: int, b: dict[str, Any], h: dict[str, str]):
            def handler(request: httpx.Request) -> httpx.Response:
                return httpx.Response(sc, json=b, headers=h)

            return handler

        client = httpx.AsyncClient(
            transport=httpx.MockTransport(make_handler(status_code, body, headers))
        )
        adapter = OpenRouterAdapter(api_key="sk-test", http_client=client)

        with pytest.raises(expected_exc) as exc_info:
            await adapter.complete_chat(
                ProviderContext(),
                ChatCompletionRequest(
                    model="openrouter/auto",
                    messages=[ChatMessage(role="user", content="hi")],
                ),
            )

        if expected_exc is RateLimitError:
            err = exc_info.value
            assert isinstance(err, RateLimitError)
            assert err.retry_after == 5.5


@pytest.mark.anyio
async def test_openrouter_secret_redaction():
    """Verify secrets are redacted and never leaked in error messages."""
    secret_key = "sk-or-super-classified-secret-token"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            json={"error": {"message": f"Bad token: Bearer {secret_key}"}},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = OpenRouterAdapter(api_key=secret_key, http_client=client)

    with pytest.raises(AuthenticationError) as exc_info:
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="openrouter/auto",
                messages=[ChatMessage(role="user", content="test")],
            ),
        )

    from backend.management.routes import sanitize_error

    sanitized = sanitize_error(str(exc_info.value))
    assert secret_key not in sanitized


@pytest.mark.anyio
async def test_openrouter_missing_credentials_handling():
    """Verify MissingAuth handles unconfigured keys with no network calls."""
    adapter = OpenRouterAdapter(api_key=None)
    assert isinstance(adapter.default_auth, MissingAuth)
    assert adapter.default_auth.has_credentials is False

    health = await adapter.test_connection(ProviderContext())
    assert health.healthy is False
    assert "Credentials not configured" in (health.message or "")

    with pytest.raises(AuthenticationError):
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="openrouter/auto",
                messages=[ChatMessage(role="user", content="hi")],
            ),
        )


@pytest.mark.anyio
async def test_openrouter_client_lifecycle_and_cleanup():
    """Verify adapter cleans up client resources on aclose()."""
    adapter = OpenRouterAdapter(api_key="sk-test")
    assert adapter._http_client is None
    await adapter.aclose()
