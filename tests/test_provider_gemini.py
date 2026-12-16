"""Tests for Google Gemini provider adapter (backend/providers/gemini.py).

Validates:
- x-goog-api-key authentication header.
- Request URL normalization (stripping models/ prefix).
- System message extraction to systemInstruction.
- Conversation role mapping (assistant -> model).
- Candidate content parsing and finishReason mapping.
- UsageMetadata normalization (promptTokenCount, candidatesTokenCount, totalTokenCount).
- Missing usage metadata handled honestly.
- Prompt blockReason handling.
- Error normalization (401, 403, 404, 429, 400, 500/503).
- Missing credentials rejection without network calls.
- Secret redaction and HTTP client lifecycle management.
"""

from typing import Any

import httpx
import pytest

from backend.providers.auth import HeaderApiKeyAuth, MissingAuth
from backend.providers.base import ChatCompletionRequest, ChatMessage, ProviderContext
from backend.providers.errors import (
    AuthenticationError,
    ContextLengthError,
    InvalidRequestError,
    ModelNotFoundError,
    PermissionError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitError,
)
from backend.providers.gemini import GeminiAdapter


@pytest.mark.anyio
async def test_gemini_headers_and_auth():
    """Verify x-goog-api-key header is set."""
    captured_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update(dict(request.headers))
        return httpx.Response(200, json={"models": []})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = GeminiAdapter(api_key="AIzaSy-gemini-test-key", http_client=mock_client)

    await adapter.list_models(ProviderContext())
    assert captured_headers.get("x-goog-api-key") == "AIzaSy-gemini-test-key"
    assert adapter.adapter_id == "gemini"


@pytest.mark.anyio
async def test_gemini_missing_credentials():
    """Verify MissingAuth handles unconfigured keys without network requests."""
    adapter = GeminiAdapter(api_key=None)
    assert isinstance(adapter.default_auth, MissingAuth)

    health = await adapter.test_connection(ProviderContext())
    assert health.healthy is False
    assert "Credentials not configured" in (health.message or "")

    with pytest.raises(AuthenticationError):
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="gemini-1.5-flash", messages=[ChatMessage(role="user", content="hi")]
            ),
        )


@pytest.mark.anyio
async def test_gemini_payload_translation_system_and_contents():
    """Verify system messages map to systemInstruction and assistant role maps to model."""
    captured_payload: dict[str, Any] = {}
    captured_url: str = ""

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        nonlocal captured_url
        captured_url = str(request.url)
        captured_payload.update(json.loads(request.content.decode("utf-8")))

        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [{"text": "Gemini response text"}],
                            "role": "model",
                        },
                        "finishReason": "STOP",
                        "index": 0,
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 20,
                    "candidatesTokenCount": 10,
                    "totalTokenCount": 30,
                },
                "modelVersion": "gemini-1.5-flash-001",
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = GeminiAdapter(api_key="AIzaSy-test", http_client=mock_client)

    req = ChatCompletionRequest(
        model="models/gemini-1.5-flash",
        messages=[
            ChatMessage(role="system", content="Act as an expert"),
            ChatMessage(role="user", content="Question 1"),
            ChatMessage(role="assistant", content="Answer 1"),
            ChatMessage(role="user", content="Question 2"),
        ],
        temperature=0.4,
        max_tokens=250,
    )

    resp = await adapter.complete_chat(ProviderContext(), req)
    assert resp.provider_id == "gemini"
    assert resp.model == "gemini-1.5-flash-001"
    assert resp.choices[0].message.content == "Gemini response text"
    assert resp.choices[0].finish_reason == "stop"
    assert resp.usage is not None
    assert resp.usage.prompt_tokens == 20
    assert resp.usage.completion_tokens == 10
    assert resp.usage.total_tokens == 30

    # Verify URL stripped models/ prefix
    assert captured_url.endswith("/models/gemini-1.5-flash:generateContent")

    # Verify payload structure
    assert captured_payload["systemInstruction"] == {"parts": [{"text": "Act as an expert"}]}
    contents = captured_payload["contents"]
    assert len(contents) == 3
    assert contents[0] == {"role": "user", "parts": [{"text": "Question 1"}]}
    assert contents[1] == {"role": "model", "parts": [{"text": "Answer 1"}]}
    assert contents[2] == {"role": "user", "parts": [{"text": "Question 2"}]}
    assert captured_payload["generationConfig"]["temperature"] == 0.4
    assert captured_payload["generationConfig"]["maxOutputTokens"] == 250


