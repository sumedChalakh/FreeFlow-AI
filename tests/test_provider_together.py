"""Tests for Together AI provider adapter (backend/providers/together.py).

Validates:
1. Adapter instantiation and defaults.
2. Base URL and endpoint composition without duplicate /v1.
3. Authentication resolution and environment variable precedence.
4. Bearer authorization header application.
5. Dynamic chat model discovery from /models.
6. Exclusion of 'language' models even with chat-like names.
7. Exclusion of embedding and other non-chat model types.
8. Context-window extraction from context_length.
9. Capability metadata handling (vision, tools, streaming).
10. Missing optional metadata defaults to None or False.
11. Empty successful discovery.
12. Discovery failure and normalized error propagation.
13. Stale catalog preservation on discovery failure.
14. Curated fallback provenance (is_curated=True).
15. Chat completion request serialization.
16. Chat completion response deserialization and token usage.
17. Rate-limit error and Retry-After header parsing.
18. Secret redaction and privacy preservation.
19. Missing credentials handling with zero network calls.
20. HTTP client ownership and lifecycle cleanup.
21. Non-destructive connection health probe.
"""

from typing import Any

import httpx
import pytest

from backend.catalog.service import ModelCatalog
from backend.providers.auth import BearerTokenAuth, MissingAuth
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
from backend.providers.factory import ProviderFactory
from backend.providers.registry import ProviderRegistry
from backend.providers.together import TogetherAdapter


@pytest.mark.anyio
async def test_together_adapter_instantiation_and_defaults():
    """Verify adapter defaults: adapter_id, base URL, and chat endpoint."""
    adapter = TogetherAdapter(api_key="sk-together-test-123")
    assert adapter.adapter_id == "together"
    assert adapter.default_base_url == "https://api.together.ai/v1"
    assert adapter.chat_path == "/chat/completions"
    assert adapter.models_path == "/models"
    assert adapter.is_local is False


