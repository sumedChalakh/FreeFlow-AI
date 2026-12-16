"""Google Gemini provider adapter for FreeFlow AI.

Native implementation targeting the Google Gemini generateContent API
(https://generativelanguage.googleapis.com/v1beta).
Translates OpenAI chat models to Gemini's wire format (systemInstruction,
user/model contents roles, finishReason mapping, and usageMetadata normalization).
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

_KNOWN_GEMINI_MODELS: dict[str, dict[str, Any]] = {
    "gemini-1.5-pro": {
        "display_name": "Gemini 1.5 Pro",
        "context_window": 2097152,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": True,
    },
    "gemini-1.5-flash": {
        "display_name": "Gemini 1.5 Flash",
        "context_window": 1048576,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": True,
    },
    "gemini-1.5-flash-8b": {
        "display_name": "Gemini 1.5 Flash-8B",
        "context_window": 1048576,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": True,
    },
    "gemini-2.0-flash": {
        "display_name": "Gemini 2.0 Flash",
        "context_window": 1048576,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": True,
    },
    "gemini-2.0-flash-lite-preview": {
        "display_name": "Gemini 2.0 Flash Lite",
        "context_window": 1048576,
        "supports_streaming": True,
        "supports_tools": True,
        "supports_vision": True,
    },
}

_FINISH_REASON_MAP: dict[str, str] = {
    "STOP": "stop",
    "MAX_TOKENS": "length",
    "SAFETY": "content_filter",
    "RECITATION": "content_filter",
    "OTHER": "stop",
}


class GeminiAdapter(ProviderAdapter):
    """Native adapter for Google Gemini Generative Language endpoints."""

    supports_streaming: bool = True

    def __init__(
        self,
        api_key: str | SecretStr | None = None,
        default_base_url: str = "https://generativelanguage.googleapis.com/v1beta",
        default_auth: ProviderAuth | None = None,
        extra_headers: dict[str, str] | None = None,
        http_client: httpx.AsyncClient | None = None,
        owns_http_client: bool | None = None,
    ) -> None:
        self._default_base_url = default_base_url.rstrip("/")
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
            self._default_auth = HeaderApiKeyAuth(header_name="x-goog-api-key", api_key=token)
        else:
            self._default_auth = MissingAuth(
                provider_id="gemini",
                message="Google Gemini API key not configured",
            )

    @property
    def adapter_id(self) -> str:
        return "gemini"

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
        }
        headers.update(self._extra_headers)
        for k, v in context.extra_headers.items():
            if k.lower() in {"authorization", "x-goog-api-key"}:
                continue
            headers[k] = v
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
        """Probe Gemini connectivity and credentials via /models endpoint."""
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
                    message="Google Gemini API connection verified",
                    latency_ms=latency_ms,
                )
            if resp.status_code in (400, 401, 403):
                return ConnectionHealth(
                    healthy=False,
                    message=f"Gemini auth failed (HTTP {resp.status_code})",
                    latency_ms=latency_ms,
                )
            return ConnectionHealth(
                healthy=False,
                message=f"Gemini returned HTTP {resp.status_code}",
                latency_ms=latency_ms,
            )
        except (httpx.ConnectError, httpx.NetworkError) as exc:
            latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
            return ConnectionHealth(
                healthy=False,
                message=f"Cannot reach Gemini at {base_url}: {exc}",
                latency_ms=latency_ms,
            )
        except httpx.TimeoutException:
            latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
            return ConnectionHealth(
                healthy=False,
                message=f"Connection to Gemini timed out after {context.timeout_seconds}s",
                latency_ms=latency_ms,
            )
        except Exception as exc:
            latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
            return ConnectionHealth(
                healthy=False,
                message=f"Unexpected error probing Gemini: {exc}",
                latency_ms=latency_ms,
            )
        finally:
            if should_close:
                await client.aclose()

    async def list_models(self, context: ProviderContext) -> list[ProviderModel]:
        """Discover Gemini models via /models endpoint with pagination."""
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
        page_token: str | None = None

        try:
            while True:
                url = f"{base_url}/models"
                params: dict[str, str] = {}
                if page_token:
                    params["pageToken"] = page_token
                req = client.build_request("GET", url, headers=headers, params=params)
                req = await auth.apply(req)
                resp = await client.send(req)

                if resp.status_code >= 400:
                    self._handle_gemini_error(resp)

                try:
                    data = resp.json()
                except Exception as exc:
                    raise MalformedResponseError(
                        f"Invalid JSON in Gemini model discovery: {exc}",
                        provider_id=self.adapter_id,
                    ) from exc

                raw_models = data.get("models")
                if not isinstance(raw_models, list):
                    raise MalformedResponseError(
                        "Gemini model discovery response missing 'models' list",
                        provider_id=self.adapter_id,
                    )

                models.extend(self._parse_models_response(raw_models))
                page_token = data.get("nextPageToken")
                if not page_token:
                    break

            return models
        except (httpx.ConnectError, httpx.NetworkError) as exc:
            raise ProviderUnavailableError(
                f"Cannot connect to Gemini: {exc}",
                provider_id=self.adapter_id,
            ) from exc
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                f"Gemini request timed out after {context.timeout_seconds}s",
                provider_id=self.adapter_id,
            ) from exc
        finally:
            if should_close:
                await client.aclose()

    def _parse_models_response(self, items: list[dict[str, Any]]) -> list[ProviderModel]:
        models: list[ProviderModel] = []
        for item in items:
            raw_name = item.get("name")
            if not raw_name or not isinstance(raw_name, str):
                continue

            # Strip "models/" prefix if present
            model_id = raw_name[7:] if raw_name.startswith("models/") else raw_name

            # Filter strictly to models supporting generateContent (excludes embedding/aqa models)
            methods = item.get("supportedGenerationMethods", [])
            if "generateContent" not in methods:
                continue

            display_name = item.get("displayName") or model_id
            context_window = item.get("inputTokenLimit")

            caps = self._detect_model_capabilities(model_id, context_window)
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

    def _detect_model_capabilities(
        self, model_id: str, context_window: int | None = None
    ) -> ModelCapability:
        norm_id = model_id.lower()
        for prefix, caps in _KNOWN_GEMINI_MODELS.items():
            if norm_id == prefix or norm_id.startswith(f"{prefix}-"):
                return ModelCapability(
                    supports_streaming=caps.get("supports_streaming", True),
                    supports_tools=caps.get("supports_tools", True),
                    supports_vision=caps.get("supports_vision", True),
                    context_window=context_window or caps.get("context_window"),
                )

        supports_vision = (
            ("gemini-1.5" in norm_id) or ("gemini-2" in norm_id) or ("vision" in norm_id)
        )
        supports_tools = (
            ("gemini-1.5" in norm_id)
            or ("gemini-2" in norm_id)
            or ("pro" in norm_id)
            or ("flash" in norm_id)
        )

        return ModelCapability(
            supports_streaming=True,
            supports_tools=supports_tools,
            supports_vision=supports_vision,
            context_window=context_window,
        )

    def _get_curated_models(self, context: ProviderContext) -> list[ProviderModel]:
        """Curated list of standard Gemini models."""
        models: list[ProviderModel] = []
        for model_id, caps in _KNOWN_GEMINI_MODELS.items():
            models.append(
                ProviderModel(
                    id=model_id,
                    provider_id=self.adapter_id,
                    display_name=caps.get("display_name", model_id),
                    capabilities=ModelCapability(
                        supports_streaming=caps.get("supports_streaming", True),
                        supports_tools=caps.get("supports_tools", True),
                        supports_vision=caps.get("supports_vision", True),
                        context_window=caps.get("context_window"),
                    ),
                    is_curated=True,
                )
            )
        return models

    def _build_gemini_payload(self, request: ChatCompletionRequest) -> dict[str, Any]:
        """Translate OpenAI chat request to Gemini generateContent wire format."""
        system_parts: list[str] = []
        contents: list[dict[str, Any]] = []

        for msg in request.messages:
            if msg.role == "system":
                if msg.content:
                    system_parts.append(msg.content)
                continue

            if msg.role not in ("user", "assistant"):
                raise InvalidRequestError(
                    f"Unsupported message role {msg.role!r} for Gemini adapter",
                    provider_id=self.adapter_id,
                )

            # OpenAI 'assistant' maps to Gemini 'model'
            role = "model" if msg.role == "assistant" else "user"
            content_text = msg.content if msg.content.strip() else " "

            # Merge consecutive turns of the same role to respect strict alternating order
            if contents and contents[-1]["role"] == role:
                contents[-1]["parts"].append({"text": content_text})
            else:
                contents.append(
                    {
                        "role": role,
                        "parts": [{"text": content_text}],
                    }
                )

        payload: dict[str, Any] = {"contents": contents}

        if system_parts:
            payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}

        gen_config: dict[str, Any] = {}
        if request.temperature is not None:
            gen_config["temperature"] = request.temperature
        if request.max_tokens is not None:
            gen_config["maxOutputTokens"] = request.max_tokens
        if request.top_p is not None:
            gen_config["topP"] = request.top_p
        if request.stop is not None:
            if isinstance(request.stop, str):
                gen_config["stopSequences"] = [request.stop]
            else:
                gen_config["stopSequences"] = list(request.stop)

        if gen_config:
            payload["generationConfig"] = gen_config

        return payload

    async def complete_chat(
        self, context: ProviderContext, request: ChatCompletionRequest
    ) -> ChatCompletionResponse:
        """Send chat completion request to Gemini generateContent endpoint."""
        auth = self._resolve_auth(context)
        if not auth.has_credentials:
            raise AuthenticationError(
                f"Credentials not configured for provider {self.adapter_id!r}",
                provider_id=self.adapter_id,
            )

        client, should_close = self._create_client(context)
        base_url = self._resolve_base_url(context)

        # Normalize model ID: strip models/ if supplied
        clean_model = request.model
        if clean_model.startswith("models/"):
            clean_model = clean_model[7:]

        url = f"{base_url}/models/{clean_model}:generateContent"
        payload = self._build_gemini_payload(request)

        try:
            req = client.build_request(
                "POST", url, headers=self._build_headers(context), json=payload
            )
            req = await auth.apply(req)
            resp = await client.send(req)

            if resp.status_code >= 400:
                self._handle_gemini_error(resp)

            return self._parse_gemini_response(resp.json(), request.model)
        except (httpx.ConnectError, httpx.NetworkError) as exc:
            raise ProviderUnavailableError(
                f"Cannot connect to Gemini: {exc}",
                provider_id=self.adapter_id,
            ) from exc
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                f"Gemini request timed out after {context.timeout_seconds}s",
                provider_id=self.adapter_id,
            ) from exc
        finally:
            if should_close:
                await client.aclose()

    async def stream_chat(
        self, context: ProviderContext, request: ChatCompletionRequest
    ) -> AsyncIterator[ChatStreamChunk]:
        """Stream chat completion tokens from Gemini streamGenerateContent SSE endpoint."""
        auth = self._resolve_auth(context)
        if not auth.has_credentials:
            raise AuthenticationError(
                f"Credentials not configured for provider {self.adapter_id!r}",
                provider_id=self.adapter_id,
            )

        client, should_close = self._create_client(context)
        base_url = self._resolve_base_url(context)
        clean_model = request.model[7:] if request.model.startswith("models/") else request.model
        url = f"{base_url}/models/{clean_model}:streamGenerateContent?alt=sse"
        payload = self._build_gemini_payload(request)
        response: httpx.Response | None = None
        stream_id = f"gemini-{int(time.time() * 1000)}"
        first_chunk = True

        try:
            req = client.build_request(
                "POST", url, headers=self._build_headers(context), json=payload
            )
            req = await auth.apply(req)
            response = await client.send(req, stream=True)

            if response.status_code >= 400:
                await response.aread()
                self._handle_gemini_error(response)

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
                        f"Invalid JSON in Gemini SSE stream: {exc}",
                        provider_id=self.adapter_id,
                    ) from exc

                feedback = data.get("promptFeedback", {})
                if isinstance(feedback, dict) and feedback.get("blockReason"):
                    raise InvalidRequestError(
                        f"Gemini prompt blocked: {feedback['blockReason']}",
                        provider_id=self.adapter_id,
                        details=data,
                    )

                candidates = data.get("candidates")
                text_delta = ""
                finish_reason: str | None = None
                if isinstance(candidates, list) and candidates:
                    first = candidates[0] if isinstance(candidates[0], dict) else {}
                    parts = first.get("content", {}).get("parts", [])
                    for part in parts:
                        if isinstance(part, dict) and "text" in part:
                            text_delta += str(part["text"])
                    raw_finish = first.get("finishReason")
                    if raw_finish:
                        finish_reason = _FINISH_REASON_MAP.get(str(raw_finish), "stop")

                raw_usage = data.get("usageMetadata")
                usage: UsageInfo | None = None
                if isinstance(raw_usage, dict):
                    usage = UsageInfo(
                        prompt_tokens=raw_usage.get("promptTokenCount"),
                        completion_tokens=raw_usage.get("candidatesTokenCount"),
                        total_tokens=raw_usage.get("totalTokenCount"),
                    )

                if not text_delta and finish_reason is None and usage is None:
                    continue

                yield ChatStreamChunk(
                    id=stream_id,
                    provider_id=self.adapter_id,
                    model=str(data.get("modelVersion") or request.model),
                    delta_content=text_delta,
                    delta_role="assistant" if first_chunk else None,
                    finish_reason=finish_reason,
                    usage=usage,
                )
                first_chunk = False
        except (httpx.ConnectError, httpx.NetworkError) as exc:
            raise ProviderUnavailableError(
                f"Cannot connect to Gemini: {exc}",
                provider_id=self.adapter_id,
            ) from exc
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                f"Gemini request timed out after {context.timeout_seconds}s",
                provider_id=self.adapter_id,
            ) from exc
        finally:
            if response is not None:
                with contextlib.suppress(Exception):
                    await response.aclose()
            if should_close:
                with contextlib.suppress(Exception):
                    await client.aclose()

    def _handle_gemini_error(self, response: httpx.Response) -> None:
        """Map Gemini error JSON to ProviderError taxonomy."""
        try:
            data = response.json()
            err_dict = data.get("error", {})
            status = err_dict.get("status", "")
            message = err_dict.get("message") or f"HTTP {response.status_code} from Gemini"
        except Exception:
            data = {}
            status = ""
            message = response.text[:300] or f"HTTP {response.status_code} from Gemini"

        retry_after: float | None = None
        if "Retry-After" in response.headers:
            with contextlib.suppress(ValueError):
                retry_after = float(response.headers["Retry-After"])

        if response.status_code in (401, 403) or status in ("UNAUTHENTICATED", "PERMISSION_DENIED"):
            if response.status_code == 403 or status == "PERMISSION_DENIED":
                raise PermissionError(
                    message, provider_id=self.adapter_id, status_code=403, details=data
                )
            raise AuthenticationError(
                message, provider_id=self.adapter_id, status_code=401, details=data
            )
        if response.status_code == 404 or status == "NOT_FOUND":
            raise ModelNotFoundError(
                message, provider_id=self.adapter_id, status_code=404, details=data
            )
        if response.status_code == 429 or status == "RESOURCE_EXHAUSTED":
            raise RateLimitError(
                message,
                provider_id=self.adapter_id,
                status_code=429,
                retry_after=retry_after,
                details=data,
            )
        if response.status_code == 400 or status == "INVALID_ARGUMENT":
            if (
                "context" in message.lower()
                or "token count exceeds" in message.lower()
                or "maximum context" in message.lower()
            ):
                raise ContextLengthError(
                    message, provider_id=self.adapter_id, status_code=400, details=data
                )
            raise InvalidRequestError(
                message, provider_id=self.adapter_id, status_code=400, details=data
            )
        if response.status_code in (500, 502, 503, 504) or status in ("INTERNAL", "UNAVAILABLE"):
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

    def _parse_gemini_response(
        self, data: dict[str, Any], requested_model: str
    ) -> ChatCompletionResponse:
        """Parse Gemini generateContent JSON response into standard ChatCompletionResponse."""
        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            # Check if prompt feedback blocked response
            feedback = data.get("promptFeedback", {})
            block_reason = feedback.get("blockReason")
            if block_reason:
                raise InvalidRequestError(
                    f"Gemini prompt blocked: {block_reason}",
                    provider_id=self.adapter_id,
                    details=data,
                )
            raise MalformedResponseError(
                "Gemini response missing candidates array",
                provider_id=self.adapter_id,
                details=data,
            )

        first_candidate = candidates[0]
        content_obj = first_candidate.get("content", {})
        parts = content_obj.get("parts", [])

        text_content = ""
        for part in parts:
            if isinstance(part, dict) and "text" in part:
                text_content += part["text"]

        raw_finish = first_candidate.get("finishReason", "STOP")
        finish_reason = _FINISH_REASON_MAP.get(str(raw_finish), "stop")

        model_version = data.get("modelVersion") or requested_model

        usage: UsageInfo | None = None
        raw_usage = data.get("usageMetadata")
        if isinstance(raw_usage, dict):
            prompt_tokens = raw_usage.get("promptTokenCount")
            candidates_tokens = raw_usage.get("candidatesTokenCount")
            thoughts_tokens = raw_usage.get("thoughtsTokenCount")
            if isinstance(candidates_tokens, int) and isinstance(thoughts_tokens, int):
                completion_tokens: int | None = candidates_tokens + thoughts_tokens
            else:
                completion_tokens = candidates_tokens
            total_tokens = raw_usage.get("totalTokenCount")
            usage = UsageInfo(
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
            )

        return ChatCompletionResponse(
            id=f"gemini-{int(time.time() * 1000)}",
            provider_id=self.adapter_id,
            model=model_version,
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