@pytest.mark.anyio
async def test_gemini_finish_reason_and_usage_handling():
    """Verify finishReason mapping and honest token usage when usageMetadata is missing."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {"parts": [{"text": "Safety filtered"}]},
                        "finishReason": "SAFETY",
                    }
                ],
                # usageMetadata omitted
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = GeminiAdapter(api_key="AIzaSy-test", http_client=mock_client)

    resp = await adapter.complete_chat(
        ProviderContext(),
        ChatCompletionRequest(
            model="gemini-1.5-pro", messages=[ChatMessage(role="user", content="hi")]
        ),
    )
    assert resp.choices[0].finish_reason == "content_filter"
    assert resp.usage is None


@pytest.mark.anyio
async def test_gemini_prompt_blocked_by_safety():
    """Verify promptFeedback blockReason raises InvalidRequestError."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "promptFeedback": {"blockReason": "SAFETY"},
                "candidates": [],
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = GeminiAdapter(api_key="AIzaSy-test", http_client=mock_client)

    with pytest.raises(InvalidRequestError) as exc_info:
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="gemini-1.5-flash", messages=[ChatMessage(role="user", content="unsafe")]
            ),
        )
    assert "Gemini prompt blocked: SAFETY" in str(exc_info.value)


@pytest.mark.anyio
async def test_gemini_error_mappings():
    """Verify Google API error formats map accurately to ProviderError classes."""

    # 400 INVALID_ARGUMENT (context length)
    def handler_ctx(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "error": {
                    "code": 400,
                    "message": "Maximum context length exceeded: token count exceeds limit",
                    "status": "INVALID_ARGUMENT",
                }
            },
        )

    adapter = GeminiAdapter(
        api_key="AIzaSy-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_ctx)),
    )
    with pytest.raises(ContextLengthError):
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(model="g", messages=[ChatMessage(role="user", content="hi")]),
        )

    # 403 PERMISSION_DENIED
    def handler_403(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={
                "error": {
                    "code": 403,
                    "message": "Method not allowed for API key",
                    "status": "PERMISSION_DENIED",
                }
            },
        )

    adapter_403 = GeminiAdapter(
        api_key="AIzaSy-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_403)),
    )
    with pytest.raises(PermissionError):
        await adapter_403.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(model="g", messages=[ChatMessage(role="user", content="hi")]),
        )

    # 404 NOT_FOUND
    def handler_404(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            404,
            json={
                "error": {
                    "code": 404,
                    "message": "models/fake-model not found",
                    "status": "NOT_FOUND",
                }
            },
        )

    adapter_404 = GeminiAdapter(
        api_key="AIzaSy-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_404)),
    )
    with pytest.raises(ModelNotFoundError):
        await adapter_404.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="fake-model", messages=[ChatMessage(role="user", content="hi")]
            ),
        )

    # 429 RESOURCE_EXHAUSTED
    def handler_429(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            headers={"Retry-After": "4.5"},
            json={
                "error": {
                    "code": 429,
                    "message": "Resource exhausted: quota exceeded",
                    "status": "RESOURCE_EXHAUSTED",
                }
            },
        )

    adapter_429 = GeminiAdapter(
        api_key="AIzaSy-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_429)),
    )
    with pytest.raises(RateLimitError) as exc_rl:
        await adapter_429.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(model="g", messages=[ChatMessage(role="user", content="hi")]),
        )
    assert exc_rl.value.retry_after == 4.5
    assert exc_rl.value.is_retryable is True

    # 503 UNAVAILABLE
    def handler_503(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            503,
            json={
                "error": {"code": 503, "message": "Service unavailable", "status": "UNAVAILABLE"}
            },
        )

    adapter_503 = GeminiAdapter(
        api_key="AIzaSy-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_503)),
    )
    with pytest.raises(ProviderUnavailableError):
        await adapter_503.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(model="g", messages=[ChatMessage(role="user", content="hi")]),
        )


