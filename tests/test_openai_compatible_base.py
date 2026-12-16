"""Unit and contract tests for OpenAICompatibleAdapter.

Validates:
- Correct model discovery parsing (standard list, empty list, malformed response).
- Correct chat completion request construction and payload building.
- Authentication application to the actual httpx.Request.
- Context auth override over default auth (including explicit NoAuth suppression).
- Missing credentials detected without network calls.
- Honest token usage normalization (omitted tokens remain None, never fabricated).
- Error normalization: 401, 403, 404, 429, 400 (context length), 500.
- Transport failure mapping: TimeoutException and ConnectError to ProviderError.
- Subclass customization hooks without procedural branching.
- HTTP client lifecycle: injected client ownership rules.
"""

from typing import Any

import httpx
import pytest

from backend.providers.auth import BearerTokenAuth, MissingAuth, NoAuth
from backend.providers.base import (
    ChatCompletionRequest,
    ChatMessage,
    ModelCapability,
    ProviderContext,
    ProviderModel,
)
from backend.providers.errors import (
    AuthenticationError,
    ContextLengthError,
    MalformedResponseError,
    ModelNotFoundError,
    PermissionError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitError,
)
from backend.providers.openai_compatible import OpenAICompatibleAdapter


@pytest.mark.anyio
async def test_model_discovery_success():
    """Verify standard OpenAI /v1/models response parsing."""
    models_payload = {
        "object": "list",
        "data": [
            {"id": "gpt-4o", "object": "model", "created": 1715368132, "owned_by": "system"},
            {
                "id": "gpt-4o-mini",
                "object": "model",
                "created": 1715368132,
                "context_window": 128000,
            },
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/models"
        assert request.headers["Authorization"] == "Bearer test-key"
        return httpx.Response(200, json=models_payload)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = OpenAICompatibleAdapter(
        "test-openai",
        default_base_url="https://api.openai.com/v1",
        default_auth=BearerTokenAuth(token="test-key"),
        http_client=mock_client,
    )

    models = await adapter.list_models(ProviderContext())
    assert len(models) == 2
    assert models[0].id == "gpt-4o"
    assert models[0].provider_id == "test-openai"
    assert models[0].capabilities.supports_streaming is True
    assert models[0].capabilities.supports_vision is True

    assert models[1].id == "gpt-4o-mini"
    assert models[1].capabilities.context_window == 128000


@pytest.mark.anyio
async def test_model_discovery_empty_list():
    """Verify empty model list from provider returns empty list without error."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"object": "list", "data": []})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = OpenAICompatibleAdapter(
        "test-empty",
        default_auth=BearerTokenAuth(token="key"),
        http_client=mock_client,
    )

    models = await adapter.list_models(ProviderContext())
    assert models == []


@pytest.mark.anyio
async def test_model_discovery_malformed_response():
    """Verify non-list data raises MalformedResponseError."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"object": "list", "data": "invalid-not-a-list"})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = OpenAICompatibleAdapter(
        "test-malformed",
        default_auth=BearerTokenAuth(token="key"),
        http_client=mock_client,
    )

    with pytest.raises(MalformedResponseError) as exc_info:
        await adapter.list_models(ProviderContext())
    assert "missing 'data' list" in str(exc_info.value)


@pytest.mark.anyio
async def test_complete_chat_success_and_payload_construction():
    """Verify chat completion request construction, headers, and response parsing."""
    captured_request: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_request["method"] = request.method
        captured_request["url"] = str(request.url)
        captured_request["auth_header"] = request.headers.get("Authorization")
        captured_request["custom_header"] = request.headers.get("X-Custom")
        import json

        captured_request["body"] = json.loads(request.content.decode("utf-8"))

        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-test123",
                "object": "chat.completion",
                "created": 1700000000,
                "model": "gpt-4o",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "Hello! How can I assist you?"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = OpenAICompatibleAdapter(
        "test-openai",
        default_base_url="https://api.openai.com/v1",
        default_auth=BearerTokenAuth(token="default-token"),
        extra_headers={"X-Custom": "header-val"},
        http_client=mock_client,
    )

    req = ChatCompletionRequest(
        model="gpt-4o",
        messages=[ChatMessage(role="user", content="Hi")],
        max_tokens=150,
        temperature=0.7,
    )
    context = ProviderContext(extra_headers={"X-Context": "ctx-val"})

    resp = await adapter.complete_chat(context, req)

    assert resp.id == "chatcmpl-test123"
    assert resp.provider_id == "test-openai"
    assert resp.model == "gpt-4o"
    assert len(resp.choices) == 1
    assert resp.choices[0].message.content == "Hello! How can I assist you?"
    assert resp.usage is not None
    assert resp.usage.prompt_tokens == 12
    assert resp.usage.completion_tokens == 8
    assert resp.usage.total_tokens == 20
    assert resp.usage.is_known is True

    # Assert captured HTTP request details
    assert captured_request["method"] == "POST"
    assert captured_request["url"] == "https://api.openai.com/v1/chat/completions"
    assert captured_request["auth_header"] == "Bearer default-token"
    assert captured_request["custom_header"] == "header-val"
    assert captured_request["body"]["model"] == "gpt-4o"
    assert captured_request["body"]["max_tokens"] == 150
    assert captured_request["body"]["temperature"] == 0.7


@pytest.mark.anyio
async def test_honest_token_usage_handling():
    """Verify missing usage fields remain None and are never fabricated as zero."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-honest",
                "model": "model-xyz",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "Done"},
                        "finish_reason": "stop",
                    }
                ],
                # Usage is omitted entirely
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = OpenAICompatibleAdapter(
        "test-honest",
        default_auth=BearerTokenAuth(token="k"),
        http_client=mock_client,
    )

    resp = await adapter.complete_chat(
        ProviderContext(),
        ChatCompletionRequest(model="m", messages=[ChatMessage(role="user", content="Hi")]),
    )
    assert resp.usage is None

    # Test partial usage reporting
    def handler_partial(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-partial",
                "model": "model-xyz",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "Done"}}],
                "usage": {"prompt_tokens": 10},  # completion and total omitted
            },
        )

    adapter_partial = OpenAICompatibleAdapter(
        "test-partial",
        default_auth=BearerTokenAuth(token="k"),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_partial)),
    )
    resp_partial = await adapter_partial.complete_chat(
        ProviderContext(),
        ChatCompletionRequest(model="m", messages=[ChatMessage(role="user", content="Hi")]),
    )
    assert resp_partial.usage is not None
    assert resp_partial.usage.prompt_tokens == 10
    assert resp_partial.usage.completion_tokens is None
    assert resp_partial.usage.total_tokens is None
    assert resp_partial.usage.is_known is True


@pytest.mark.anyio
async def test_context_auth_override_and_explicit_no_auth():
    """Verify context auth overrides default, and NoAuth prevents default key inheritance."""
    received_auth_headers: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        received_auth_headers.append(request.headers.get("Authorization"))
        return httpx.Response(200, json={"object": "list", "data": []})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = OpenAICompatibleAdapter(
        "test-auth-override",
        default_auth=BearerTokenAuth(token="default-secret"),
        http_client=mock_client,
    )

    # 1. Unspecified context auth -> inherits default-secret
    await adapter.list_models(ProviderContext())
    assert received_auth_headers[-1] == "Bearer default-secret"

    # 2. Context specifies a custom Bearer key
    await adapter.list_models(ProviderContext(auth=BearerTokenAuth(token="custom-token-override")))
    assert received_auth_headers[-1] == "Bearer custom-token-override"

    # 3. Context explicitly specifies NoAuth() -> MUST NOT inherit default-secret!
    await adapter.list_models(ProviderContext(auth=NoAuth()))
    assert received_auth_headers[-1] is None


@pytest.mark.anyio
async def test_missing_credentials_fails_without_network_call():
    """Verify MissingAuth or unconfigured credentials abort without sending network requests."""
    network_called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal network_called
        network_called = True
        return httpx.Response(200, json={})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = OpenAICompatibleAdapter(
        "test-missing",
        default_auth=MissingAuth(provider_id="test-missing", message="KEY unset"),
        http_client=mock_client,
    )

    # Connection test reports unhealthy without network calls
    health = await adapter.test_connection(ProviderContext())
    assert health.healthy is False
    assert "Credentials not configured" in (health.message or "")
    assert network_called is False

    # Chat completion raises AuthenticationError without network calls
    with pytest.raises(AuthenticationError) as exc_info:
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(model="m", messages=[ChatMessage(role="user", content="Hi")]),
        )
    assert "Credentials not configured" in str(exc_info.value)
    assert network_called is False


@pytest.mark.anyio
async def test_http_error_mappings():
    """Verify HTTP status codes map to specific ProviderError exceptions."""

    # Test 401 Unauthorized
    def handler_401(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401, json={"error": {"message": "Invalid API key", "type": "invalid_request_error"}}
        )

    adapter = OpenAICompatibleAdapter(
        "test-401",
        default_auth=BearerTokenAuth(token="bad"),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_401)),
    )
    with pytest.raises(AuthenticationError) as exc:
        await adapter.list_models(ProviderContext())
    assert exc.value.status_code == 401
    assert "Invalid API key" in exc.value.message

    # Test 403 Forbidden
    def handler_403(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"error": {"message": "Country not supported"}})

    adapter = OpenAICompatibleAdapter(
        "test-403",
        default_auth=BearerTokenAuth(token="k"),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_403)),
    )
    with pytest.raises(PermissionError) as exc:
        await adapter.list_models(ProviderContext())
    assert exc.value.status_code == 403

    # Test 404 Model Not Found
    def handler_404(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            404, json={"error": {"message": "Model 'gpt-nonexistent' does not exist"}}
        )

    adapter = OpenAICompatibleAdapter(
        "test-404",
        default_auth=BearerTokenAuth(token="k"),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_404)),
    )
    with pytest.raises(ModelNotFoundError) as exc:
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="gpt-nonexistent", messages=[ChatMessage(role="user", content="Hi")]
            ),
        )
    assert exc.value.status_code == 404

    # Test 429 Rate Limit with Retry-After header
    def handler_429(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429, headers={"Retry-After": "2.5"}, json={"error": {"message": "Rate limit reached"}}
        )

    adapter = OpenAICompatibleAdapter(
        "test-429",
        default_auth=BearerTokenAuth(token="k"),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_429)),
    )
    with pytest.raises(RateLimitError) as exc:
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(model="m", messages=[ChatMessage(role="user", content="Hi")]),
        )
    assert exc.value.status_code == 429
    assert exc.value.retry_after == 2.5
    assert exc.value.is_retryable is True

    # Test 400 Context Length Exceeded
    def handler_ctx(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "error": {
                    "message": "Maximum context length exceeded: 8192 tokens",
                    "code": "context_length_exceeded",
                }
            },
        )

    adapter = OpenAICompatibleAdapter(
        "test-ctx",
        default_auth=BearerTokenAuth(token="k"),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_ctx)),
    )
    with pytest.raises(ContextLengthError) as exc:
        await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(model="m", messages=[ChatMessage(role="user", content="Hi")]),
        )
    assert exc.value.status_code == 400
    assert exc.value.is_retryable is False


@pytest.mark.anyio
async def test_transport_timeout_and_network_error_mapping():
    """Verify transport-level timeout and connection failures map to provider errors."""

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Read timed out after 5.0s")

    adapter_timeout = OpenAICompatibleAdapter(
        "test-timeout",
        default_auth=BearerTokenAuth(token="k"),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler)),
    )
    with pytest.raises(ProviderTimeoutError):
        await adapter_timeout.list_models(ProviderContext())

    def connect_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Failed to connect to host")

    adapter_connect = OpenAICompatibleAdapter(
        "test-connect",
        default_auth=BearerTokenAuth(token="k"),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(connect_handler)),
    )
    with pytest.raises(ProviderUnavailableError):
        await adapter_connect.list_models(ProviderContext())


@pytest.mark.anyio
async def test_subclass_custom_hooks():
    """Verify subclasses can override hooks without conditional branching."""

    class CuratedAdapter(OpenAICompatibleAdapter):
        models_path = None  # No dynamic discovery endpoint

        def _get_curated_models(self, context: ProviderContext) -> list[ProviderModel]:
            return [
                ProviderModel(
                    id="curated-model-1",
                    provider_id=self.adapter_id,
                    display_name="Curated Model 1",
                    capabilities=ModelCapability(supports_streaming=True, context_window=32768),
                )
            ]

        def _build_chat_payload(self, request: ChatCompletionRequest) -> dict[str, Any]:
            payload = super()._build_chat_payload(request)
            payload["custom_flag"] = True
            return payload

    captured_payload: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        captured_payload.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200, json={"choices": [{"message": {"role": "assistant", "content": "ok"}}]}
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = CuratedAdapter(
        "test-curated",
        default_auth=BearerTokenAuth(token="k"),
        http_client=mock_client,
    )

    # Dynamic models_path is None, falls back to _get_curated_models
    models = await adapter.list_models(ProviderContext())
    assert len(models) == 1
    assert models[0].id == "curated-model-1"
    assert models[0].capabilities.context_window == 32768

    # Chat completion utilizes customized payload hook
    await adapter.complete_chat(
        ProviderContext(),
        ChatCompletionRequest(
            model="curated-model-1", messages=[ChatMessage(role="user", content="Hi")]
        ),
    )
    assert captured_payload.get("custom_flag") is True


@pytest.mark.anyio
async def test_http_client_ownership_and_aclose_lifecycle():
    """Verify injected clients are not closed unless explicitly owned."""
    mock_client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"data": []}))
    )

    # Injected client, default ownership = False
    adapter_unowned = OpenAICompatibleAdapter(
        "test-client-unowned",
        default_auth=BearerTokenAuth(token="k"),
        http_client=mock_client,
    )
    await adapter_unowned.aclose()
    assert not mock_client.is_closed, (
        "Injected client must not be closed when ownership is not transferred"
    )

    # Injected client, explicit ownership = True
    adapter_owned = OpenAICompatibleAdapter(
        "test-client-owned",
        default_auth=BearerTokenAuth(token="k"),
        http_client=mock_client,
        owns_http_client=True,
    )
    await adapter_owned.aclose()
    assert mock_client.is_closed, "Injected client must be closed when owns_http_client=True is set"


@pytest.mark.anyio
async def test_extra_headers_cannot_spoof_auth_header():
    """Verify caller-supplied extra_headers cannot override Authorization or custom auth_header."""
    captured_headers: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.append(dict(request.headers))
        return httpx.Response(200, json={"object": "list", "data": []})

    adapter = OpenAICompatibleAdapter(
        "test-spoof",
        api_key="real-secret",
        auth_header="X-Custom-Key",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    await adapter.list_models(
        ProviderContext(
            extra_headers={
                "Authorization": "Bearer evil",
                "x-custom-key": "spoofed",
                "X-Safe-Header": "allowed",
            }
        )
    )
    assert captured_headers[0]["x-custom-key"] == "real-secret"
    assert "authorization" not in {k.lower() for k in captured_headers[0]}
    assert captured_headers[0]["x-safe-header"] == "allowed"


@pytest.mark.anyio
async def test_openai_compatible_against_real_local_fake_http_server():
    """Verify OpenAICompatibleAdapter end-to-end against a real loopback fake HTTP server."""
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    server_state: dict[str, Any] = {
        "next_status": 200,
        "next_body": None,
        "next_headers": {},
        "delay": 0.0,
        "requests": [],
    }

    class FakeOpenAIHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _write_json(self, status: int, body: dict[str, Any], headers: dict[str, str]) -> None:
            raw = json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            server_state["requests"].append(("GET", self.path, dict(self.headers)))
            if server_state["delay"] > 0:
                import time

                time.sleep(server_state["delay"])
            status = server_state["next_status"]
            if status != 200:
                self._write_json(status, server_state["next_body"], server_state["next_headers"])
                return
            self._write_json(
                200,
                {
                    "object": "list",
                    "data": [{"id": "local-qwen", "context_window": 32768}],
                },
                {},
            )

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length).decode("utf-8")
            server_state["requests"].append(
                ("POST", self.path, dict(self.headers), json.loads(raw_body))
            )
            if server_state["delay"] > 0:
                import time

                time.sleep(server_state["delay"])
            status = server_state["next_status"]
            if status != 200:
                self._write_json(status, server_state["next_body"], server_state["next_headers"])
                return
            self._write_json(
                200,
                {
                    "id": "chatcmpl-fake-1",
                    "model": "local-qwen",
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "fake-server-ok"},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8},
                },
                {},
            )

    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeOpenAIHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        base_url = f"http://127.0.0.1:{port}/v1"
        adapter = OpenAICompatibleAdapter(
            "fake-compat",
            default_base_url=base_url,
            api_key="fake-secret-key",
            auth_header="X-Api-Key",
        )

        # 1. Health probe & model discovery
        health = await adapter.test_connection(ProviderContext())
        assert health.healthy is True
        models = await adapter.list_models(ProviderContext())
        assert len(models) == 1
        assert models[0].id == "local-qwen"
        assert models[0].capabilities.context_window == 32768
        assert server_state["requests"][-1][2].get("X-Api-Key") == "fake-secret-key"

        # 2. Chat completion
        resp = await adapter.complete_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="local-qwen",
                messages=[ChatMessage(role="user", content="ping")],
            ),
        )
        assert resp.choices[0].message.content == "fake-server-ok"
        assert resp.usage is not None and resp.usage.total_tokens == 8

        # 3. Error taxonomy over real HTTP
        for status_code, body, hdrs, exc_cls in [
            (401, {"error": {"message": "bad key"}}, {}, AuthenticationError),
            (403, {"error": {"message": "forbidden"}}, {}, PermissionError),
            (404, {"error": {"message": "not found"}}, {}, ModelNotFoundError),
            (429, {"error": {"message": "slow down"}}, {"Retry-After": "1.5"}, RateLimitError),
            (
                400,
                {"error": {"message": "max context length", "code": "context_length_exceeded"}},
                {},
                ContextLengthError,
            ),
            (503, {"error": {"message": "overloaded"}}, {}, ProviderUnavailableError),
        ]:
            server_state["next_status"] = status_code
            server_state["next_body"] = body
            server_state["next_headers"] = hdrs
            with pytest.raises(exc_cls):
                await adapter.complete_chat(
                    ProviderContext(),
                    ChatCompletionRequest(
                        model="local-qwen",
                        messages=[ChatMessage(role="user", content="ping")],
                    ),
                )

        # 4. Real socket timeout
        server_state["next_status"] = 200
        server_state["delay"] = 0.25
        with pytest.raises(ProviderTimeoutError):
            await adapter.complete_chat(
                ProviderContext(timeout_seconds=0.05),
                ChatCompletionRequest(
                    model="local-qwen",
                    messages=[ChatMessage(role="user", content="ping")],
                ),
            )
    finally:
        server_state["delay"] = 0.0
        server.shutdown()
        server.server_close()
        thread.join(timeout=2.0)


@pytest.mark.anyio
async def test_openai_compatible_stream_chat_sse_and_pre_token_error():
    """Verify SSE streaming parses chunks + [DONE] and maps HTTP errors before first token."""
    import json

    ev1 = json.dumps(
        {
            "id": "cmpl-1",
            "model": "gpt-4o-mini",
            "choices": [{"index": 0, "delta": {"role": "assistant", "content": "Hi "}}],
        }
    )
    ev2 = json.dumps(
        {
            "id": "cmpl-1",
            "model": "gpt-4o-mini",
            "choices": [{"index": 0, "delta": {"content": "there"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6},
        }
    )
    sse_body = f"data: {ev1}\n\ndata: {ev2}\n\ndata: [DONE]\n\n".encode()

    def ok_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=sse_body,
        )

    adapter = OpenAICompatibleAdapter(
        "test-sse",
        default_auth=BearerTokenAuth(token="k"),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(ok_handler)),
    )
    chunks = [
        c
        async for c in adapter.stream_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="gpt-4o-mini",
                messages=[ChatMessage(role="user", content="hi")],
                stream=True,
            ),
        )
    ]
    assert len(chunks) == 2
    assert chunks[0].delta_role == "assistant"
    assert chunks[0].delta_content == "Hi "
    assert chunks[1].delta_content == "there"
    assert chunks[1].finish_reason == "stop"
    assert chunks[1].usage is not None and chunks[1].usage.total_tokens == 6

    # Pre-first-token 429 error raises RateLimitError
    def err_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "3"}, json={"error": {"message": "429"}})

    err_adapter = OpenAICompatibleAdapter(
        "test-sse-429",
        default_auth=BearerTokenAuth(token="k"),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(err_handler)),
    )
    with pytest.raises(RateLimitError) as exc_info:
        async for _ in err_adapter.stream_chat(
            ProviderContext(),
            ChatCompletionRequest(
                model="gpt-4o-mini",
                messages=[ChatMessage(role="user", content="hi")],
                stream=True,
            ),
        ):
            pass
    assert exc_info.value.retry_after == 3.0
