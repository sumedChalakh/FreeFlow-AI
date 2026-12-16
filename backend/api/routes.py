"""OpenAI-compatible v1 API routes for FreeFlow AI.

Exposes GET /v1/models and POST /v1/chat/completions endpoints bound to loopback,
protected by Bearer token authentication, and integrated with ModelCatalog
and RoutingEngine.
"""

import json
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from backend.catalog.service import ModelCatalog
from backend.db import (
    PriceTable,
    RequestEventRecord,
    RequestEventRepository,
    compute_simulated_cost_usd,
)
from backend.logger import logger
from backend.providers.base import ChatCompletionRequest, ChatMessage
from backend.providers.errors import ProviderError
from backend.routing.engine import RoutingEngine
from backend.routing.models import RoutingDecisionEvent

from .deps import get_catalog, get_event_repo, get_price_table, get_routing_engine, verify_token
from .models import (
    ChatChoiceOutput,
    ChatCompletionRequestPayload,
    ChatCompletionResponsePayload,
    ChatMessageInput,
    ModelCard,
    ModelListResponse,
    UsageOutput,
)

v1_router = APIRouter(prefix="/v1", tags=["OpenAI-Compatible"])


@v1_router.get(
    "/models",
    response_model=ModelListResponse,
    summary="List available models and routing profiles",
)
async def list_models(
    _token: str = Depends(verify_token),  # noqa: B008
    catalog: ModelCatalog = Depends(get_catalog),  # noqa: B008
    engine: RoutingEngine = Depends(get_routing_engine),  # noqa: B008
) -> ModelListResponse:
    """List routing aliases and discovered non-stale catalog models."""
    cards: list[ModelCard] = []
    seen_ids: set[str] = set()

    # 1. Routing profiles (aliases, both built-in and restored custom profiles)
    for p_name in engine.list_profiles():
        if p_name not in seen_ids:
            seen_ids.add(p_name)
            cards.append(ModelCard(id=p_name, owned_by="freeflow-ai"))

    # 2. Catalog models (including restored entries)
    for entry in catalog.list_entries(include_stale=True):
        # Add composite ID (e.g. 'ollama:llama3.2:3b')
        if entry.composite_id not in seen_ids:
            seen_ids.add(entry.composite_id)
            cards.append(
                ModelCard(
                    id=entry.composite_id,
                    owned_by=entry.provider_id,
                )
            )

        # Add pure model ID (e.g. 'llama3.2:3b')
        if entry.model_id not in seen_ids:
            seen_ids.add(entry.model_id)
            cards.append(
                ModelCard(
                    id=entry.model_id,
                    owned_by=entry.provider_id,
                )
            )

    return ModelListResponse(data=cards)


def _persist_request_event(
    event_repo: RequestEventRepository | None,
    event: RoutingDecisionEvent,
    *,
    price_table: PriceTable | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    outcome_override: str | None = None,
    latency_override_ms: float | None = None,
) -> None:
    """Persist metadata-only request event if repository is configured."""
    if event_repo is None:
        return
    outcome = outcome_override or (
        "success" if event.success else (event.error_category or "error")
    )
    resolved_input = input_tokens if input_tokens is not None else event.prompt_tokens
    resolved_output = output_tokens if output_tokens is not None else event.completion_tokens
    chosen_model = event.selected_composite_id or event.selected_model_id
    simulated_cost = compute_simulated_cost_usd(
        price_table,
        chosen_model=chosen_model,
        chosen_provider=event.selected_provider_id,
        input_tokens=resolved_input,
        output_tokens=resolved_output,
    )
    record = RequestEventRecord(
        request_id=event.request_id,
        chosen_model=chosen_model,
        chosen_provider=event.selected_provider_id,
        candidate_list=list(event.candidate_list),
        routing_strategy=event.routing_mode,
        latency_ms=latency_override_ms if latency_override_ms is not None else event.latency_ms,
        input_tokens=resolved_input,
        output_tokens=resolved_output,
        outcome_category=outcome,
        retry_count=max(0, event.attempts - 1),
        simulated_cost_usd=simulated_cost,
    )
    try:
        event_repo.save_event(record)
    except Exception as exc:
        logger.warning("Failed to persist request_event metadata", error=str(exc))