@pytest.mark.anyio
async def test_gemini_transport_timeout_and_network_error():
    """Verify transport-level timeout and connection failures map correctly."""

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Read timed out")

    adapter_timeout = GeminiAdapter(
        api_key="AIzaSy-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler)),
    )
    with pytest.raises(ProviderTimeoutError):
        await adapter_timeout.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(model="g", messages=[ChatMessage(role="user", content="hi")]),
        )

    def connect_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused")

    adapter_connect = GeminiAdapter(
        api_key="AIzaSy-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(connect_handler)),
    )
    with pytest.raises(ProviderUnavailableError):
        await adapter_connect.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(model="g", messages=[ChatMessage(role="user", content="hi")]),
        )


@pytest.mark.anyio
async def test_gemini_client_lifecycle_and_secret_redaction():
    """Verify injected HTTP client is not closed on aclose() and secrets are not leaked in repr."""
    mock_client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"models": []}))
    )
    secret = "AIzaSy-secret-key-that-must-not-leak"
    adapter = GeminiAdapter(api_key=secret, http_client=mock_client, owns_http_client=False)

    assert secret not in repr(adapter)
    assert secret not in str(adapter)
    assert isinstance(adapter.default_auth, HeaderApiKeyAuth)
    assert secret not in repr(adapter.default_auth)

    await adapter.aclose()
    assert not mock_client.is_closed


@pytest.mark.anyio
async def test_gemini_unsupported_role_rejected():
    """Verify tool/function or unknown roles raise InvalidRequestError rather than being dropped."""
    adapter = GeminiAdapter(api_key="AIzaSy-test")
    req = ChatCompletionRequest(
        model="gemini-1.5-flash",
        messages=[
            ChatMessage(role="user", content="Call tool"),
            ChatMessage(role="tool", content='{"result": "ok"}'),
        ],
    )
    with pytest.raises(InvalidRequestError) as exc_info:
        await adapter.complete_chat(ProviderContext(), req)
    assert "Unsupported message role 'tool'" in str(exc_info.value)


@pytest.mark.anyio
async def test_gemini_consecutive_messages_merged():
    """Verify consecutive user turns are merged into parts to satisfy alternating constraint."""
    captured_payload: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        captured_payload.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {"parts": [{"text": "response"}], "role": "model"},
                        "finishReason": "STOP",
                        "index": 0,
                    }
                ],
                "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 2},
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = GeminiAdapter(api_key="AIzaSy-test", http_client=mock_client)

    req = ChatCompletionRequest(
        model="gemini-1.5-flash",
        messages=[
            ChatMessage(role="user", content="First question"),
            ChatMessage(role="user", content="Second question"),
            ChatMessage(role="assistant", content="Answer part 1"),
            ChatMessage(role="assistant", content="Answer part 2"),
            ChatMessage(role="user", content="Final follow up"),
        ],
    )

    await adapter.complete_chat(ProviderContext(), req)
    contents = captured_payload["contents"]
    assert len(contents) == 3
    assert contents[0]["role"] == "user"
    assert contents[0]["parts"] == [{"text": "First question"}, {"text": "Second question"}]
    assert contents[1]["role"] == "model"
    assert contents[1]["parts"] == [{"text": "Answer part 1"}, {"text": "Answer part 2"}]
    assert contents[2]["role"] == "user"
    assert contents[2]["parts"] == [{"text": "Final follow up"}]


