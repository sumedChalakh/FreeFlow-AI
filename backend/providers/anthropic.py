"""Anthropic provider adapter for FreeFlow AI.

Native implementation targeting the Anthropic Messages API (https://api.anthropic.com/v1).
Translates OpenAI chat models to Anthropic's wire format (system parameter extraction,
required max_tokens, input_tokens/output_tokens usage normalization, and error taxonomy).
"""

import contextlib
import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx
from pydantic import SecretStr

from .auth import HeaderApiKeyAuth, MissingAuth, ProviderAuth
from .base import (
    ChatChoice,
    ChatCompletionRequest,
    ChatCompletionResponse,
    ChatMessage,
    ChatStreamChunk,
    ConnectionHealth,
    ModelCapability,
    ProviderAdapter,
    ProviderContext,
    ProviderModel,
    UsageInfo,
)
from .errors import (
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

_KNOWN_CLAUDE_MODELS: dict[str, dict[str, Any]] = {
    "claude-3-5-sonnet-20241022": {
        "display_name": "Claude 3.5 Sonnet",
        "context_window": 200000,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": True,
    },
    "claude-3-5-haiku-20241022": {
        "display_name": "Claude 3.5 Haiku",
        "context_window": 200000,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": True,
    },
    "claude-3-opus-20240229": {
        "display_name": "Claude 3 Opus",
        "context_window": 200000,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": True,
    },
    "claude-3-sonnet-20240229": {
        "display_name": "Claude 3 Sonnet",
        "context_window": 200000,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": True,
    },
    "claude-3-haiku-20240307": {
        "display_name": "Claude 3 Haiku",
        "context_window": 200000,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": True,
    },
}

_STOP_REASON_MAP: dict[str, str] = {
    "end_turn": "stop",
    "max_tokens": "length",
    "stop_sequence": "stop",
    "tool_use": "tool_calls",
}


class AnthropicAdapter(ProviderAdapter):
    """Native adapter for Anthropic Claude inference endpoints."""

    supports_streaming: bool = True

    def __init__(
        self,
        api_key: str | SecretStr | None = None,
        default_base_url: str = "https://api.anthropic.com/v1",
        default_auth: ProviderAuth | None = None,
        anthropic_version: str = "2023-06-01",
        default_max_tokens: int = 4096,
        extra_headers: dict[str, str] | None = None,
        http_client: httpx.AsyncClient | None = None,
        owns_http_client: bool | None = None,
    ) -> None:
        self._default_base_url = default_base_url.rstrip("/")
        self._anthropic_version = anthropic_version
        self.default_max_tokens = default_max_tokens
        self._extra_headers = extra_headers or {}
        self._http_client = http_client
        self._owns_http_client = (
            owns_http_client if owns_http_client is not None else (http_client is None)
        )
        self.is_local = False

        if default_auth is not None:
            self._default_auth = default_auth
        elif api_key is not None:
            token = api_key if isinstance(api_key, SecretStr) else SecretStr(api_key)
            self._default_auth = HeaderApiKeyAuth(header_name="x-api-key", api_key=token)
        else:
            self._default_auth = MissingAuth(
                provider_id="anthropic",
                message="Anthropic API key not configured",
            )

    @property
    def adapter_id(self) -> str:
        return "anthropic"

    @property
    def default_auth(self) -> ProviderAuth:
        return self._default_auth

    def _resolve_base_url(self, context: ProviderContext) -> str:
        if context.base_url:
            return context.base_url.rstrip("/")
        return self._default_base_url

    def _resolve_auth(self, context: ProviderContext) -> ProviderAuth:
        if context.auth is not None:
            return context.auth
        return self._default_auth

    def _build_headers(self, context: ProviderContext) -> dict[str, str]:
        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "anthropic-version": self._anthropic_version,
        }
        headers.update(self._extra_headers)
        headers.update(context.extra_headers)
        return headers

    def _create_client(self, context: ProviderContext) -> tuple[httpx.AsyncClient, bool]:
        if self._http_client is not None:
            return self._http_client, False
        return httpx.AsyncClient(timeout=context.timeout_seconds), True

    async def aclose(self) -> None:
        """Close underlying HTTP client if owned."""
        if self._http_client is not None and self._owns_http_client:
            await self._http_client.aclose()

    async def test_connection(self, context: ProviderContext) -> ConnectionHealth:
        """Probe Anthropic connectivity and credential validity."""
        auth = self._resolve_auth(context)
        if not auth.has_credentials:
            return ConnectionHealth(
                healthy=False,
                message=f"Credentials not configured for provider {self.adapter_id!r}",
                latency_ms=0.0,
            )

        client, should_close = self._create_client(context)
        start_time = time.perf_counter()
        base_url = self._resolve_base_url(context)
        url = f"{base_url}/models"

        try:
            req = client.build_request("GET", url, headers=self._build_headers(context))
            req = await auth.apply(req)
            resp = await client.send(req)
            latency_ms = round((time.perf_counter() - start_time) * 1000, 2)

            if resp.status_code == 200:
                return ConnectionHealth(
                    healthy=True,
                    message="Anthropic API connection verified",
                    latency_ms=latency_ms,
                )
            if resp.status_code in (401, 403):
                return ConnectionHealth(
                    healthy=False,
                    message=f"Anthropic auth failed (HTTP {resp.status_code})",
                    latency_ms=latency_ms,
                )
            return ConnectionHealth(
                healthy=False,
                message=f"Anthropic returned HTTP {resp.status_code}",
                latency_ms=latency_ms,
            )
        except (httpx.ConnectError, httpx.NetworkError) as exc:
            latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
            return ConnectionHealth(
                healthy=False,
                message=f"Cannot reach Anthropic at {base_url}: {exc}",
                latency_ms=latency_ms,
            )
        except httpx.TimeoutException:
            latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
            return ConnectionHealth(
                healthy=False,
                message=f"Connection to Anthropic timed out after {context.timeout_seconds}s",
                latency_ms=latency_ms,
            )
        except Exception as exc:
            latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
            return ConnectionHealth(
                healthy=False,
                message=f"Unexpected error probing Anthropic: {exc}",
                latency_ms=latency_ms,
            )
        finally:
            if should_close:
                await client.aclose()

    async def list_models(self, context: ProviderContext) -> list[ProviderModel]:
        """Discover Anthropic models via /v1/models with pagination."""
        auth = self._resolve_auth(context)
        if not auth.has_credentials:
            raise AuthenticationError(
                f"Credentials not configured for provider {self.adapter_id!r}",
                provider_id=self.adapter_id,
            )

        client, should_close = self._create_client(context)
        base_url = self._resolve_base_url(context)
        headers = self._build_headers(context)
        models: list[ProviderModel] = []
        after_id: str | None = None
        has_more = True

        try:
            while has_more:
                url = f"{base_url}/models"
                params: dict[str, str] = {}
                if after_id:
                    params["after_id"] = after_id
                req = client.build_request("GET", url, headers=headers, params=params)
                req = await auth.apply(req)
                resp = await client.send(req)

                if resp.status_code >= 400:
                    self._handle_anthropic_error(resp)

                try:
                    data = resp.json()
                except Exception as exc:
                    raise MalformedResponseError(
                        f"Invalid JSON in Anthropic model discovery: {exc}",
                        provider_id=self.adapter_id,
                    ) from exc

                items = data.get("data")
                if not isinstance(items, list):
                    raise MalformedResponseError(
                        "Anthropic model discovery missing 'data' list",
                        provider_id=self.adapter_id,
                    )

                models.extend(self._parse_models_response(items))
                has_more = bool(data.get("has_more", False))
                if has_more:
                    last_id = data.get("last_id")
                    if not last_id and items:
                        last_id = items[-1].get("id")
                    if not last_id:
                        break
                    after_id = str(last_id)
                else:
                    break

            return models
        except (httpx.ConnectError, httpx.NetworkError) as exc:
            raise ProviderUnavailableError(
                f"Cannot connect to Anthropic: {exc}",
                provider_id=self.adapter_id,
            ) from exc
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                f"Anthropic request timed out after {context.timeout_seconds}s",
                provider_id=self.adapter_id,
            ) from exc
        finally:
            if should_close:
                await client.aclose()

    def _parse_models_response(self, items: list[dict[str, Any]]) -> list[ProviderModel]:
        models: list[ProviderModel] = []
        for item in items:
            model_id = item.get("id")
            if not model_id or not isinstance(model_id, str):
                continue
            display_name = item.get("display_name") or model_id
            caps = self._detect_model_capabilities(model_id)
            models.append(
                ProviderModel(
                    id=model_id,
                    provider_id=self.adapter_id,
                    display_name=display_name,
                    capabilities=caps,
                    is_curated=False,
                )
            )
        return models

    def _detect_model_capabilities(self, model_id: str) -> ModelCapability:
        norm_id = model_id.lower()
        for prefix, caps in _KNOWN_CLAUDE_MODELS.items():
            if norm_id == prefix or norm_id.startswith(f"{prefix}-"):
                return ModelCapability(
                    supports_streaming=caps.get("supports_streaming", True),
                    supports_tools=caps.get("supports_tools", True),
                    supports_vision=caps.get("supports_vision", True),
                    context_window=caps.get("context_window", 200000),
                )

        supports_vision = "claude-3" in norm_id
        return ModelCapability(
            supports_streaming=True,
            supports_tools="claude" in norm_id,
            supports_vision=supports_vision,
            context_window=200000 if "claude" in norm_id else None,
        )

    def _get_curated_models(self, context: ProviderContext) -> list[ProviderModel]:
        """Curated list of standard Anthropic models."""
        models: list[ProviderModel] = []
        for model_id, caps in _KNOWN_CLAUDE_MODELS.items():
            models.append(
                ProviderModel(
                    id=model_id,
                    provider_id=self.adapter_id,
                    display_name=caps.get("display_name", model_id),
                    capabilities=ModelCapability(
                        supports_streaming=caps.get("supports_streaming", True),
                        supports_tools=caps.get("supports_tools", True),
                        supports_vision=caps.get("supports_vision", True),
                        context_window=caps.get("context_window", 200000),
                    ),
                    is_curated=True,
                )
            )
        return models

    def _build_anthropic_payload(self, request: ChatCompletionRequest) -> dict[str, Any]:
        """Translate OpenAI chat request to Anthropic Messages wire format."""
        system_parts: list[str] = []
        conversation: list[dict[str, str]] = []

        for msg in request.messages:
            if msg.role == "system":
                if msg.content:
                    system_parts.append(msg.content)
                continue

            if msg.role not in ("user", "assistant"):
                raise InvalidRequestError(
                    f"Unsupported message role {msg.role!r} for Anthropic adapter",
                    provider_id=self.adapter_id,
                )

            # Anthropic Messages API rejects empty content with 400
            content = msg.content if msg.content.strip() else " "

            # Merge consecutive turns of the same role to respect strict alternating order
            if conversation and conversation[-1]["role"] == msg.role:
                conversation[-1]["content"] += f"\n\n{content}"
            else:
                conversation.append({"role": msg.role, "content": content})

        # Anthropic REQUIRES max_tokens
        max_tokens = request.max_tokens or self.default_max_tokens

        payload: dict[str, Any] = {
            "model": request.model,
            "messages": conversation,
            "max_tokens": max_tokens,
        }

        if system_parts:
            payload["system"] = "\n\n".join(system_parts)

        if request.temperature is not None:
            payload["temperature"] = request.temperature
        if request.top_p is not None:
            payload["top_p"] = request.top_p
        if request.stop is not None:
            if isinstance(request.stop, str):
                payload["stop_sequences"] = [request.stop]
            else:
                payload["stop_sequences"] = list(request.stop)

        return payload

    async def complete_chat(
        self, context: ProviderContext, request: ChatCompletionRequest
    ) -> ChatCompletionResponse:
        """Send chat completion request to Anthropic /messages endpoint."""
        auth = self._resolve_auth(context)
        if not auth.has_credentials:
            raise AuthenticationError(
                f"Credentials not configured for provider {self.adapter_id!r}",
                provider_id=self.adapter_id,
            )

        client, should_close = self._create_client(context)
        base_url = self._resolve_base_url(context)
        url = f"{base_url}/messages"
        payload = self._build_anthropic_payload(request)

        try:
            req = client.build_request(
                "POST", url, headers=self._build_headers(context), json=payload
            )
            req = await auth.apply(req)
            resp = await client.send(req)

            if resp.status_code >= 400:
                self._handle_anthropic_error(resp)

            return self._parse_anthropic_response(resp.json())
        except (httpx.ConnectError, httpx.NetworkError) as exc:
            raise ProviderUnavailableError(
                f"Cannot connect to Anthropic: {exc}",
                provider_id=self.adapter_id,
            ) from exc
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                f"Anthropic request timed out after {context.timeout_seconds}s",
                provider_id=self.adapter_id,
            ) from exc
        finally:
            if should_close:
                await client.aclose()

    async def stream_chat(
        self, context: ProviderContext, request: ChatCompletionRequest
    ) -> AsyncIterator[ChatStreamChunk]:
        """Stream chat completion tokens from Anthropic Messages SSE endpoint."""
        auth = self._resolve_auth(context)
        if not auth.has_credentials:
            raise AuthenticationError(
                f"Credentials not configured for provider {self.adapter_id!r}",
                provider_id=self.adapter_id,
            )

        client, should_close = self._create_client(context)
        base_url = self._resolve_base_url(context)
        url = f"{base_url}/messages"
        payload = self._build_anthropic_payload(request)
        payload["stream"] = True
        response: httpx.Response | None = None
        stream_id = "msg-stream"
        model_id = request.model
        first_chunk = True

        try:
            req = client.build_request(
                "POST", url, headers=self._build_headers(context), json=payload
            )
            req = await auth.apply(req)
            response = await client.send(req, stream=True)

            if response.status_code >= 400:
                await response.aread()
                self._handle_anthropic_error(response)

            async for raw_line in response.aiter_lines():
                line = raw_line.strip()
                if not line or not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    data = json.loads(data_str)
                except json.JSONDecodeError as exc:
                    raise MalformedResponseError(
                        f"Invalid JSON in Anthropic SSE stream: {exc}",
                        provider_id=self.adapter_id,
                    ) from exc

                ev_type = data.get("type")
                if ev_type == "message_start":
                    msg_obj = data.get("message")
                    if isinstance(msg_obj, dict):
                        stream_id = str(msg_obj.get("id") or stream_id)
                        model_id = str(msg_obj.get("model") or model_id)
                    continue
                if ev_type == "content_block_delta":
                    delta = data.get("delta")
                    if isinstance(delta, dict) and delta.get("type") == "text_delta":
                        text = str(delta.get("text") or "")
                        yield ChatStreamChunk(
                            id=stream_id,
                            provider_id=self.adapter_id,
                            model=model_id,
                            delta_content=text,
                            delta_role="assistant" if first_chunk else None,
                        )
                        first_chunk = False
                elif ev_type == "message_delta":
                    delta = data.get("delta")
                    raw_stop = delta.get("stop_reason") if isinstance(delta, dict) else None
                    finish_reason = (
                        _STOP_REASON_MAP.get(str(raw_stop), "stop") if raw_stop else None
                    )
                    raw_usage = data.get("usage")
                    usage: UsageInfo | None = None
                    if isinstance(raw_usage, dict):
                        p_tok = raw_usage.get("input_tokens")
                        c_tok = raw_usage.get("output_tokens")
                        t_tok = p_tok + c_tok if (p_tok is not None and c_tok is not None) else None
                        usage = UsageInfo(
                            prompt_tokens=p_tok,
                            completion_tokens=c_tok,
                            total_tokens=t_tok,
                        )
                    if finish_reason is not None or usage is not None:
                        yield ChatStreamChunk(
                            id=stream_id,
                            provider_id=self.adapter_id,
                            model=model_id,
                            finish_reason=finish_reason,
                            usage=usage,
                        )
                elif ev_type == "message_stop":
                    break
        except (httpx.ConnectError, httpx.NetworkError) as exc:
            raise ProviderUnavailableError(
                f"Cannot connect to Anthropic: {exc}",
                provider_id=self.adapter_id,
            ) from exc
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                f"Anthropic request timed out after {context.timeout_seconds}s",
                provider_id=self.adapter_id,
            ) from exc
        finally:
            if response is not None:
                with contextlib.suppress(Exception):
                    await response.aclose()
            if should_close:
                with contextlib.suppress(Exception):
                    await client.aclose()

    def _handle_anthropic_error(self, response: httpx.Response) -> None:
        """Map Anthropic error JSON to ProviderError taxonomy."""
        try:
            data = response.json()
            err_dict = data.get("error", {})
            err_type = err_dict.get("type", "")
            message = err_dict.get("message") or f"HTTP {response.status_code} from Anthropic"
        except Exception:
            data = {}
            err_type = ""
            message = response.text[:300] or f"HTTP {response.status_code} from Anthropic"

        retry_after: float | None = None
        if "Retry-After" in response.headers:
            with contextlib.suppress(ValueError):
                retry_after = float(response.headers["Retry-After"])

        if response.status_code == 401 or err_type == "authentication_error":
            raise AuthenticationError(
                message, provider_id=self.adapter_id, status_code=401, details=data
            )
        if response.status_code == 403 or err_type == "permission_error":
            raise PermissionError(
                message, provider_id=self.adapter_id, status_code=403, details=data
            )
        if response.status_code == 404 or err_type == "not_found_error":
            raise ModelNotFoundError(
                message, provider_id=self.adapter_id, status_code=404, details=data
            )
        if response.status_code == 429 or err_type == "rate_limit_error":
            raise RateLimitError(
                message,
                provider_id=self.adapter_id,
                status_code=429,
                retry_after=retry_after,
                details=data,
            )
        if response.status_code == 400:
            if (
                "prompt exceeds" in message.lower()
                or "context" in message.lower()
                or "too many tokens" in message.lower()
            ):
                raise ContextLengthError(
                    message, provider_id=self.adapter_id, status_code=400, details=data
                )
            raise InvalidRequestError(
                message, provider_id=self.adapter_id, status_code=400, details=data
            )
        if response.status_code in (500, 502, 503, 504, 529) or err_type == "overloaded_error":
            raise ProviderUnavailableError(
                message,
                provider_id=self.adapter_id,
                status_code=response.status_code,
                retry_after=retry_after,
                details=data,
            )

        raise InvalidRequestError(
            message, provider_id=self.adapter_id, status_code=response.status_code, details=data
        )

    def _parse_anthropic_response(self, data: dict[str, Any]) -> ChatCompletionResponse:
        """Parse Anthropic message response into standard ChatCompletionResponse."""
        response_id = data.get("id") or "msg-unknown"
        model_id = data.get("model") or "claude"

        content_blocks = data.get("content")
        if not isinstance(content_blocks, list):
            raise MalformedResponseError(
                "Anthropic response missing content blocks array",
                provider_id=self.adapter_id,
                details=data,
            )

        text_content = ""
        for block in content_blocks:
            if isinstance(block, dict) and block.get("type") == "text":
                text_content += block.get("text", "")

        raw_stop = data.get("stop_reason")
        finish_reason = _STOP_REASON_MAP.get(str(raw_stop), "stop") if raw_stop else "stop"

        usage: UsageInfo | None = None
        raw_usage = data.get("usage")
        if isinstance(raw_usage, dict):
            prompt_tokens = raw_usage.get("input_tokens")
            completion_tokens = raw_usage.get("output_tokens")
            total_tokens = None
            if prompt_tokens is not None and completion_tokens is not None:
                total_tokens = prompt_tokens + completion_tokens

            usage = UsageInfo(
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
            )

        return ChatCompletionResponse(
            id=response_id,
            provider_id=self.adapter_id,
            model=model_id,
            choices=[
                ChatChoice(
                    index=0,
                    message=ChatMessage(role="assistant", content=text_content),
                    finish_reason=finish_reason,
                )
            ],
            created_at=int(time.time()),
            usage=usage,
        )