@v1_router.post(
    "/chat/completions",
    response_model=ChatCompletionResponsePayload,
    summary="Create a chat completion (JSON or SSE stream)",
)
async def create_chat_completion(
    payload: ChatCompletionRequestPayload,
    _token: str = Depends(verify_token),  # noqa: B008
    engine: RoutingEngine = Depends(get_routing_engine),  # noqa: B008
    event_repo: RequestEventRepository | None = Depends(get_event_repo),  # noqa: B008
    price_table: PriceTable | None = Depends(get_price_table),  # noqa: B008
) -> ChatCompletionResponsePayload | StreamingResponse:
    """Execute a chat completion, returning JSON or text/event-stream SSE when stream=true."""
    req_id = uuid.uuid4().hex
    start_perf = time.perf_counter()
    # Convert API message models to internal ChatMessage domain models
    internal_messages = [
        ChatMessage(
            role=msg.role,
            content=msg.content,
            name=msg.name,
        )
        for msg in payload.messages
    ]

    internal_request = ChatCompletionRequest(
        model=payload.model,
        messages=internal_messages,
        max_tokens=payload.max_tokens,
        temperature=payload.temperature,
        top_p=payload.top_p,
        stream=payload.stream,
        stop=payload.stop,
    )

    if payload.stream:
        try:
            chunk_iter, route_event = await engine.stream_chat(
                internal_request,
                target=payload.model,
                request_id=req_id,
            )
        except ProviderError as exc:
            _persist_request_event(
                event_repo,
                RoutingDecisionEvent(
                    request_id=req_id,
                    routing_mode="stream",
                    requested_target=payload.model,
                    candidate_list=[],
                    attempts=0,
                    success=False,
                    latency_ms=(time.perf_counter() - start_perf) * 1000.0,
                    error_category=exc.category.value,
                ),
                price_table=price_table,
            )
            raise

        async def _sse_event_stream() -> AsyncIterator[str]:
            in_tok: int | None = None
            out_tok: int | None = None
            stream_outcome = "success"
            try:
                async for chunk in chunk_iter:
                    delta: dict[str, Any] = {}
                    if chunk.delta_role is not None:
                        delta["role"] = chunk.delta_role
                    if chunk.delta_content:
                        delta["content"] = chunk.delta_content
                    event_payload: dict[str, Any] = {
                        "id": chunk.id,
                        "object": "chat.completion.chunk",
                        "created": chunk.created_at,
                        "model": chunk.model,
                        "choices": [
                            {
                                "index": 0,
                                "delta": delta,
                                "finish_reason": chunk.finish_reason,
                            }
                        ],
                    }
                    if chunk.usage is not None:
                        in_tok = chunk.usage.prompt_tokens
                        out_tok = chunk.usage.completion_tokens
                        event_payload["usage"] = {
                            "prompt_tokens": chunk.usage.prompt_tokens,
                            "completion_tokens": chunk.usage.completion_tokens,
                            "total_tokens": chunk.usage.total_tokens,
                        }
                    yield f"data: {json.dumps(event_payload)}\n\n"
            except ProviderError as exc:
                stream_outcome = exc.category.value
                err_payload = {
                    "error": {
                        "message": exc.message,
                        "type": exc.category.value,
                        "code": exc.category.value,
                    }
                }
                yield f"data: {json.dumps(err_payload)}\n\n"
            except Exception as exc:
                stream_outcome = "internal_error"
                logger.error("Unexpected mid-stream error in SSE generator", error=str(exc))
                err_payload = {
                    "error": {
                        "message": "Stream interrupted by an internal error.",
                        "type": "api_error",
                        "code": "internal_server_error",
                    }
                }
                yield f"data: {json.dumps(err_payload)}\n\n"
            finally:
                _persist_request_event(
                    event_repo,
                    route_event,
                    price_table=price_table,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    outcome_override=stream_outcome,
                    latency_override_ms=(time.perf_counter() - start_perf) * 1000.0,
                )
            yield "data: [DONE]\n\n"

        return StreamingResponse(
            _sse_event_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    sink_called = False

    def _sink(ev: RoutingDecisionEvent) -> None:
        nonlocal sink_called
        sink_called = True
        _persist_request_event(event_repo, ev, price_table=price_table)

    try:
        response, _ = await engine.complete_chat(
            internal_request,
            target=payload.model,
            request_id=req_id,
            event_sink=_sink,
        )
    except ProviderError as exc:
        if not sink_called:
            _persist_request_event(
                event_repo,
                RoutingDecisionEvent(
                    request_id=req_id,
                    routing_mode="routing",
                    requested_target=payload.model,
                    candidate_list=[],
                    attempts=0,
                    success=False,
                    latency_ms=(time.perf_counter() - start_perf) * 1000.0,
                    error_category=exc.category.value,
                ),
                price_table=price_table,
            )
        raise

    choices = [
        ChatChoiceOutput(
            index=choice.index,
            message=ChatMessageInput(
                role=choice.message.role,
                content=choice.message.content,
                name=choice.message.name,
            ),
            finish_reason=choice.finish_reason,
        )
        for choice in response.choices
    ]

    usage_output = None
    if response.usage is not None:
        usage_output = UsageOutput(
            prompt_tokens=response.usage.prompt_tokens,
            completion_tokens=response.usage.completion_tokens,
            total_tokens=response.usage.total_tokens,
        )

    return ChatCompletionResponsePayload(
        id=response.id,
        created=response.created_at,
        model=response.model,
        choices=choices,
        usage=usage_output,
    )