@pytest.mark.anyio
async def test_gemini_empty_content_handled_safely():
    """Verify empty message content is normalized safely to avoid empty part rejection."""
    captured_payload: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        captured_payload.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {"parts": [{"text": "ok"}], "role": "model"},
                        "finishReason": "STOP",
                    }
                ]
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = GeminiAdapter(api_key="AIzaSy-test", http_client=mock_client)

    req = ChatCompletionRequest(
        model="gemini-1.5-flash",
        messages=[ChatMessage(role="user", content="   ")],
    )

    await adapter.complete_chat(ProviderContext(), req)
    assert captured_payload["contents"][0]["parts"] == [{"text": " "}]


@pytest.mark.anyio
async def test_gemini_model_discovery_pagination():
    """Verify list_models follows nextPageToken query param across pages."""
    page_calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        page_calls.append(str(request.url))
        token = request.url.params.get("pageToken")
        if token is None:
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/gemini-1.5-pro",
                            "displayName": "Gemini 1.5 Pro",
                            "supportedGenerationMethods": ["generateContent"],
                        }
                    ],
                    "nextPageToken": "token-page-2",
                },
            )
        if token == "token-page-2":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/gemini-1.5-flash",
                            "displayName": "Gemini 1.5 Flash",
                            "supportedGenerationMethods": ["generateContent"],
                        }
                    ],
                },
            )
        return httpx.Response(400, json={"error": "Invalid token"})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = GeminiAdapter(api_key="AIzaSy-test", http_client=mock_client)

    models = await adapter.list_models(ProviderContext())
    assert len(models) == 2
    assert [m.id for m in models] == ["gemini-1.5-pro", "gemini-1.5-flash"]
    assert all(not m.is_curated for m in models)
    assert len(page_calls) == 2


