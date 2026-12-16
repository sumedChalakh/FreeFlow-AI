"""Tests for Perplexity provider adapter (backend/providers/perplexity.py).

Validates migration to the Perplexity Agent API (POST /v1/agent):
1. Correct /v1/agent path and endpoint composition.
2. Correct HTTP method (POST).
3. Bearer authentication.
4. System message handling (extracted to top-level instructions).
5. User-only request serialization.
6. Multi-turn user/assistant conversation.
7. Model-to-effort mapping (sonar -> fast, sonar-pro -> fast, sonar-reasoning-pro -> low).
8. max_tokens -> max_output_tokens.
9. Unsupported parameter omission (conservative payload).
10. stream=True rejected before network access.
11. Valid Agent API response with typed output items.
12. Assistant output containing multiple text blocks.
13. Search-result items mixed with assistant messages (filtered out).
14. Inline citation markers preserved.
15. Usage normalization (input_tokens/output_tokens).
16. Missing usage handled safely.
17. Missing output field raises MalformedResponseError.
18. Empty assistant content raises MalformedResponseError.
19. Malformed output structure raises MalformedResponseError.
20. Non-dict response raises MalformedResponseError.
21. Finish-reason normalization.
22. HTTP 400 (context length and invalid request).
23. HTTP 401 authentication error.
24. HTTP 403 permission error.
25. HTTP 404 model/endpoint not found.
26. HTTP 429 rate limit and Retry-After parsing.
27. HTTP 5xx upstream unavailable.
28. Timeout mapped to ProviderTimeoutError.
29. Connection failure mapped to ProviderUnavailableError.
30. Malformed JSON raises MalformedResponseError.
31. Authentication precedence (FREEFLOW_PERPLEXITY_API_KEY > PERPLEXITY_API_KEY).
32. Secret redaction and privacy preservation.
33. Caller Authorization header sanitization.
34. URL normalization.
35. HTTP client lifecycle and cleanup.
36. Cancellation behavior.
37. No unexpected network calls during construction or catalog listing.
38. Factory registration.
39. Management API registration.
40. Curated catalog contents and provenance.
41. Unknown model raises ModelNotFoundError.
42. Missing user message raises InvalidRequestError.
43. Connection probe behavior.
"""

import asyncio
from typing import Any

import httpx
import pytest

from backend.management.routes import get_provider_required_env_vars, sanitize_error
from backend.providers.auth import BearerTokenAuth, MissingAuth
from backend.providers.base import ChatCompletionRequest, ChatMessage, ProviderContext
from backend.providers.errors import (
    AuthenticationError,
    ContextLengthError,
    InvalidRequestError,
    MalformedResponseError,
    ModelNotFoundError,
    PermissionError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitError,
)
from backend.providers.factory import ProviderFactory
from backend.providers.perplexity import PerplexityAdapter

# ============================================================================
# Request serialization tests (1-10)
# ============================================================================


