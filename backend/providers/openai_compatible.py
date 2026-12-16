"""Reusable OpenAI-compatible provider adapter for FreeFlow AI.

Provides shared HTTP transport, request-oriented authentication application,
model discovery, chat completions, honest token usage normalization,
and extensible error handling hooks without provider-specific conditional branching.
"""

import contextlib
import json
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
from pydantic import SecretStr

from .auth import BearerTokenAuth, HeaderApiKeyAuth, NoAuth, ProviderAuth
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
    ErrorCategory,
    InvalidRequestError,
    MalformedResponseError,
    ModelNotFoundError,
    PermissionError,
    ProviderError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitError,
)


class OpenAICompatibleAdapter(ProviderAdapter):
    """Template-method adapter for services implementing the OpenAI REST specification.

    Subclasses customize default base URLs, paths, extra headers, model parsing,
    and error mappings via class attributes or overridden hooks without procedural branching.
    """

    default_base_url: str = "https://api.openai.com/v1"
    chat_path: str = "/chat/completions"
    models_path: str | None = "/models"
    health_probe_path: str | None = None
    supports_streaming: bool = True

    def __init__(
        self,
        adapter_id: str,
        *,
        default_base_url: str | None = None,
        default_auth: ProviderAuth | None = None,
        api_key: str | SecretStr | None = None,
        auth_header: str | None = None,
        extra_headers: dict[str, str] | None = None,
        http_client: httpx.AsyncClient | None = None,
        owns_http_client: bool | None = None,
        is_local: bool = False,
    ) -> None:
        self._adapter_id = adapter_id
        self._default_base_url = (default_base_url or self.default_base_url).rstrip("/")
        clean_header = auth_header.strip() if auth_header and auth_header.strip() else None
        if default_auth is not None:
            self._default_auth = default_auth
        elif api_key is not None:
            secret = api_key if isinstance(api_key, SecretStr) else SecretStr(api_key)
            if clean_header and clean_header.lower() != "authorization":
                self._default_auth = HeaderApiKeyAuth(header_name=clean_header, api_key=secret)
            else:
                self._default_auth = BearerTokenAuth(token=secret)
        else:
            self._default_auth = NoAuth()
        self._protected_header = clean_header.lower() if clean_header else "authorization"
        self._extra_headers = extra_headers or {}
        self._http_client = http_client
        # Injected clients are NOT owned by default unless explicitly requested
        self._owns_http_client = (
            owns_http_client if owns_http_client is not None else (http_client is None)
        )
        self.is_local = is_local

    @property
    def adapter_id(self) -> str:
        return self._adapter_id

    @property
    def default_auth(self) -> ProviderAuth:
        return self._default_auth

    def _resolve_base_url(self, context: ProviderContext) -> str:
        if context.base_url:
            return context.base_url.rstrip("/")
        return self._default_base_url

    def _resolve_auth(self, context: ProviderContext) -> ProviderAuth:
        """Resolve effective auth strategy.

        If context explicitly specifies auth (including NoAuth), it is respected.
        Only if context.auth is None does the adapter fall back to default_auth.
        """
        if context.auth is not None:
            return context.auth
        return self._default_auth

    def _build_headers(self, context: ProviderContext) -> dict[str, str]:
        headers: dict[str, str] = {"Content-Type": "application/json"}
        headers.update(self._extra_headers)
        for k, v in context.extra_headers.items():
            if k.lower() in {"authorization", self._protected_header}:
                continue
            headers[k] = v
        return headers

    def _create_client(self, context: ProviderContext) -> tuple[httpx.AsyncClient, bool]:
        """Obtain an HTTP client and specify whether caller must close it after the call."""
        if self._http_client is not None:
            return self._http_client, False
        return httpx.AsyncClient(timeout=context.timeout_seconds), True

    async def test_connection(self, context: ProviderContext) -> ConnectionHealth:
        """Probe provider connectivity and authentication."""
        auth = self._resolve_auth(context)
        if not auth.has_credentials:
            return ConnectionHealth(
                healthy=False,
                message=f"Credentials not configured for provider {self.adapter_id!r}",
                latency_ms=0.0,
            )

        base_url = self._resolve_base_url(context)
        probe_path = self.health_probe_path or self.models_path or "/"
        probe_url = f"{base_url}{probe_path}"
        headers = self._build_headers(context)

        client, should_close = self._create_client(context)
        start_time = time.perf_counter()
        try:
            req = client.build_request("GET", probe_url, headers=headers)
            req = await auth.apply(req)
            try:
                response = await client.send(req)
            finally:
                if should_close:
                    await client.aclose()

            latency_ms = round((time.perf_counter() - start_time) * 1000, 2)

            if response.status_code in (200, 204):
                return ConnectionHealth(
                    healthy=True,
                    message=f"{self.adapter_id.capitalize()} is operational",
                    latency_ms=latency_ms,
                )
            if response.status_code in (401, 403):
                msg = f"{self.adapter_id.capitalize()} auth failed (HTTP {response.status_code})"
                return ConnectionHealth(
                    healthy=False,
                    message=msg,
                    latency_ms=latency_ms,
                )
            return ConnectionHealth(
                healthy=False,
                message=f"{self.adapter_id.capitalize()} returned HTTP {response.status_code}",
                latency_ms=latency_ms,
            )
        except (httpx.ConnectError, httpx.NetworkError) as exc:
            latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
            return ConnectionHealth(
                healthy=False,
                message=f"Cannot reach {self.adapter_id} at {base_url}: {exc}",
                latency_ms=latency_ms,
            )
        except httpx.TimeoutException:
            latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
            msg = f"Connection to {self.adapter_id} timed out after {context.timeout_seconds}s"
            return ConnectionHealth(
                healthy=False,
                message=msg,
                latency_ms=latency_ms,
            )
        except Exception as exc:
            latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
            return ConnectionHealth(
                healthy=False,
                message=f"Unexpected error probing {self.adapter_id}: {exc}",
                latency_ms=latency_ms,
            )

    async def list_models(self, context: ProviderContext) -> list[ProviderModel]:
        """Discover models via the provider's models endpoint or curated fallback."""
        if self.models_path is None:
            curated = self._get_curated_models(context)
            if curated:
                return curated
            raise ProviderError(
                f"Model discovery is not supported by provider {self.adapter_id!r}",
                category=ErrorCategory.UNSUPPORTED,
                provider_id=self.adapter_id,
            )

        auth = self._resolve_auth(context)
        if not auth.has_credentials:
            raise AuthenticationError(
                f"Credentials not configured for provider {self.adapter_id!r}",
                provider_id=self.adapter_id,
            )

        base_url = self._resolve_base_url(context)
        url = f"{base_url}{self.models_path}"
        headers = self._build_headers(context)

        client, should_close = self._create_client(context)
        try:
            req = client.build_request("GET", url, headers=headers)
            req = await auth.apply(req)
            try:
                response = await client.send(req)
            finally:
                if should_close:
                    await client.aclose()

            if response.status_code >= 400:
                self._handle_error_response(response)

            try:
                data = response.json()
            except Exception as exc:
                raise MalformedResponseError(
                    f"Invalid JSON returned from {self.adapter_id} model discovery: {exc}",
                    provider_id=self.adapter_id,
                ) from exc

            return self._parse_models_response(data)

        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                f"Timeout discovering models from {self.adapter_id} at {base_url}",
                provider_id=self.adapter_id,
            ) from exc
        except (httpx.ConnectError, httpx.NetworkError) as exc:
            raise ProviderUnavailableError(
                f"Network error connecting to {self.adapter_id} at {base_url}: {exc}",
                provider_id=self.adapter_id,
            ) from exc
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderUnavailableError(
                f"Unexpected error during {self.adapter_id} model discovery: {exc}",
                provider_id=self.adapter_id,
            ) from exc

    async def complete_chat(
        self,
        context: ProviderContext,
        request: ChatCompletionRequest,
    ) -> ChatCompletionResponse:
        """Execute a non-streaming chat completion."""
        auth = self._resolve_auth(context)
        if not auth.has_credentials:
            raise AuthenticationError(
                f"Credentials not configured for provider {self.adapter_id!r}",
                provider_id=self.adapter_id,
            )

        base_url = self._resolve_base_url(context)
        url = f"{base_url}{self.chat_path}"
        headers = self._build_headers(context)
        payload = self._build_chat_payload(request)

        client, should_close = self._create_client(context)
        try:
            req = client.build_request("POST", url, json=payload, headers=headers)
            req = await auth.apply(req)
            try:
                response = await client.send(req)
            finally:
                if should_close:
                    await client.aclose()

            if response.status_code >= 400:
                self._handle_error_response(response)

            try:
                data = response.json()
            except Exception as exc:
                raise MalformedResponseError(
                    f"Invalid JSON in chat completion response from {self.adapter_id}: {exc}",
                    provider_id=self.adapter_id,
                ) from exc

            return self._parse_chat_response(data)

        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                f"Timeout during chat completion from {self.adapter_id} at {base_url}",
                provider_id=self.adapter_id,
            ) from exc
        except (httpx.ConnectError, httpx.NetworkError) as exc:
            raise ProviderUnavailableError(
                f"Network error communicating with {self.adapter_id} at {base_url}: {exc}",
                provider_id=self.adapter_id,
            ) from exc
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderUnavailableError(
                f"Unexpected error during {self.adapter_id} chat completion: {exc}",
                provider_id=self.adapter_id,
            ) from exc

    async def stream_chat(
        self,
        context: ProviderContext,
        request: ChatCompletionRequest,
    ) -> AsyncIterator[ChatStreamChunk]:
        """Execute an SSE streaming chat completion against an OpenAI-compatible endpoint."""
        auth = self._resolve_auth(context)
        if not auth.has_credentials:
            raise AuthenticationError(
                f"Credentials not configured for provider {self.adapter_id!r}",
                provider_id=self.adapter_id,
            )

        base_url = self._resolve_base_url(context)
        url = f"{base_url}{self.chat_path}"
        headers = self._build_headers(context)
        payload = self._build_chat_payload(request.model_copy(update={"stream": True}))

        client, should_close = self._create_client(context)
        response: httpx.Response | None = None
        fallback_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
        try:
            req = client.build_request("POST", url, json=payload, headers=headers)
            req = await auth.apply(req)
            response = await client.send(req, stream=True)

            if response.status_code >= 400:
                await response.aread()
                self._handle_error_response(response)

            async for raw_line in response.aiter_lines():
                line = raw_line.strip()
                if not line or line.startswith(":"):
                    continue
                if not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    data = json.loads(data_str)
                except json.JSONDecodeError as exc:
                    raise MalformedResponseError(
                        f"Invalid JSON in SSE stream from {self.adapter_id}: {exc}",
                        provider_id=self.adapter_id,
                    ) from exc

                chunk = self._parse_stream_chunk(data, request.model, fallback_id)
                if chunk is not None:
                    yield chunk

        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                f"Timeout during streaming chat completion from {self.adapter_id} at {base_url}",
                provider_id=self.adapter_id,
            ) from exc
        except (httpx.ConnectError, httpx.NetworkError) as exc:
            raise ProviderUnavailableError(
                f"Network error streaming from {self.adapter_id} at {base_url}: {exc}",
                provider_id=self.adapter_id,
            ) from exc
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderUnavailableError(
                f"Unexpected error during {self.adapter_id} streaming chat: {exc}",
                provider_id=self.adapter_id,
            ) from exc
        finally:
            if response is not None:
                with contextlib.suppress(Exception):
                    await response.aclose()
            if should_close:
                with contextlib.suppress(Exception):
                    await client.aclose()

    def _parse_stream_chunk(
        self,
        data: dict[str, Any],
        requested_model: str,
        fallback_id: str,
    ) -> ChatStreamChunk | None:
        """Parse an OpenAI-format SSE JSON event into a ChatStreamChunk."""
        if not isinstance(data, dict):
            raise MalformedResponseError(
                f"Provider {self.adapter_id!r} emitted non-object SSE chunk",
                provider_id=self.adapter_id,
            )
        if isinstance(data.get("error"), dict):
            err_obj = data["error"]
            msg = err_obj.get("message") or f"Upstream stream error from {self.adapter_id}"
            raise ProviderUnavailableError(msg, provider_id=self.adapter_id, details=data)

        choices = data.get("choices")
        delta_content = ""
        delta_role: str | None = None
        finish_reason: str | None = None
        if isinstance(choices, list) and choices:
            first = choices[0] if isinstance(choices[0], dict) else {}
            raw_delta = first.get("delta")
            delta: dict[str, Any] = raw_delta if isinstance(raw_delta, dict) else {}
            raw_content = delta.get("content")
            if isinstance(raw_content, str):
                delta_content = raw_content
            raw_role = delta.get("role")
            if isinstance(raw_role, str):
                delta_role = raw_role
            raw_finish = first.get("finish_reason")
            if isinstance(raw_finish, str):
                finish_reason = raw_finish

        usage_data = data.get("usage")
        usage: UsageInfo | None = None
        if isinstance(usage_data, dict):
            p_tok = usage_data.get("prompt_tokens")
            c_tok = usage_data.get("completion_tokens")
            t_tok = usage_data.get("total_tokens")
            usage = UsageInfo(
                prompt_tokens=int(p_tok) if p_tok is not None else None,
                completion_tokens=int(c_tok) if c_tok is not None else None,
                total_tokens=int(t_tok) if t_tok is not None else None,
                is_estimated=False,
            )

        if not delta_content and delta_role is None and finish_reason is None and usage is None:
            return None

        created_at = data.get("created")
        return ChatStreamChunk(
            id=str(data.get("id") or fallback_id),
            provider_id=self.adapter_id,
            model=str(data.get("model") or requested_model),
            delta_content=delta_content,
            delta_role=delta_role,
            finish_reason=finish_reason,
            usage=usage,
            created_at=created_at if isinstance(created_at, int) else int(time.time()),
        )

    async def aclose(self) -> None:
        """Close HTTP client resources if owned by this adapter."""
        if self._http_client is not None and self._owns_http_client:
            with contextlib.suppress(Exception):
                await self._http_client.aclose()

    # --- Overridable Hooks for Subclasses ---

    def _get_curated_models(self, context: ProviderContext) -> list[ProviderModel]:
        """Hook for providers that supply a static or curated catalog."""
        return []

    def _is_chat_model(self, model_id: str, raw_item: dict[str, Any]) -> bool:
        """Hook to filter non-chat, embedding, or audio models from discovery."""
        return True

    def _detect_model_capabilities(
        self, model_id: str, raw_item: dict[str, Any]
    ) -> ModelCapability:
        """Hook to extract or estimate capabilities for a model deployment."""
        norm_id = model_id.lower()
        supports_vision = any(kw in norm_id for kw in ("vision", "vl", "4o", "gemini", "claude"))
        supports_tools = any(
            kw in norm_id for kw in ("gpt", "claude", "mistral", "qwen", "llama-3")
        )

        context_window = raw_item.get("context_window") or raw_item.get("context_length")
        if context_window is not None:
            try:
                context_window = int(context_window)
            except (ValueError, TypeError):
                context_window = None

        return ModelCapability(
            supports_streaming=True,
            supports_tools=supports_tools,
            supports_vision=supports_vision,
            context_window=context_window,
        )

    def _parse_models_response(self, data: dict[str, Any]) -> list[ProviderModel]:
        """Parse standard OpenAI /v1/models response {"data": [...]} into ProviderModel list."""
        raw_models = data.get("data")
        if raw_models is None:
            raw_models = data.get("models")

        if not isinstance(raw_models, list):
            raise MalformedResponseError(
                f"Provider {self.adapter_id!r} model discovery response missing 'data' list",
                provider_id=self.adapter_id,
            )

        models: list[ProviderModel] = []
        for item in raw_models:
            if not isinstance(item, dict):
                continue
            model_id = item.get("id") or item.get("name")
            if not model_id or not isinstance(model_id, str):
                continue
            if not self._is_chat_model(model_id, item):
                continue

            caps = self._detect_model_capabilities(model_id, item)
            models.append(
                ProviderModel(
                    id=model_id,
                    provider_id=self.adapter_id,
                    display_name=item.get("display_name") or model_id,
                    capabilities=caps,
                    is_local=self.is_local,
                )
            )
        return models

    def _build_chat_payload(self, request: ChatCompletionRequest) -> dict[str, Any]:
        """Build standard OpenAI /v1/chat/completions JSON payload."""
        payload: dict[str, Any] = {
            "model": request.model,
            "messages": [msg.model_dump(exclude_none=True) for msg in request.messages],
            "stream": request.stream,
        }
        if request.max_tokens is not None:
            payload["max_tokens"] = request.max_tokens
        if request.temperature is not None:
            payload["temperature"] = request.temperature
        if request.top_p is not None:
            payload["top_p"] = request.top_p
        if request.stop is not None:
            payload["stop"] = request.stop
        return payload

    def _parse_chat_response(self, data: dict[str, Any]) -> ChatCompletionResponse:
        """Parse standard OpenAI /v1/chat/completions JSON response."""
        response_id = data.get("id") or f"chatcmpl-{uuid.uuid4().hex[:12]}"
        model_id = data.get("model") or "unknown"

        raw_choices = data.get("choices")
        if not isinstance(raw_choices, list) or not raw_choices:
            raise MalformedResponseError(
                f"Provider {self.adapter_id!r} response missing 'choices' array",
                provider_id=self.adapter_id,
            )

        choices: list[ChatChoice] = []
        for choice_data in raw_choices:
            if not isinstance(choice_data, dict):
                continue
            msg_data = choice_data.get("message", {})
            choice_idx = choice_data.get("index", 0)
            finish_reason = choice_data.get("finish_reason", "stop")

            choices.append(
                ChatChoice(
                    index=choice_idx,
                    message=ChatMessage(
                        role=msg_data.get("role", "assistant"),
                        content=msg_data.get("content", ""),
                        name=msg_data.get("name"),
                    ),
                    finish_reason=finish_reason,
                )
            )

        if not choices:
            raise MalformedResponseError(
                f"Provider {self.adapter_id!r} response contained no valid choices",
                provider_id=self.adapter_id,
            )

        usage_data = data.get("usage")
        usage: UsageInfo | None = None
        if isinstance(usage_data, dict):
            prompt_tokens = usage_data.get("prompt_tokens")
            completion_tokens = usage_data.get("completion_tokens")
            total_tokens = usage_data.get("total_tokens")

            usage = UsageInfo(
                prompt_tokens=int(prompt_tokens) if prompt_tokens is not None else None,
                completion_tokens=(
                    int(completion_tokens) if completion_tokens is not None else None
                ),
                total_tokens=int(total_tokens) if total_tokens is not None else None,
                is_estimated=False,
            )

        created_at = data.get("created")
        if not isinstance(created_at, int):
            created_at = int(time.time())

        return ChatCompletionResponse(
            id=response_id,
            provider_id=self.adapter_id,
            model=model_id,
            choices=choices,
            created_at=created_at,
            usage=usage,
        )

    def _handle_error_response(self, response: httpx.Response) -> None:
        """Extract error envelope and delegate to _normalize_error."""
        try:
            data = response.json()
            err_obj = data.get("error", {})
            if isinstance(err_obj, dict):
                message = (
                    err_obj.get("message")
                    or f"HTTP {response.status_code} error from {self.adapter_id}"
                )
                err_type = err_obj.get("type")
                err_code = err_obj.get("code")
            elif isinstance(err_obj, str):
                message = err_obj
                err_type = None
                err_code = None
            else:
                message = f"HTTP {response.status_code} error from {self.adapter_id}"
                err_type = None
                err_code = None
        except Exception:
            data = {}
            message = (
                response.text[:300] or f"HTTP {response.status_code} error from {self.adapter_id}"
            )
            err_type = None
            err_code = None

        retry_after: float | None = None
        if "Retry-After" in response.headers:
            try:
                retry_after = float(response.headers["Retry-After"])
            except ValueError:
                retry_after = None

        self._normalize_error(
            status_code=response.status_code,
            message=message,
            err_type=err_type,
            err_code=str(err_code) if err_code is not None else None,
            retry_after=retry_after,
            details=data if isinstance(data, dict) else {},
        )

    def _normalize_error(
        self,
        *,
        status_code: int,
        message: str,
        err_type: str | None,
        err_code: str | None,
        retry_after: float | None,
        details: dict[str, Any],
    ) -> None:
        """Map HTTP status and error details to the FreeFlow AI ProviderError taxonomy."""
        if status_code == 401:
            raise AuthenticationError(
                message,
                provider_id=self.adapter_id,
                status_code=401,
                details=details,
            )
        if status_code == 403:
            raise PermissionError(
                message,
                provider_id=self.adapter_id,
                status_code=403,
                details=details,
            )
        if status_code == 404:
            raise ModelNotFoundError(
                message,
                provider_id=self.adapter_id,
                status_code=404,
                details=details,
            )
        if status_code == 429:
            raise RateLimitError(
                message,
                provider_id=self.adapter_id,
                status_code=429,
                retry_after=retry_after,
                details=details,
            )
        if status_code == 400:
            if (err_code == "context_length_exceeded") or ("context length" in message.lower()):
                raise ContextLengthError(
                    message,
                    provider_id=self.adapter_id,
                    status_code=400,
                    details=details,
                )
            raise InvalidRequestError(
                message,
                provider_id=self.adapter_id,
                status_code=400,
                details=details,
            )
        if status_code >= 500:
            raise ProviderUnavailableError(
                message,
                provider_id=self.adapter_id,
                status_code=status_code,
                retry_after=retry_after,
                details=details,
            )
        raise InvalidRequestError(
            message,
            provider_id=self.adapter_id,
            status_code=status_code,
            details=details,
        )
