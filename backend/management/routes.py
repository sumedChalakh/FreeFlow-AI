"""FastAPI routes for the FreeFlow AI Management API (/api).

Provides authenticated endpoints for inspecting providers, testing connectivity,
browsing/refreshing the model catalog, querying routing profiles, and viewing
sanitized gateway diagnostics.
"""

import re
import time
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, status

from backend.api.deps import (
    get_catalog,
    get_event_repo,
    get_provider_registry,
    get_routing_engine,
    verify_token,
)
from backend.catalog.service import ModelCatalog
from backend.db import RequestEventRepository
from backend.logger import logger
from backend.providers.registry import ProviderRegistry
from backend.routing.engine import RoutingEngine

from .models import (
    CatalogListResponse,
    CatalogModelItem,
    CatalogRefreshRequestPayload,
    CatalogRefreshResponse,
    DatabaseDiagnostics,
    GatewayDiagnosticsResponse,
    ModelCapabilitySchema,
    ProfileListResponse,
    ProviderItem,
    ProviderListResponse,
    ProviderRefreshSummary,
    ProviderTestResponse,
    RequestEventItem,
    RequestEventListResponse,
    RequestEventSummary,
    RoutingProfileItem,
)

management_router = APIRouter(prefix="/api", tags=["Management"])


def sanitize_error(message: str | None) -> str | None:
    """Sanitize error messages to eliminate secrets, tokens, and raw filesystem paths."""
    if not message:
        return None
    # Strip bearer tokens, api keys, authorization headers
    sanitized = re.sub(
        r"(Bearer\s+)[A-Za-z0-9_\-\.]+", r"\1[REDACTED]", message, flags=re.IGNORECASE
    )
    sanitized = re.sub(
        r"(key[=:]\s*)[A-Za-z0-9_\-\.]+", r"\1[REDACTED]", sanitized, flags=re.IGNORECASE
    )
    sanitized = re.sub(
        r"(token[=:]\s*)[A-Za-z0-9_\-\.]+", r"\1[REDACTED]", sanitized, flags=re.IGNORECASE
    )
    sanitized = re.sub(
        r"(password[=:]\s*)[A-Za-z0-9_\-\.]+", r"\1[REDACTED]", sanitized, flags=re.IGNORECASE
    )
    sanitized = re.sub(
        r"(secret[=:]\s*)[A-Za-z0-9_\-\.]+", r"\1[REDACTED]", sanitized, flags=re.IGNORECASE
    )
    # Strip windows/unix paths
    sanitized = re.sub(r"[A-Za-z]:\\[\w\\\.\-]+", "[PATH]", sanitized)
    sanitized = re.sub(r"/(?:[\w\.\-]+/)+[\w\.\-]+", "[PATH]", sanitized)
    # Truncate overly long error traces
    if len(sanitized) > 300:
        sanitized = sanitized[:300] + "..."
    return sanitized


def get_provider_test_store(app: Any) -> dict[str, tuple[ProviderTestResponse, float]]:
    """Retrieve or initialize the application-scoped provider test results store."""
    if not hasattr(app, "state"):
        return {}
    store = getattr(app.state, "provider_test_results", None)
    if not isinstance(store, dict):
        store = {}
        app.state.provider_test_results = store
    return store


def clear_provider_test_results(target_app: Any = None) -> None:
    """Clear recorded connection test results for the given app or default app."""
    if target_app is None:
        try:
            from backend.main import app as default_app

            target_app = default_app
        except ImportError:
            return
    if hasattr(target_app, "state"):
        store = getattr(target_app.state, "provider_test_results", None)
        if isinstance(store, dict):
            store.clear()