@pytest.mark.anyio
async def test_perplexity_chat_path_and_endpoint_composition():
    """1. Verify adapter targets /v1/agent path cleanly without duplicate segments."""
    captured_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_urls.append(str(request.url))
        return httpx.Response(
            200,
            json={
                "id": "agent-pplx-1",
                "output": [
                    {
                        "type": "message",
                        "role": "assistant",
                        "content": "Hello there!",
                    }
                ],
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = PerplexityAdapter(api_key="pplx-test", http_client=mock_client)

    # Standard base URL
    await adapter.complete_chat(
        ProviderContext(),
        ChatCompletionRequest(
            model="sonar",
            messages=[ChatMessage(role="user", content="Hi")],
        ),
    )
    assert captured_urls[-1] == "https://api.perplexity.ai/v1/agent"

    # Base URL with trailing slash
    ctx_slash = ProviderContext(base_url="https://api.perplexity.ai/")
    await adapter.complete_chat(
        ctx_slash,
        ChatCompletionRequest(
            model="sonar",
            messages=[ChatMessage(role="user", content="Hi")],
        ),
    )
    assert captured_urls[-1] == "https://api.perplexity.ai/v1/agent"


@pytest.mark.anyio
async def test_perplexity_request_http_method():
    """2. Verify adapter uses HTTP POST method for completions."""
    captured_methods: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_methods.append(request.method)
        return httpx.Response(
            200,
            json={
                "id": "agent-1",
                "output": [{"type": "message", "role": "assistant", "content": "ok"}],
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = PerplexityAdapter(api_key="pplx-test", http_client=mock_client)

    await adapter.complete_chat(
        ProviderContext(),
        ChatCompletionRequest(
            model="sonar",
            messages=[ChatMessage(role="user", content="hello")],
        ),
    )
    assert captured_methods == ["POST"]


@pytest.mark.anyio
async def test_perplexity_bearer_authorization():
    """3. Verify standard Bearer token is applied in Authorization header."""
    captured_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update(dict(request.headers))
        return httpx.Response(
            200,
            json={
                "id": "agent-1",
                "output": [{"type": "message", "role": "assistant", "content": "ok"}],
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = PerplexityAdapter(api_key="pplx-auth-token-12345", http_client=mock_client)

    await adapter.complete_chat(
        ProviderContext(),
        ChatCompletionRequest(
            model="sonar",
            messages=[ChatMessage(role="user", content="hi")],
        ),
    )
    assert captured_headers.get("authorization") == "Bearer pplx-auth-token-12345"


@pytest.mark.anyio
async def test_perplexity_system_message_handling():
    """4. Verify system messages are extracted into top-level instructions and not in input."""
    adapter = PerplexityAdapter(api_key="pplx-test")
    req = ChatCompletionRequest(
        model="sonar",
        messages=[
            ChatMessage(role="system", content="You are a research assistant."),
            ChatMessage(role="system", content="Always be concise."),
            ChatMessage(role="user", content="What is quantum entanglement?"),
        ],
    )
    payload = adapter._build_chat_payload(req)

    assert payload.get("instructions") == "You are a research assistant.\n\nAlways be concise."
    assert len(payload["input"]) == 1
    assert payload["input"][0]["role"] == "user"
    assert payload["input"][0]["content"] == "What is quantum entanglement?"


@pytest.mark.anyio
async def test_perplexity_user_only_request():
    """5. Verify user-only request translates to input array without instructions."""
    adapter = PerplexityAdapter(api_key="pplx-test")
    req = ChatCompletionRequest(
        model="sonar",
        messages=[ChatMessage(role="user", content="Explain photosynthesis")],
    )
    payload = adapter._build_chat_payload(req)

    assert "instructions" not in payload
    assert payload["input"] == [
        {
            "type": "message",
            "role": "user",
            "content": "Explain photosynthesis",
        }
    ]
    assert payload["effort"] == "fast"
    assert payload["stream"] is False


@pytest.mark.anyio
async def test_perplexity_multi_turn_conversation():
    """6. Verify multi-turn user/assistant conversation preserves order and roles."""
    adapter = PerplexityAdapter(api_key="pplx-test")
    req = ChatCompletionRequest(
        model="sonar-pro",
        messages=[
            ChatMessage(role="user", content="Hi"),
            ChatMessage(role="assistant", content="Hello! How can I help?"),
            ChatMessage(role="user", content="Tell me a joke."),
        ],
    )
    payload = adapter._build_chat_payload(req)

    assert payload["input"] == [
        {"type": "message", "role": "user", "content": "Hi"},
        {"type": "message", "role": "assistant", "content": "Hello! How can I help?"},
        {"type": "message", "role": "user", "content": "Tell me a joke."},
    ]


@pytest.mark.anyio
async def test_perplexity_model_to_effort_mapping():
    """7. Verify model aliases map to documented effort levels without emitting model field."""
    adapter = PerplexityAdapter(api_key="pplx-test")

    # sonar -> fast
    p_sonar = adapter._build_chat_payload(
        ChatCompletionRequest(
            model="sonar",
            messages=[ChatMessage(role="user", content="test")],
        )
    )
    assert p_sonar["effort"] == "fast"
    assert "model" not in p_sonar

    # sonar-pro -> fast (NOT high)
    p_pro = adapter._build_chat_payload(
        ChatCompletionRequest(
            model="sonar-pro",
            messages=[ChatMessage(role="user", content="test")],
        )
    )
    assert p_pro["effort"] == "fast"
    assert "model" not in p_pro

    # sonar-reasoning-pro -> low (NOT high)
    p_reasoning = adapter._build_chat_payload(
        ChatCompletionRequest(
            model="sonar-reasoning-pro",
            messages=[ChatMessage(role="user", content="test")],
        )
    )
    assert p_reasoning["effort"] == "low"
    assert "model" not in p_reasoning


@pytest.mark.anyio
async def test_perplexity_max_tokens_to_max_output_tokens():
    """8. Verify max_tokens maps to max_output_tokens when supplied."""
    adapter = PerplexityAdapter(api_key="pplx-test")

    req_with = ChatCompletionRequest(
        model="sonar",
        messages=[ChatMessage(role="user", content="test")],
        max_tokens=1024,
    )
    payload_with = adapter._build_chat_payload(req_with)
    assert payload_with["max_output_tokens"] == 1024
    assert "max_tokens" not in payload_with

    req_without = ChatCompletionRequest(
        model="sonar",
        messages=[ChatMessage(role="user", content="test")],
    )
    payload_without = adapter._build_chat_payload(req_without)
    assert "max_output_tokens" not in payload_without


@pytest.mark.anyio
async def test_perplexity_sampling_parameters_supported():
    """Verify temperature and top_p are mapped and reach HTTP wire unchanged."""
    adapter = PerplexityAdapter(api_key="pplx-test")

    # 1. Temperature alone
    req_temp = ChatCompletionRequest(
        model="sonar",
        messages=[ChatMessage(role="user", content="hi")],
        temperature=0.7,
    )
    p_temp = adapter._build_chat_payload(req_temp)
    assert p_temp["temperature"] == 0.7
    assert "top_p" not in p_temp

    # 2. Top_p alone
    req_top_p = ChatCompletionRequest(
        model="sonar",
        messages=[ChatMessage(role="user", content="hi")],
        top_p=0.9,
    )
    p_top_p = adapter._build_chat_payload(req_top_p)
    assert p_top_p["top_p"] == 0.9
    assert "temperature" not in p_top_p

    # 3. Both together
    req_both = ChatCompletionRequest(
        model="sonar",
        messages=[ChatMessage(role="user", content="hi")],
        temperature=0.4,
        top_p=0.85,
    )
    p_both = adapter._build_chat_payload(req_both)
    assert p_both["temperature"] == 0.4
    assert p_both["top_p"] == 0.85

    # 4. Neither supplied (None/omitted behavior preserved, no invented defaults)
    req_none = ChatCompletionRequest(
        model="sonar",
        messages=[ChatMessage(role="user", content="hi")],
    )
    p_none = adapter._build_chat_payload(req_none)
    assert "temperature" not in p_none
    assert "top_p" not in p_none

    # 5. Confirm sampling parameters reach the HTTP wire request unchanged
    captured_payload: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        captured_payload.update(json.loads(request.content.decode()))
        return httpx.Response(
            200,
            json={
                "id": "agent-wire-test",
                "output": [{"type": "message", "role": "assistant", "content": "ok"}],
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter_client = PerplexityAdapter(api_key="pplx-test", http_client=mock_client)

    await adapter_client.complete_chat(
        ProviderContext(),
        ChatCompletionRequest(
            model="sonar",
            messages=[ChatMessage(role="user", content="test sampling")],
            temperature=0.35,
            top_p=0.92,
        ),
    )

    assert captured_payload["temperature"] == 0.35
    assert captured_payload["top_p"] == 0.92


@pytest.mark.anyio
async def test_perplexity_unsupported_parameters_omitted():
    """9. Verify conservative payload does not forward unsupported fields like stop or tools."""
    adapter = PerplexityAdapter(api_key="pplx-test")
    req = ChatCompletionRequest(
        model="sonar",
        messages=[ChatMessage(role="user", content="hi")],
        stop=["END", "STOP"],
        extra_param="should_be_ignored",  # type: ignore[call-arg]
    )
    payload = adapter._build_chat_payload(req)

    assert "stop" not in payload
    assert "tools" not in payload
    assert "extra_param" not in payload
    assert set(payload.keys()) == {"effort", "input", "stream"}


@pytest.mark.anyio
async def test_perplexity_streaming_rejected_before_network():
    """10. Verify stream=True raises InvalidRequestError before any network call."""
    network_called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal network_called
        network_called = True
        return httpx.Response(200, json={})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = PerplexityAdapter(api_key="pplx-test", http_client=mock_client)

    with pytest.raises(InvalidRequestError) as exc_info:
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="sonar",
                messages=[ChatMessage(role="user", content="test")],
                stream=True,
            ),
        )

    assert "streaming is not supported" in str(exc_info.value).lower()
    assert network_called is False


# ============================================================================
# Response parsing tests (11-21)
# ============================================================================


@pytest.mark.anyio
async def test_perplexity_valid_response_with_typed_output():
    """11. Verify standard Agent API response with typed output items parses correctly."""
    data = {
        "id": "agent-resp-123",
        "model": "sonar",
        "output": [
            {
                "type": "message",
                "role": "assistant",
                "content": "The capital of France is Paris.",
            }
        ],
        "created": 1700000000,
        "usage": {
            "input_tokens": 10,
            "output_tokens": 8,
            "total_tokens": 18,
        },
    }
    adapter = PerplexityAdapter(api_key="pplx-test")
    resp = adapter._parse_chat_response(data)

    assert resp.id == "agent-resp-123"
    assert resp.model == "sonar"
    assert resp.provider_id == "perplexity"
    assert len(resp.choices) == 1
    assert resp.choices[0].message.role == "assistant"
    assert resp.choices[0].message.content == "The capital of France is Paris."
    assert resp.choices[0].finish_reason == "stop"
    assert resp.usage is not None
    assert resp.usage.prompt_tokens == 10
    assert resp.usage.completion_tokens == 8
    assert resp.usage.total_tokens == 18
    assert resp.usage.is_estimated is False


@pytest.mark.anyio
async def test_perplexity_assistant_output_multiple_text_blocks():
    """12. Verify assistant output containing multiple text blocks concatenates cleanly."""
    data = {
        "id": "agent-multiblock",
        "output": [
            {
                "type": "message",
                "role": "assistant",
                "content": [
                    {"type": "text", "text": "Part one. "},
                    {"type": "text", "text": "Part two."},
                ],
            }
        ],
    }
    adapter = PerplexityAdapter(api_key="pplx-test")
    resp = adapter._parse_chat_response(data)

    assert resp.choices[0].message.content == "Part one. Part two."


@pytest.mark.anyio
async def test_perplexity_search_results_filtered_from_content():
    """13. Verify search-result items mixed in output are ignored in message content."""
    data = {
        "id": "agent-with-search",
        "output": [
            {
                "type": "search_results",
                "results": [
                    {"title": "Paris Info", "url": "https://example.com/paris"},
                    {"title": "France Info", "url": "https://example.com/france"},
                ],
            },
            {
                "type": "message",
                "role": "assistant",
                "content": "Paris is known as the City of Light [1].",
            },
        ],
    }
    adapter = PerplexityAdapter(api_key="pplx-test")
    resp = adapter._parse_chat_response(data)

    assert resp.choices[0].message.content == "Paris is known as the City of Light [1]."
    assert "https://example.com" not in resp.choices[0].message.content


@pytest.mark.anyio
async def test_perplexity_inline_citations_preserved():
    """14. Verify inline citation markers like [1], [2] are preserved intact."""
    original_text = "According to census data [1], the population grew by 5% [2]."
    data = {
        "id": "agent-citations",
        "output": [
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "text", "text": original_text}],
            }
        ],
    }
    adapter = PerplexityAdapter(api_key="pplx-test")
    resp = adapter._parse_chat_response(data)

    assert resp.choices[0].message.content == original_text


@pytest.mark.anyio
async def test_perplexity_usage_normalization():
    """15. Verify input/output tokens normalize to prompt/completion tokens."""
    data = {
        "id": "agent-usage",
        "output": [{"type": "message", "role": "assistant", "content": "Done"}],
        "usage": {
            "input_tokens": 42,
            "output_tokens": 15,
        },
    }
    adapter = PerplexityAdapter(api_key="pplx-test")
    resp = adapter._parse_chat_response(data)

    assert resp.usage is not None
    assert resp.usage.prompt_tokens == 42
    assert resp.usage.completion_tokens == 15
    assert resp.usage.total_tokens == 57


@pytest.mark.anyio
async def test_perplexity_missing_usage():
    """16. Verify missing usage metadata produces resp.usage is None without error."""
    data = {
        "id": "agent-no-usage",
        "output": [{"type": "message", "role": "assistant", "content": "Answer"}],
    }
    adapter = PerplexityAdapter(api_key="pplx-test")
    resp = adapter._parse_chat_response(data)

    assert resp.usage is None


@pytest.mark.anyio
async def test_perplexity_missing_output():
    """17. Verify missing output field raises MalformedResponseError."""
    data = {"id": "agent-missing-output"}
    adapter = PerplexityAdapter(api_key="pplx-test")

    with pytest.raises(MalformedResponseError) as exc_info:
        adapter._parse_chat_response(data)

    assert "missing" in str(exc_info.value).lower()


@pytest.mark.anyio
async def test_perplexity_empty_assistant_content():
    """18. Verify empty assistant content raises MalformedResponseError."""
    data = {
        "id": "agent-empty",
        "output": [{"type": "message", "role": "assistant", "content": ""}],
    }
    adapter = PerplexityAdapter(api_key="pplx-test")

    with pytest.raises(MalformedResponseError) as exc_info:
        adapter._parse_chat_response(data)

    assert "no assistant text" in str(exc_info.value).lower()


@pytest.mark.anyio
async def test_perplexity_malformed_output_structure():
    """19. Verify non-list output field raises MalformedResponseError."""
    data = {
        "id": "agent-bad-output",
        "output": "this should be a list, not a string",
    }
    adapter = PerplexityAdapter(api_key="pplx-test")

    with pytest.raises(MalformedResponseError) as exc_info:
        adapter._parse_chat_response(data)

    assert "array" in str(exc_info.value).lower()


@pytest.mark.anyio
async def test_perplexity_non_dict_response():
    """20. Verify non-dict JSON response raises MalformedResponseError."""
    adapter = PerplexityAdapter(api_key="pplx-test")

    with pytest.raises(MalformedResponseError) as exc_info:
        adapter._parse_chat_response(["not a dict"])  # type: ignore[arg-type]

    assert "must be a json object" in str(exc_info.value).lower()


@pytest.mark.anyio
async def test_perplexity_finish_reason_normalization():
    """21. Verify finish reason is extracted and normalized without lifecycle strings."""
    # From message item with length
    data_item = {
        "output": [
            {
                "type": "message",
                "role": "assistant",
                "content": "Done",
                "finish_reason": "length",
            }
        ]
    }
    adapter = PerplexityAdapter(api_key="pplx-test")
    resp_item = adapter._parse_chat_response(data_item)
    assert resp_item.choices[0].finish_reason == "length"

    # From root with stop
    data_root = {
        "output": [{"type": "message", "role": "assistant", "content": "Done"}],
        "finish_reason": "stop",
    }
    resp_root = adapter._parse_chat_response(data_root)
    assert resp_root.choices[0].finish_reason == "stop"


@pytest.mark.anyio
async def test_perplexity_finish_reason_completed_status():
    """Verify completed status normalizes to 'stop' and never assigns 'completed'."""
    adapter = PerplexityAdapter(api_key="pplx-test")

    # 1. status == "completed" with no finish_reason
    data_completed = {
        "status": "completed",
        "output": [{"type": "message", "role": "assistant", "content": "Full response"}],
    }
    resp_completed = adapter._parse_chat_response(data_completed)
    assert resp_completed.choices[0].finish_reason == "stop"
    assert resp_completed.choices[0].finish_reason != "completed"

    # 2. Raw finish_reason="completed" normalizes to "stop"
    data_raw_completed = {
        "output": [
            {
                "type": "message",
                "role": "assistant",
                "content": "Full response",
                "finish_reason": "completed",
            }
        ],
    }
    resp_raw = adapter._parse_chat_response(data_raw_completed)
    assert resp_raw.choices[0].finish_reason == "stop"
    assert resp_raw.choices[0].finish_reason != "completed"


@pytest.mark.anyio
async def test_perplexity_finish_reason_incomplete_status():
    """Verify incomplete status normalizes to 'length' and never assigns 'incomplete'."""
    adapter = PerplexityAdapter(api_key="pplx-test")

    # 1. status == "incomplete" with incomplete_details
    data_incomplete_details = {
        "status": "incomplete",
        "incomplete_details": {"reason": "max_output_tokens"},
        "output": [{"type": "message", "role": "assistant", "content": "Truncated content..."}],
    }
    resp_details = adapter._parse_chat_response(data_incomplete_details)
    assert resp_details.choices[0].finish_reason == "length"
    assert resp_details.choices[0].finish_reason != "incomplete"

    # 2. status == "incomplete" without details
    data_incomplete_bare = {
        "status": "incomplete",
        "output": [{"type": "message", "role": "assistant", "content": "Truncated content..."}],
    }
    resp_bare = adapter._parse_chat_response(data_incomplete_bare)
    assert resp_bare.choices[0].finish_reason == "length"
    assert resp_bare.choices[0].finish_reason != "incomplete"


@pytest.mark.anyio
async def test_perplexity_failed_status_raises_appropriate_error():
    """Verify failed response status raises appropriate provider exceptions."""
    adapter = PerplexityAdapter(api_key="pplx-test")

    # 1. Failed with 5xx/server error message -> ProviderUnavailableError
    data_server_fail = {
        "status": "failed",
        "error": {"message": "Agent execution backend timed out", "code": 504},
    }
    with pytest.raises(ProviderUnavailableError) as exc_server:
        adapter._parse_chat_response(data_server_fail)
    assert "backend timed out" in str(exc_server.value)

    # 2. Failed with invalid request/parameter -> InvalidRequestError
    data_invalid_fail = {
        "status": "failed",
        "error": {"message": "Invalid input schema supplied", "code": 400},
    }
    with pytest.raises(InvalidRequestError) as exc_invalid:
        adapter._parse_chat_response(data_invalid_fail)
    assert "Invalid input schema" in str(exc_invalid.value)

    # 3. Failed with failure_reason fallback -> ProviderUnavailableError
    data_fallback_fail = {
        "status": "failed",
        "failure_reason": "Resource limit reached during search",
    }
    with pytest.raises(ProviderUnavailableError) as exc_fallback:
        adapter._parse_chat_response(data_fallback_fail)
    assert "Resource limit reached" in str(exc_fallback.value)


# ============================================================================
# Error handling tests (22-30)
# ============================================================================


@pytest.mark.anyio
async def test_perplexity_error_400_invalid_and_context_length():
    """22. Verify HTTP 400 maps to ContextLengthError or InvalidRequestError."""
    # Context length exceeded
    handler_ctx = httpx.MockTransport(
        lambda r: httpx.Response(
            400,
            json={"error": {"message": "Maximum context length exceeded", "code": 400}},
        )
    )
    client_ctx = httpx.AsyncClient(transport=handler_ctx)
    adapter_ctx = PerplexityAdapter(api_key="pplx-test", http_client=client_ctx)

    with pytest.raises(ContextLengthError):
        await adapter_ctx.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="sonar",
                messages=[ChatMessage(role="user", content="hi")],
            ),
        )

    # Generic invalid request
    handler_inv = httpx.MockTransport(
        lambda r: httpx.Response(
            400,
            json={"error": {"message": "Invalid parameter: effort", "code": 400}},
        )
    )
    client_inv = httpx.AsyncClient(transport=handler_inv)
    adapter_inv = PerplexityAdapter(api_key="pplx-test", http_client=client_inv)

    with pytest.raises(InvalidRequestError):
        await adapter_inv.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="sonar",
                messages=[ChatMessage(role="user", content="hi")],
            ),
        )