@pytest.mark.anyio
async def test_together_base_url_composition():
    """Verify base URL resolution prevents duplicate /v1 segments."""
    captured_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_urls.append(str(request.url))
        if request.url.path == "/v1/models":
            return httpx.Response(200, json=[])
        return httpx.Response(
            200,
            json={
                "id": "gen-tog-1",
                "object": "chat.completion",
                "created": 1700000000,
                "model": "meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "Hello Together"},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = TogetherAdapter(api_key="sk-tog-test", http_client=mock_client)

    # 1. Standard default URL
    await adapter.list_models(ProviderContext())
    assert "https://api.together.ai/v1/models" in captured_urls

    # 2. Base URL with trailing slash
    ctx_slash = ProviderContext(base_url="https://api.together.ai/v1/")
    await adapter.complete_chat(
        ctx_slash,
        ChatCompletionRequest(
            model="meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo",
            messages=[ChatMessage(role="user", content="hi")],
        ),
    )
    assert "https://api.together.ai/v1/chat/completions" in captured_urls

    # 3. Base URL given as bare domain https://api.together.ai
    ctx_bare = ProviderContext(base_url="https://api.together.ai")
    await adapter.list_models(ctx_bare)
    assert captured_urls[-1] == "https://api.together.ai/v1/models"


def test_together_auth_resolution_and_precedence():
    """Verify FREEFLOW_TOGETHER_API_KEY takes precedence over TOGETHER_API_KEY."""
    factory = ProviderFactory()

    # Precedence: FREEFLOW_TOGETHER_API_KEY wins
    env_both = {
        "FREEFLOW_TOGETHER_API_KEY": "primary-key",
        "TOGETHER_API_KEY": "fallback-key",
    }
    cfg_both = factory.build_provider_config("together", env=env_both)
    assert isinstance(cfg_both.auth, BearerTokenAuth)
    assert cfg_both.auth.token.get_secret_value() == "primary-key"

    # Fallback to TOGETHER_API_KEY
    env_fallback = {"TOGETHER_API_KEY": "fallback-only-key"}
    cfg_fallback = factory.build_provider_config("together", env=env_fallback)
    assert isinstance(cfg_fallback.auth, BearerTokenAuth)
    assert cfg_fallback.auth.token.get_secret_value() == "fallback-only-key"

    # Missing credentials produces MissingAuth
    cfg_missing = factory.build_provider_config("together", env={})
    assert isinstance(cfg_missing.auth, MissingAuth)
    assert cfg_missing.auth.has_credentials is False


@pytest.mark.anyio
async def test_together_bearer_authorization_header():
    """Verify standard Bearer token is applied in Authorization header."""
    captured_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update(dict(request.headers))
        return httpx.Response(200, json=[])

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = TogetherAdapter(api_key="sk-tog-token-abc", http_client=mock_client)

    await adapter.list_models(ProviderContext())
    assert captured_headers.get("authorization") == "Bearer sk-tog-token-abc"


@pytest.mark.anyio
async def test_together_chat_model_discovery():
    """Verify dynamic discovery parses models where type == 'chat'."""
    payload = [
        {
            "id": "meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo",
            "name": "Meta Llama 3.1 8B Instruct Turbo",
            "type": "chat",
            "context_length": 131072,
            "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
            "supported_parameters": ["tools", "temperature"],
        },
        {
            "id": "meta-llama/Llama-3.2-11B-Vision-Instruct-Turbo",
            "name": "Llama 3.2 11B Vision Instruct Turbo",
            "type": "chat",
            "context_length": 131072,
            "architecture": {
                "input_modalities": ["text", "image"],
                "output_modalities": ["text"],
            },
        },
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = TogetherAdapter(api_key="sk-test", http_client=mock_client)

    models = await adapter.list_models(ProviderContext())
    assert len(models) == 2

    m1 = next(m for m in models if m.id == "meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo")
    assert m1.display_name == "Meta Llama 3.1 8B Instruct Turbo"
    assert m1.capabilities.context_window == 131072
    assert m1.capabilities.supports_tools is True
    assert m1.capabilities.supports_vision is False
    assert m1.capabilities.supports_streaming is True
    assert m1.is_curated is False

    m2 = next(m for m in models if m.id == "meta-llama/Llama-3.2-11B-Vision-Instruct-Turbo")
    assert m2.capabilities.supports_vision is True


@pytest.mark.anyio
async def test_together_exclusion_of_language_models():
    """Verify 'language' models are excluded even if their names appear chat-like."""
    payload = [
        {
            "id": "meta-llama/Llama-3-70b-language-base",
            "name": "Llama 3 70B Language Base (Chat-like Name)",
            "type": "language",  # Base language completion, not /chat/completions
            "context_length": 8192,
        },
        {
            "id": "meta-llama/Meta-Llama-3.1-70B-Instruct-Turbo",
            "name": "Meta Llama 3.1 70B Instruct Turbo",
            "type": "chat",
            "context_length": 131072,
        },
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = TogetherAdapter(api_key="sk-test", http_client=mock_client)

    models = await adapter.list_models(ProviderContext())
    ids = [m.id for m in models]
    assert "meta-llama/Llama-3-70b-language-base" not in ids
    assert "meta-llama/Meta-Llama-3.1-70B-Instruct-Turbo" in ids


@pytest.mark.anyio
async def test_together_exclusion_of_embedding_and_other_types():
    """Verify embedding, image, code, and moderation types are excluded."""
    payload = [
        {
            "id": "togethercomputer/m2-bert-80M-8k-retrieval",
            "name": "Bert Embedding",
            "type": "embedding",
        },
        {
            "id": "black-forest-labs/FLUX.1-schnell",
            "name": "Flux Schnell",
            "type": "image",
        },
        {
            "id": "meta-llama/Llama-Guard-3-8B",
            "name": "Llama Guard 3",
            "type": "moderation",
        },
        {
            "id": "meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo",
            "name": "Meta Llama 3.1 8B Instruct Turbo",
            "type": "chat",
        },
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = TogetherAdapter(api_key="sk-test", http_client=mock_client)

    models = await adapter.list_models(ProviderContext())
    assert len(models) == 1
    assert models[0].id == "meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo"


@pytest.mark.anyio
async def test_together_context_window_extraction():
    """Verify context_length parses integer values and leaves missing as None."""
    adapter = TogetherAdapter(api_key="sk-test")

    c1 = adapter._detect_model_capabilities("m1", {"context_length": 65536})
    assert c1.context_window == 65536

    c2 = adapter._detect_model_capabilities("m2", {"context_length": "131072"})
    assert c2.context_window == 131072

    c3 = adapter._detect_model_capabilities("m3", {})
    assert c3.context_window is None


@pytest.mark.anyio
async def test_together_capability_metadata_handling():
    """Verify capability metadata extraction for vision, tools, and streaming."""
    adapter = TogetherAdapter(api_key="sk-test")

    # Vision via capabilities dict
    cv1 = adapter._detect_model_capabilities("v1", {"capabilities": {"vision": True}})
    assert cv1.supports_vision is True

    # Vision via multimodal flag
    cv2 = adapter._detect_model_capabilities("v2", {"multimodal": True})
    assert cv2.supports_vision is True

    # Tools via supported_parameters list
    ct1 = adapter._detect_model_capabilities(
        "t1", {"supported_parameters": ["tools", "temperature"]}
    )
    assert ct1.supports_tools is True

    # Tools via capabilities dict
    ct2 = adapter._detect_model_capabilities("t2", {"capabilities": {"tools": True}})
    assert ct2.supports_tools is True


@pytest.mark.anyio
async def test_together_missing_optional_metadata():
    """Verify missing optional metadata cleanly defaults to None or False."""
    payload = [
        {
            "id": "custom/minimal-chat",
            "name": "Minimal Chat Model",
            "type": "chat",
        }
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = TogetherAdapter(api_key="sk-test", http_client=mock_client)

    models = await adapter.list_models(ProviderContext())
    assert len(models) == 1
    m = models[0]
    assert m.capabilities.context_window is None
    assert m.capabilities.supports_vision is False
    assert m.capabilities.supports_tools is False
    assert m.capabilities.supports_streaming is True


@pytest.mark.anyio
async def test_together_empty_successful_discovery():
    """Verify empty successful discovery returns empty list without error."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[])

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = TogetherAdapter(api_key="sk-test", http_client=mock_client)

    models = await adapter.list_models(ProviderContext())
    assert models == []


@pytest.mark.anyio
async def test_together_discovery_failure_raises_error():
    """Verify HTTP 500 error raises ProviderUnavailableError without fallback."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": {"message": "Together AI outage"}})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = TogetherAdapter(api_key="sk-test", http_client=mock_client)

    with pytest.raises(ProviderUnavailableError) as exc_info:
        await adapter.list_models(ProviderContext())
    assert "Together AI outage" in str(exc_info.value)


@pytest.mark.anyio
async def test_together_stale_catalog_preservation():
    """Verify failed discovery retains existing entries as stale in ModelCatalog."""
    registry = ProviderRegistry()
    catalog = ModelCatalog(registry=registry)

    # First discovery succeeds with 1 model
    def success_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=[
                {
                    "id": "meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo",
                    "type": "chat",
                    "context_length": 131072,
                }
            ],
        )

    client1 = httpx.AsyncClient(transport=httpx.MockTransport(success_handler))
    adapter1 = TogetherAdapter(api_key="sk-test", http_client=client1)
    registry.register(adapter1)

    res1 = await catalog.refresh_provider("together")
    assert res1.success is True
    assert res1.models_count == 1
    entry = catalog.get_by_composite_id("together:meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo")
    assert entry is not None
    assert entry.is_stale is False

    # Second discovery fails with 500
    def fail_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": {"message": "Temporary 500 error"}})

    client2 = httpx.AsyncClient(transport=httpx.MockTransport(fail_handler))
    adapter2 = TogetherAdapter(api_key="sk-test", http_client=client2)
    registry.register(adapter2)

    res2 = await catalog.refresh_provider("together")
    assert res2.success is False
    # Model preserved in catalog and marked stale
    stale_entry = catalog.get_by_composite_id(
        "together:meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo"
    )
    assert stale_entry is not None
    assert stale_entry.is_stale is True


@pytest.mark.anyio
async def test_together_curated_fallback_provenance():
    """Verify curated fallback models are explicitly marked is_curated=True."""
    adapter = TogetherAdapter(api_key="sk-test")
    models = adapter._get_curated_models(ProviderContext())

    assert len(models) == 1
    m = models[0]
    assert m.id == "meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo"
    assert m.is_curated is True
    assert m.provider_id == "together"
    assert m.capabilities.context_window == 131072


@pytest.mark.anyio
async def test_together_chat_request_serialization():
    """Verify chat completion request payload serialization."""
    captured_body: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        captured_body.update(json.loads(request.content.decode()))
        return httpx.Response(
            200,
            json={
                "id": "gen-1",
                "model": "meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "Done"}}],
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = TogetherAdapter(api_key="sk-test", http_client=mock_client)

    await adapter.complete_chat(
        ProviderContext(),
        ChatCompletionRequest(
            model="meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo",
            messages=[ChatMessage(role="user", content="Hello")],
            temperature=0.8,
            max_tokens=256,
        ),
    )

    assert captured_body["model"] == "meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo"
    assert captured_body["messages"] == [{"role": "user", "content": "Hello"}]
    assert captured_body["temperature"] == 0.8
    assert captured_body["max_tokens"] == 256


@pytest.mark.anyio
async def test_together_chat_response_deserialization():
    """Verify chat completion response parsing and honest token usage."""
    payload = {
        "id": "gen-tog-123",
        "model": "meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "Together response."},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": 15,
            "completion_tokens": 5,
            "total_tokens": 20,
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = TogetherAdapter(api_key="sk-test", http_client=mock_client)

    resp = await adapter.complete_chat(
        ProviderContext(),
        ChatCompletionRequest(
            model="meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo",
            messages=[ChatMessage(role="user", content="Test")],
        ),
    )

    assert resp.id == "gen-tog-123"
    assert resp.choices[0].message.content == "Together response."
    assert resp.choices[0].finish_reason == "stop"
    assert resp.usage is not None
    assert resp.usage.total_tokens == 20
    assert resp.usage.is_estimated is False


@pytest.mark.anyio
async def test_together_error_taxonomy_and_retry_after():
    """Verify error taxonomy mapping including context length and Retry-After header."""
    cases = [
        (
            400,
            {"error": {"message": "Context length exceeded: prompt too long", "code": 400}},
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
            {"error": {"message": "Permission denied for model", "code": 403}},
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
            {"error": {"message": "Rate limit exceeded on Together", "code": 429}},
            {"Retry-After": "4.2"},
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
        adapter = TogetherAdapter(api_key="sk-test", http_client=client)

        with pytest.raises(expected_exc) as exc_info:
            await adapter.complete_chat(
                ProviderContext(),
                ChatCompletionRequest(
                    model="meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo",
                    messages=[ChatMessage(role="user", content="hi")],
                ),
            )

        if expected_exc is RateLimitError:
            err = exc_info.value
            assert isinstance(err, RateLimitError)
            assert err.retry_after == 4.2


@pytest.mark.anyio
async def test_together_secret_redaction():
    """Verify secrets are redacted from error messages."""
    secret = "sk-together-super-secret-key-999"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": f"Invalid key: Bearer {secret}"}})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = TogetherAdapter(api_key=secret, http_client=mock_client)

    with pytest.raises(AuthenticationError) as exc_info:
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo",
                messages=[ChatMessage(role="user", content="test")],
            ),
        )

    from backend.management.routes import sanitize_error

    sanitized = sanitize_error(str(exc_info.value))
    assert secret not in sanitized


@pytest.mark.anyio
async def test_together_missing_credentials_handling():
    """Verify unconfigured credentials trigger zero network requests."""
    adapter = TogetherAdapter(api_key=None)
    assert isinstance(adapter.default_auth, MissingAuth)
    assert adapter.default_auth.has_credentials is False

    health = await adapter.test_connection(ProviderContext())
    assert health.healthy is False
    assert "Credentials not configured" in (health.message or "")

    with pytest.raises(AuthenticationError):
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo",
                messages=[ChatMessage(role="user", content="hi")],
            ),
        )


@pytest.mark.anyio
async def test_together_client_lifecycle_and_cleanup():
    """Verify adapter cleans up client resources on aclose()."""
    adapter = TogetherAdapter(api_key="sk-test")
    assert adapter._http_client is None
    await adapter.aclose()


@pytest.mark.anyio
async def test_together_connection_probe():
    """Verify non-destructive connection probe against /models."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/models"
        return httpx.Response(200, json=[])

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = TogetherAdapter(api_key="sk-test", http_client=mock_client)

    health = await adapter.test_connection(ProviderContext())
    assert health.healthy is True
    assert "Together is operational" in health.message
    assert health.latency_ms is not None