def get_provider_required_env_vars(provider_id: str) -> list[str]:
    """Return recommended environment variables for configuring credentials."""
    env_map: dict[str, list[str]] = {
        "openai": ["FREEFLOW_OPENAI_API_KEY", "OPENAI_API_KEY"],
        "groq": ["FREEFLOW_GROQ_API_KEY", "GROQ_API_KEY"],
        "mistral": ["FREEFLOW_MISTRAL_API_KEY", "MISTRAL_API_KEY"],
        "anthropic": ["FREEFLOW_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY"],
        "gemini": [
            "FREEFLOW_GEMINI_API_KEY",
            "FREEFLOW_GOOGLE_API_KEY",
            "GEMINI_API_KEY",
            "GOOGLE_API_KEY",
        ],
        "deepseek": ["FREEFLOW_DEEPSEEK_API_KEY", "DEEPSEEK_API_KEY"],
        "openrouter": ["FREEFLOW_OPENROUTER_API_KEY", "OPENROUTER_API_KEY"],
        "together": ["FREEFLOW_TOGETHER_API_KEY", "TOGETHER_API_KEY"],
        "perplexity": ["FREEFLOW_PERPLEXITY_API_KEY", "PERPLEXITY_API_KEY"],
        "openai_compat": [
            "FREEFLOW_OPENAI_COMPAT_BASE_URL",
            "FREEFLOW_OPENAI_COMPAT_API_KEY",
        ],
    }
    return env_map.get(provider_id, [])


@management_router.get(
    "/providers",
    response_model=ProviderListResponse,
    summary="List registered provider adapters and non-secret configuration",
)
async def list_providers(
    request: Request,
    _token: str = Depends(verify_token),  # noqa: B008
    catalog: ModelCatalog = Depends(get_catalog),  # noqa: B008
    registry: ProviderRegistry = Depends(get_provider_registry),  # noqa: B008
) -> ProviderListResponse:
    """Return all registered provider adapters and their non-secret configuration.

    Derives data from the active ProviderRegistry, ModelCatalog runtime state,
    and persisted non-secret configuration.
    Never exposes API keys, bearer tokens, or raw credential strings.
    """
    catalog_repo = getattr(request.app.state, "catalog_repo", None)
    saved_providers: dict[str, dict[str, Any]] = {}
    if catalog_repo is not None:
        try:
            persisted = catalog_repo.load_all_providers()
            saved_providers = {p["id"]: p for p in persisted}
        except Exception as exc:
            logger.warning("Failed to load provider configs for listing", error=str(exc))

    items: list[ProviderItem] = []
    for adapter_id in registry.list_adapters():
        adapter = registry.get(adapter_id)
        if adapter is None:
            continue

        ctx = catalog.get_provider_context(adapter_id)
        persisted_info = saved_providers.get(adapter_id, {})

        display_name = persisted_info.get("display_name") or adapter_id.capitalize()
        enabled = getattr(adapter, "enabled", persisted_info.get("enabled", True))
        base_url = ctx.base_url or getattr(adapter, "_default_base_url", None)

        from backend.providers.auth import MissingAuth, NoAuth

        effective_auth = (
            ctx.auth if ctx.auth is not None else getattr(adapter, "default_auth", None)
        )
        is_local = (adapter_id == "ollama") or getattr(adapter, "is_local", False)
        has_credential = bool(ctx.api_key) or (
            effective_auth is not None
            and not isinstance(effective_auth, (NoAuth, MissingAuth))
            and effective_auth.has_credentials
        )
        requires_credentials = getattr(adapter, "requires_credentials", not is_local)

        if isinstance(effective_auth, MissingAuth):
            configuration_state = "unconfigured"
        elif is_local:
            configuration_state = "configured"
        elif requires_credentials:
            configuration_state = "configured" if has_credential else "unconfigured"
        else:
            configuration_state = (
                "configured"
                if (has_credential or isinstance(effective_auth, NoAuth))
                else "unconfigured"
            )

        test_store = get_provider_test_store(request.app)
        # Connection health from explicit in-session test results in application state
        if adapter_id in test_store:
            last_test, tested_at = test_store[adapter_id]
            connection_health = last_test.status
            last_tested_at = tested_at
            last_test_result = last_test.status
            last_test_error = last_test.error
            last_test_latency_ms = last_test.latency_ms
        else:
            connection_health = "not_tested"
            last_tested_at = None
            last_test_result = None
            last_test_error = None
            last_test_latency_ms = None

        # Discovery state and model counts
        disc_res = catalog.get_provider_discovery_result(adapter_id)
        discovery_state = disc_res.discovery_state if disc_res is not None else "not_attempted"

        p_entries = catalog.list_entries(provider_id=adapter_id, include_stale=True)
        curated_count = sum(1 for e in p_entries if e.is_curated)
        discovered_count = len(p_entries) - curated_count

        items.append(
            ProviderItem(
                id=adapter_id,
                display_name=display_name,
                enabled=enabled,
                base_url=base_url,
                has_credential=has_credential,
                local=is_local,
                configuration_state=configuration_state,
                connection_health=connection_health,
                last_tested_at=last_tested_at,
                last_test_result=last_test_result,
                last_test_error=last_test_error,
                last_test_latency_ms=last_test_latency_ms,
                discovery_state=discovery_state,
                discovered_models_count=discovered_count,
                curated_models_count=curated_count,
                required_env_vars=get_provider_required_env_vars(adapter_id),
            )
        )

    # Sort predictably by provider id
    items.sort(key=lambda p: p.id)
    return ProviderListResponse(data=items)