@pytest.mark.anyio
async def test_perplexity_error_401_authentication():
    """23. Verify HTTP 401 maps to AuthenticationError."""
    handler = httpx.MockTransport(
        lambda r: httpx.Response(
            401,
            json={"error": {"message": "Invalid API key provided", "code": 401}},
        )
    )
    client = httpx.AsyncClient(transport=handler)
    adapter = PerplexityAdapter(api_key="pplx-bad-key", http_client=client)

    with pytest.raises(AuthenticationError):
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="sonar",
                messages=[ChatMessage(role="user", content="hi")],
            ),
        )


@pytest.mark.anyio
async def test_perplexity_error_403_permission():
    """24. Verify HTTP 403 maps to PermissionError."""
    handler = httpx.MockTransport(
        lambda r: httpx.Response(
            403,
            json={"error": {"message": "Agent API access not enabled", "code": 403}},
        )
    )
    client = httpx.AsyncClient(transport=handler)
    adapter = PerplexityAdapter(api_key="pplx-test", http_client=client)

    with pytest.raises(PermissionError):
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="sonar",
                messages=[ChatMessage(role="user", content="hi")],
            ),
        )


@pytest.mark.anyio
async def test_perplexity_error_404_model_not_found():
    """25. Verify HTTP 404 maps to ModelNotFoundError."""
    handler = httpx.MockTransport(
        lambda r: httpx.Response(
            404,
            json={"error": {"message": "Agent endpoint not found", "code": 404}},
        )
    )
    client = httpx.AsyncClient(transport=handler)
    adapter = PerplexityAdapter(api_key="pplx-test", http_client=client)

    with pytest.raises(ModelNotFoundError):
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="sonar",
                messages=[ChatMessage(role="user", content="hi")],
            ),
        )