@pytest.mark.anyio
async def test_gemini_embedding_models_filtered():
    """Verify models without generateContent (e.g. text-embedding-004) are excluded."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "models": [
                    {
                        "name": "models/text-embedding-004",
                        "displayName": "Text Embedding 004",
                        "supportedGenerationMethods": ["embedContent"],
                    },
                    {
                        "name": "models/gemini-1.5-flash",
                        "displayName": "Gemini 1.5 Flash",
                        "supportedGenerationMethods": ["generateContent", "countTokens"],
                    },
                ]
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = GeminiAdapter(api_key="AIzaSy-test", http_client=mock_client)

    models = await adapter.list_models(ProviderContext())
    assert len(models) == 1
    assert models[0].id == "gemini-1.5-flash"


@pytest.mark.anyio
async def test_gemini_discovery_failure_raises():
    """Verify discovery failures raise ProviderError and do not silently fall back to curated."""

    def handler_401(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            json={"error": {"status": "UNAUTHENTICATED", "message": "API key not valid"}},
        )

    adapter = GeminiAdapter(
        api_key="AIzaSy-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_401)),
    )
    with pytest.raises(AuthenticationError):
        await adapter.list_models(ProviderContext())


@pytest.mark.anyio
async def test_gemini_unconfigured_discovery_raises():
    """Verify list_models without credentials raises AuthenticationError with zero network calls."""
    adapter = GeminiAdapter(api_key=None)
    with pytest.raises(AuthenticationError) as exc_info:
        await adapter.list_models(ProviderContext())
    assert "Credentials not configured" in str(exc_info.value)


@pytest.mark.anyio
async def test_gemini_empty_discovery():
    """Verify empty API response returns empty list, distinguishable from curated models."""
    mock_client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"models": []}))
    )
    adapter = GeminiAdapter(api_key="AIzaSy-test", http_client=mock_client)
    models = await adapter.list_models(ProviderContext())
    assert models == []


@pytest.mark.anyio
async def test_gemini_curated_models_marked_curated():
    """Verify curated models carry is_curated=True."""
    adapter = GeminiAdapter(api_key="AIzaSy-test")
    curated = adapter._get_curated_models(ProviderContext())
    assert len(curated) > 0
    assert all(m.is_curated is True for m in curated)


@pytest.mark.anyio
async def test_gemini_max_tokens_omitted_when_unspecified():
    """Verify maxOutputTokens is omitted from generationConfig when request.max_tokens is None."""
    captured_payload: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        captured_payload.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {"parts": [{"text": "ok"}], "role": "model"},
                        "finishReason": "STOP",
                    }
                ]
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = GeminiAdapter(api_key="AIzaSy-test", http_client=mock_client)

    await adapter.complete_chat(
        ProviderContext(),
        ChatCompletionRequest(
            model="gemini-1.5-flash",
            messages=[ChatMessage(role="user", content="hi")],
            max_tokens=None,
        ),
    )
    # When max_tokens is None, generationConfig is omitted or lacks maxOutputTokens
    gen_config = captured_payload.get("generationConfig", {})
    assert "maxOutputTokens" not in gen_config


@pytest.mark.anyio
async def test_gemini_stream_chat_sse():
    """Verify Gemini streamGenerateContent?alt=sse parses text deltas and usage."""
    import json

    e1 = json.dumps(
        {
            "candidates": [{"content": {"parts": [{"text": "Hello "}], "role": "model"}}],
            "modelVersion": "gemini-2.5-flash",
        }
    )
    e2 = json.dumps(
        {
            "candidates": [
                {
                    "content": {"parts": [{"text": "Gemini"}], "role": "model"},
                    "finishReason": "STOP",
                }
            ],
            "usageMetadata": {
                "promptTokenCount": 5,
                "candidatesTokenCount": 2,
                "totalTokenCount": 7,
            },
        }
    )
    sse_payload = f"data: {e1}\n\ndata: {e2}\n\n".encode()

    captured_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_urls.append(str(request.url))
        return httpx.Response(200, content=sse_payload)

    adapter = GeminiAdapter(
        api_key="AIzaSy-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    chunks = [
        c
        async for c in adapter.stream_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="gemini-2.5-flash",
                messages=[ChatMessage(role="user", content="hi")],
                stream=True,
            ),
        )
    ]
    assert "streamGenerateContent?alt=sse" in captured_urls[0]
    assert len(chunks) == 2
    assert chunks[0].delta_content == "Hello "
    assert chunks[1].delta_content == "Gemini"
    assert chunks[1].finish_reason == "stop"
    assert chunks[1].usage is not None and chunks[1].usage.total_tokens == 7


def test_gemini_counts_thoughts_tokens_in_completion_tokens() -> None:
    """Gemini thoughtsTokenCount is added to candidatesTokenCount in normalized UsageInfo."""
    import asyncio

    payload = {
        "candidates": [
            {
                "content": {"parts": [{"text": "42"}]},
                "finishReason": "STOP",
            }
        ],
        "usageMetadata": {
            "promptTokenCount": 12,
            "candidatesTokenCount": 4,
            "thoughtsTokenCount": 18,
            "totalTokenCount": 34,
        },
        "modelVersion": "gemini-2.5-flash",
    }
    transport = httpx.MockTransport(lambda _req: httpx.Response(200, json=payload))
    adapter = GeminiAdapter(
        api_key="AIzaSy-test",
        http_client=httpx.AsyncClient(transport=transport),
    )
    resp = asyncio.run(
        adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="gemini-2.5-flash",
                messages=[ChatMessage(role="user", content="6*7")],
            ),
        )
    )
    assert resp.usage is not None
    assert resp.usage.prompt_tokens == 12
    assert resp.usage.completion_tokens == 22
    assert resp.usage.total_tokens == 34