@management_router.post(
    "/providers/{provider_id}/test",
    response_model=ProviderTestResponse,
    summary="Test connectivity to a specific provider",
)
async def test_provider_connection(
    provider_id: str,
    request: Request,
    _token: str = Depends(verify_token),  # noqa: B008
    catalog: ModelCatalog = Depends(get_catalog),  # noqa: B008
    registry: ProviderRegistry = Depends(get_provider_registry),  # noqa: B008
) -> ProviderTestResponse:
    """Safely test provider connectivity via its adapter interface."""
    adapter = registry.get(provider_id)
    if adapter is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Provider {provider_id!r} is not registered",
        )

    if not getattr(adapter, "enabled", True):
        # Disabled providers reject or skip connection testing without network activity.
        # Connection state is preserved (connection_health="not_tested" if never tested);
        # no test result is stored and last_tested_at is not updated.
        return ProviderTestResponse(
            provider_id=provider_id,
            status="disabled",
            latency_ms=None,
            error=f"Provider {provider_id!r} is disabled; connection test skipped",
        )

    test_store = get_provider_test_store(request.app)
    ctx = catalog.get_provider_context(provider_id)
    try:
        health = await adapter.test_connection(ctx)
        status_str = "healthy" if health.healthy else "unhealthy"
        resp = ProviderTestResponse(
            provider_id=provider_id,
            status=status_str,
            latency_ms=health.latency_ms,
            error=sanitize_error(health.message) if not health.healthy else None,
        )
    except Exception as exc:
        logger.warning(
            "Provider connectivity test raised unexpected exception",
            provider_id=provider_id,
            error=str(exc),
        )
        resp = ProviderTestResponse(
            provider_id=provider_id,
            status="error",
            latency_ms=None,
            error=sanitize_error(str(exc)),
        )

    test_store[provider_id] = (resp, time.time())
    return resp


@management_router.get(
    "/catalog",
    response_model=CatalogListResponse,
    summary="Browse models in the model catalog",
)
async def get_catalog_models(
    provider_id: str | None = None,
    _token: str = Depends(verify_token),  # noqa: B008
    catalog: ModelCatalog = Depends(get_catalog),  # noqa: B008
) -> CatalogListResponse:
    """Return all catalog entries including active and stale models for dashboard inspection."""
    entries = catalog.list_entries(provider_id=provider_id, include_stale=True)
    items: list[CatalogModelItem] = []

    for entry in entries:
        items.append(
            CatalogModelItem(
                composite_id=entry.composite_id,
                provider_id=entry.provider_id,
                model_id=entry.model_id,
                display_name=entry.display_name,
                is_local=entry.is_local,
                is_curated=entry.is_curated,
                capabilities=ModelCapabilitySchema(
                    supports_streaming=entry.capabilities.supports_streaming,
                    supports_tools=entry.capabilities.supports_tools,
                    supports_vision=entry.capabilities.supports_vision,
                    context_window=entry.capabilities.context_window,
                ),
                is_stale=entry.is_stale,
                last_seen_at=entry.last_seen_at,
                last_checked_at=entry.last_checked_at,
            )
        )

    # list_entries already sorts by (provider_id, model_id)
    return CatalogListResponse(data=items)