@pytest.mark.anyio
async def test_perplexity_error_429_rate_limit_and_retry_after():
    """26. Verify HTTP 429 maps to RateLimitError and extracts Retry-After header."""
    handler = httpx.MockTransport(
        lambda r: httpx.Response(
            429,
            json={"error": {"message": "Rate limit exceeded", "code": 429}},
            headers={"Retry-After": "12.5"},
        )
    )
    client = httpx.AsyncClient(transport=handler)
    adapter = PerplexityAdapter(api_key="pplx-test", http_client=client)

    with pytest.raises(RateLimitError) as exc_info:
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="sonar",
                messages=[ChatMessage(role="user", content="hi")],
            ),
        )

    assert exc_info.value.retry_after == 12.5


@pytest.mark.anyio
async def test_perplexity_error_5xx_unavailable():
    """27. Verify HTTP 500/502/503 maps to ProviderUnavailableError."""
    for status in (500, 502, 503):
        handler = httpx.MockTransport(
            lambda r, sc=status: httpx.Response(
                sc,
                json={"error": {"message": f"Server error {sc}", "code": sc}},
            )
        )
        client = httpx.AsyncClient(transport=handler)
        adapter = PerplexityAdapter(api_key="pplx-test", http_client=client)

        with pytest.raises(ProviderUnavailableError):
            await adapter.complete_chat(
                ProviderContext(),
                ChatCompletionRequest(
                    model="sonar",
                    messages=[ChatMessage(role="user", content="hi")],
                ),
            )