@management_router.post(
    "/catalog/refresh",
    response_model=CatalogRefreshResponse,
    summary="Trigger on-demand discovery refresh for all or single provider",
)
async def refresh_catalog(
    payload: CatalogRefreshRequestPayload = Body(default_factory=CatalogRefreshRequestPayload),  # noqa: B008
    _token: str = Depends(verify_token),  # noqa: B008
    catalog: ModelCatalog = Depends(get_catalog),  # noqa: B008
    registry: ProviderRegistry = Depends(get_provider_registry),  # noqa: B008
) -> CatalogRefreshResponse:
    """Trigger model catalog discovery across providers using existing locks and persistence."""
    summaries: list[ProviderRefreshSummary] = []

    if payload.provider_id:
        if registry.get(payload.provider_id) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Provider {payload.provider_id!r} is not registered",
            )
        result = await catalog.refresh_provider(payload.provider_id)
        summaries.append(
            ProviderRefreshSummary(
                provider_id=result.provider_id,
                success=result.success,
                models_count=result.models_count,
                error=sanitize_error(result.error),
                timestamp=result.timestamp,
                discovery_state=result.discovery_state,
                discovered_count=result.discovered_count,
                curated_count=result.curated_count,
            )
        )
    else:
        results = await catalog.refresh_all()
        for r in results:
            summaries.append(
                ProviderRefreshSummary(
                    provider_id=r.provider_id,
                    success=r.success,
                    models_count=r.models_count,
                    error=sanitize_error(r.error),
                    timestamp=r.timestamp,
                    discovery_state=r.discovery_state,
                    discovered_count=r.discovered_count,
                    curated_count=r.curated_count,
                )
            )

    successful = sum(1 for s in summaries if s.success)
    failed = len(summaries) - successful

    return CatalogRefreshResponse(
        total_refreshed=len(summaries),
        successful_refreshes=successful,
        failed_refreshes=failed,
        results=summaries,
    )


@management_router.get(
    "/profiles",
    response_model=ProfileListResponse,
    summary="List all active routing profiles and their configurations",
)
async def list_profiles(
    _token: str = Depends(verify_token),  # noqa: B008
    engine: RoutingEngine = Depends(get_routing_engine),  # noqa: B008
) -> ProfileListResponse:
    """Return all routing profiles registered with the RoutingEngine (built-in and custom)."""
    items: list[RoutingProfileItem] = []
    for profile in engine.get_all_profiles():
        items.append(
            RoutingProfileItem(
                name=profile.name,
                description=profile.description,
                candidates=profile.candidates,
                max_retries=profile.max_retries,
                timeout_seconds=profile.timeout_seconds,
                required_capabilities=ModelCapabilitySchema(
                    supports_streaming=profile.required_capabilities.supports_streaming,
                    supports_tools=profile.required_capabilities.supports_tools,
                    supports_vision=profile.required_capabilities.supports_vision,
                    context_window=profile.required_capabilities.context_window,
                ),
            )
        )

    items.sort(key=lambda p: p.name)
    return ProfileListResponse(data=items)