@pytest.mark.anyio
async def test_perplexity_error_timeout():
    """28. Verify network timeout maps to ProviderTimeoutError."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("Connection timed out")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = PerplexityAdapter(api_key="pplx-test", http_client=client)

    with pytest.raises(ProviderTimeoutError):
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="sonar",
                messages=[ChatMessage(role="user", content="hi")],
            ),
        )


@pytest.mark.anyio
async def test_perplexity_error_connection_failure():
    """29. Verify network connection error maps to ProviderUnavailableError."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Could not connect to host")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = PerplexityAdapter(api_key="pplx-test", http_client=client)

    with pytest.raises(ProviderUnavailableError):
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="sonar",
                messages=[ChatMessage(role="user", content="hi")],
            ),
        )


@pytest.mark.anyio
async def test_perplexity_error_malformed_json():
    """30. Verify invalid non-JSON HTTP 200 response raises MalformedResponseError."""
    handler = httpx.MockTransport(
        lambda r: httpx.Response(200, content=b"<html>Internal Error</html>")
    )
    client = httpx.AsyncClient(transport=handler)
    adapter = PerplexityAdapter(api_key="pplx-test", http_client=client)

    with pytest.raises(MalformedResponseError):
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="sonar",
                messages=[ChatMessage(role="user", content="hi")],
            ),
        )