@management_router.get(
    "/diagnostics",
    response_model=GatewayDiagnosticsResponse,
    summary="Sanitized gateway diagnostics and persistence subsystem health",
)
async def get_diagnostics(
    request: Request,
    _token: str = Depends(verify_token),  # noqa: B008
    catalog: ModelCatalog = Depends(get_catalog),  # noqa: B008
    engine: RoutingEngine = Depends(get_routing_engine),  # noqa: B008
    registry: ProviderRegistry = Depends(get_provider_registry),  # noqa: B008
) -> GatewayDiagnosticsResponse:
    """Provide a safe diagnostic summary for local gateway monitoring."""
    db_mgr = getattr(request.app.state, "db_manager", None)
    if db_mgr is not None:
        db_health = db_mgr.get_health_status()
        journal_mode = None
        if db_mgr.is_initialized and not db_mgr.is_degraded:
            journal_mode = "wal" if db_mgr.db_path != ":memory:" else "memory"

        db_diag = DatabaseDiagnostics(
            available=bool(db_health.get("available", False)),
            degraded=bool(db_health.get("degraded", False)),
            mode=str(db_health.get("mode", "none")),
            reason=sanitize_error(db_health.get("reason")),
            journal_mode=journal_mode,
        )
    else:
        db_diag = DatabaseDiagnostics(
            available=False,
            degraded=True,
            mode="none",
            reason="DatabaseManager not initialized",
            journal_mode=None,
        )

    all_entries = catalog.list_entries(include_stale=True)
    stale_count = sum(1 for e in all_entries if e.is_stale)

    return GatewayDiagnosticsResponse(
        status="ok",
        database=db_diag,
        registered_providers_count=len(registry.list_adapters()),
        catalog_entries_count=len(all_entries),
        stale_models_count=stale_count,
        routing_profiles_count=len(engine.list_profiles()),
    )


@management_router.get(
    "/events",
    response_model=RequestEventListResponse,
    summary="List metadata-only request events with filtering and pagination",
)
async def list_request_events(
    _token: str = Depends(verify_token),  # noqa: B008
    event_repo: RequestEventRepository | None = Depends(get_event_repo),  # noqa: B008
    model: str | None = Query(default=None, description="Filter by chosen_model"),
    outcome_category: str | None = Query(default=None, description="Filter by outcome category"),
    routing_strategy: str | None = Query(default=None, description="Filter by routing strategy"),
    limit: int = Query(default=50, ge=1, le=200, description="Maximum rows per page"),
    offset: int = Query(default=0, ge=0, description="Pagination offset"),
) -> RequestEventListResponse:
    """Return paginated metadata-only request events and simulated cost summary."""
    if event_repo is None:
        return RequestEventListResponse(
            data=[],
            total=0,
            limit=limit,
            offset=offset,
            summary=RequestEventSummary(),
        )

    records, total = event_repo.list_events(
        chosen_model=model or None,
        outcome_category=outcome_category or None,
        routing_strategy=routing_strategy or None,
        limit=limit,
        offset=offset,
    )
    raw_summary = event_repo.get_summary()
    summary = RequestEventSummary(
        total_events=int(raw_summary.get("total_events", 0)),
        success_count=int(raw_summary.get("success_count", 0)),
        known_simulated_cost_usd=float(raw_summary.get("known_simulated_cost_usd", 0.0)),
        unknown_cost_count=int(raw_summary.get("unknown_cost_count", 0)),
    )
    items = [
        RequestEventItem(
            id=rec.id,
            timestamp=rec.timestamp,
            request_id=rec.request_id,
            chosen_model=rec.chosen_model,
            chosen_provider=rec.chosen_provider,
            candidate_list=list(rec.candidate_list),
            routing_strategy=rec.routing_strategy,
            latency_ms=rec.latency_ms,
            input_tokens=rec.input_tokens,
            output_tokens=rec.output_tokens,
            outcome_category=rec.outcome_category,
            retry_count=rec.retry_count,
            simulated_cost_usd=rec.simulated_cost_usd,
        )
        for rec in records
    ]
    return RequestEventListResponse(
        data=items,
        total=total,
        limit=limit,
        offset=offset,
        summary=summary,
    )