# ============================================================================
# Regression & Lifecycle tests (31-37)
# ============================================================================


def test_perplexity_auth_precedence():
    """31. Verify FREEFLOW_PERPLEXITY_API_KEY takes precedence over PERPLEXITY_API_KEY."""
    factory = ProviderFactory()

    env_both = {
        "FREEFLOW_PERPLEXITY_API_KEY": "primary-key",
        "PERPLEXITY_API_KEY": "fallback-key",
    }
    cfg_both = factory.build_provider_config("perplexity", env=env_both)
    assert isinstance(cfg_both.auth, BearerTokenAuth)
    assert cfg_both.auth.token.get_secret_value() == "primary-key"

    env_fallback = {"PERPLEXITY_API_KEY": "fallback-only-key"}
    cfg_fallback = factory.build_provider_config("perplexity", env=env_fallback)
    assert isinstance(cfg_fallback.auth, BearerTokenAuth)
    assert cfg_fallback.auth.token.get_secret_value() == "fallback-only-key"

    cfg_missing = factory.build_provider_config("perplexity", env={})
    assert isinstance(cfg_missing.auth, MissingAuth)
    assert cfg_missing.auth.has_credentials is False


@pytest.mark.anyio
async def test_perplexity_secret_redaction():
    """32. Verify API secrets are redacted from error logs and sanitized outputs."""
    secret = "pplx-super-secret-xyz-777"
    handler = httpx.MockTransport(
        lambda r: httpx.Response(
            401, json={"error": {"message": f"Unauthorized token: Bearer {secret}"}}
        )
    )
    client = httpx.AsyncClient(transport=handler)
    adapter = PerplexityAdapter(api_key=secret, http_client=client)

    with pytest.raises(AuthenticationError) as exc_info:
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="sonar",
                messages=[ChatMessage(role="user", content="hi")],
            ),
        )

    sanitized = sanitize_error(str(exc_info.value))
    assert secret not in sanitized


@pytest.mark.anyio
async def test_perplexity_caller_authorization_sanitized():
    """33. Verify caller extra_headers cannot override configured Authorization header."""
    captured_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update(dict(request.headers))
        return httpx.Response(
            200,
            json={
                "id": "agent-1",
                "output": [{"type": "message", "role": "assistant", "content": "ok"}],
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = PerplexityAdapter(
        api_key="legit-pplx-token",
        http_client=client,
        extra_headers={"Authorization": "Bearer spoofed-token"},
    )

    ctx = ProviderContext(extra_headers={"authorization": "Bearer spoofed-context-token"})
    await adapter.complete_chat(
        ctx,
        ChatCompletionRequest(
            model="sonar",
            messages=[ChatMessage(role="user", content="hi")],
        ),
    )

    assert captured_headers.get("authorization") == "Bearer legit-pplx-token"


@pytest.mark.anyio
async def test_perplexity_url_normalization():
    """34. Verify trailing slashes are cleanly removed from base URL."""
    adapter = PerplexityAdapter(api_key="pplx-test")
    ctx = ProviderContext(base_url="https://api.perplexity.ai////")
    url = adapter._resolve_base_url(ctx)
    assert url == "https://api.perplexity.ai"


@pytest.mark.anyio
async def test_perplexity_client_lifecycle():
    """35. Verify client lifecycle and aclose() cleanup behavior."""
    # Owned client
    owned_client = httpx.AsyncClient()
    adapter = PerplexityAdapter(
        api_key="pplx-test", http_client=owned_client, owns_http_client=True
    )
    assert not owned_client.is_closed
    await adapter.aclose()
    assert owned_client.is_closed

    # Unowned client is not closed
    shared_client = httpx.AsyncClient()
    adapter_shared = PerplexityAdapter(
        api_key="pplx-test", http_client=shared_client, owns_http_client=False
    )
    await adapter_shared.aclose()
    assert not shared_client.is_closed
    await shared_client.aclose()


@pytest.mark.anyio
async def test_perplexity_cancellation_behavior():
    """36. Verify request cancellation behaves gracefully."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise asyncio.CancelledError()

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = PerplexityAdapter(api_key="pplx-test", http_client=client)

    with pytest.raises(asyncio.CancelledError):
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="sonar",
                messages=[ChatMessage(role="user", content="hi")],
            ),
        )


@pytest.mark.anyio
async def test_perplexity_no_unexpected_network_calls_on_init():
    """37. Verify adapter construction and list_models execute zero network requests."""
    network_called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal network_called
        network_called = True
        return httpx.Response(200, json={})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = PerplexityAdapter(api_key="pplx-test", http_client=client)
    assert network_called is False

    models = await adapter.list_models(ProviderContext())
    assert network_called is False
    assert len(models) == 3
    assert all(m.is_curated for m in models)


# ============================================================================
# Additional integration tests (38-43)
# ============================================================================


def test_perplexity_factory_registration():
    """38. Verify ProviderFactory creates PerplexityAdapter."""
    factory = ProviderFactory()
    cfg = factory.build_provider_config(
        "perplexity",
        env={"FREEFLOW_PERPLEXITY_API_KEY": "pplx-key-123"},
    )
    assert cfg.provider_id == "perplexity"
    assert cfg.display_name == "Perplexity"
    assert cfg.base_url == "https://api.perplexity.ai"
    assert cfg.is_local is False
    assert cfg.enabled is True

    adapter = factory.create_adapter(cfg)
    assert isinstance(adapter, PerplexityAdapter)
    assert adapter.adapter_id == "perplexity"
    assert adapter.chat_path == "/v1/agent"


def test_perplexity_management_api_registration():
    """39. Verify management API lists required env vars for Perplexity."""
    env_vars = get_provider_required_env_vars("perplexity")
    assert env_vars == ["FREEFLOW_PERPLEXITY_API_KEY", "PERPLEXITY_API_KEY"]


@pytest.mark.anyio
async def test_perplexity_curated_catalog_contents():
    """40. Verify curated catalog contents and capabilities."""
    adapter = PerplexityAdapter(api_key="pplx-test")
    models = adapter._get_curated_models(ProviderContext())

    assert len(models) == 3
    model_ids = {m.id for m in models}
    assert model_ids == {"sonar", "sonar-pro", "sonar-reasoning-pro"}

    sonar = next(m for m in models if m.id == "sonar")
    assert sonar.display_name == "Perplexity Sonar"
    assert sonar.capabilities.context_window == 128000
    assert sonar.capabilities.supports_streaming is False
    assert sonar.capabilities.supports_tools is False
    assert sonar.capabilities.supports_vision is False
    assert sonar.is_curated is True

    sonar_pro = next(m for m in models if m.id == "sonar-pro")
    assert sonar_pro.display_name == "Perplexity Sonar Pro"
    assert sonar_pro.capabilities.context_window == 200000
    assert sonar_pro.capabilities.supports_streaming is False
    assert sonar_pro.is_curated is True

    sonar_reasoning = next(m for m in models if m.id == "sonar-reasoning-pro")
    assert sonar_reasoning.display_name == "Perplexity Sonar Reasoning Pro"
    assert sonar_reasoning.capabilities.context_window == 128000
    assert sonar_reasoning.capabilities.supports_streaming is False
    assert sonar_reasoning.is_curated is True


@pytest.mark.anyio
async def test_perplexity_unknown_model_raises_model_not_found():
    """41. Verify unknown model ID raises ModelNotFoundError."""
    adapter = PerplexityAdapter(api_key="pplx-test")
    req = ChatCompletionRequest(
        model="nonexistent-model",
        messages=[ChatMessage(role="user", content="hi")],
    )

    with pytest.raises(ModelNotFoundError) as exc_info:
        adapter._build_chat_payload(req)

    assert "nonexistent-model" in str(exc_info.value)


@pytest.mark.anyio
async def test_perplexity_missing_user_message_raises_invalid_request():
    """42. Verify request with only system messages raises InvalidRequestError."""
    adapter = PerplexityAdapter(api_key="pplx-test")
    req = ChatCompletionRequest(
        model="sonar",
        messages=[ChatMessage(role="system", content="System instruction only")],
    )

    with pytest.raises(InvalidRequestError) as exc_info:
        adapter._build_chat_payload(req)

    assert "requires at least one user or assistant message" in str(exc_info.value)


@pytest.mark.anyio
async def test_perplexity_connection_probe():
    """43. Verify connection test probes / non-destructively."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/"
        return httpx.Response(200, json={"status": "ok"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = PerplexityAdapter(api_key="pplx-test", http_client=client)

    health = await adapter.test_connection(ProviderContext())
    assert health.healthy is True
    assert "Perplexity is operational" in health.message
    assert health.latency_ms is not None
