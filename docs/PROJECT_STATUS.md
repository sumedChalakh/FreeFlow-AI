# Project status

> **How to resume:** Pre-scaling Phase 13 safeguards complete | Last completed: Docker code sandbox + thinking-mode policy + contamination note + 20 extraction review items | Next task: Owner runs `smoke_hosted` & reviews 20 extraction items -> read real quotas & propose `P13-T3` size for approval | Blockers: `P13-T3` quota sizing & hosted collection await `smoke_hosted` + owner approval; `ADR-0002` awaits written approval before Phase 18.

**Last updated:** 2026-12-16T19:54:33+05:30  
**Current milestone:** Offline Phase 13 approved and pre-scaling hardening completed with 437 passing hermetic tests across 55 source files; awaiting `smoke_hosted` pass report and owner review of the harder 20 extraction items before reading real quotas and proposing `P13-T3` sizing.  
**Latest session log:** [`SESSION_LOG.md`](SESSION_LOG.md) entry `2026-12-16T19:54:33+05:30`

---

## Snapshot

| Field | Value |
|---|---|
| Product name | FreeFlow AI (approved `2026-12-16`, `OQ-009`; keep package identifiers unchanged) |
| Application code | Backend API (`backend/api/`, `backend/management/`, `backend/dashboard/`, `backend/main.py`), Routing (`backend/routing/`), Catalog (`backend/catalog/`), Persistence (`backend/db/`), Providers & Factory (`backend/providers/`) |
| Git | Initialized, branch `main`, remote `origin` configured |
| Tests | 437 passed (`pytest`); `ruff check .` clean, `ruff format --check .` clean (221 files), `mypy backend scripts eval` clean (55 source files) |
| License | MIT (`LICENSE`, owner-approved `2026-12-16`, `OQ-001`) |
| Blockers | `ADR-0002` awaiting written approval before Phase 18 (no Phase 11 blockers) |

---

## Implemented and verified

- Repository audit completed (directory listing + Git probe).
- Documentation system created: `AGENTS.md`, `README.md`, `.gitignore`, `.env.example`, and the `docs/` tree including ADR-0001.
- Documentation-first workflow written so future agents must read docs before coding and log meaningful changes with Asia/Kolkata timestamps.
- Git repository initialized on branch `main`, remote `origin` configured to GitHub.
- **Backend skeleton (P1-T1):** `backend/__init__.py`, `main.py`, `config.py`, `logger.py`. FastAPI app starts via `uvicorn backend.main:app`.
- **Health endpoint (P1-T2):** `GET /health` returns `{"status": "ok", "database": {...}}` (200). Unauthenticated. Transparently reports SQLite availability and degraded mode status.
- **Local API authentication (P1-T3):** Bearer token auth via `FREEFLOW_API_TOKEN` env var. Unauthenticated requests to protected endpoints return 401.
- **Structured, redacted logging (P1-T4):** `structlog`-based logger with `SecretRedactor` processor. Fields named `token`, `api_token`, `password`, `secret`, `key` are redacted.
- **Quality tooling (P1-T5):** `pyproject.toml` declares `pytest`, `httpx`, `ruff`, `mypy` as dev dependencies with tool configuration sections. `uv sync --extra dev` installs them.
- **Configuration:** `pydantic-settings` `BaseSettings` with `FREEFLOW_` env prefix, `.env` file support, `FREEFLOW_DB_PATH` setting, loopback default.
- **Provider adapter interface (P2-T1):** Abstract protocol `ProviderAdapter` with typed models (`ChatMessage`, `ChatCompletionRequest`, `ChatCompletionResponse`, `UsageInfo`, `ModelCapability`, `ProviderModel`, `ConnectionHealth`, `ProviderContext`).
- **Normalized error hierarchy (P2-T4):** `ErrorCategory` enum and `ProviderError` hierarchy with `is_retryable` property, supporting `auth`, `permission`, `invalid_request`, `context_length`, `rate_limit`, `timeout`, `unavailable`, `malformed_response`, and `unsupported`.
- **Mock provider adapter (P2-T2):** `MockProviderAdapter` with deterministic responses, simulation of timeout/unavailable/rate-limit/malformed/auth errors, model discovery, and honest unknown usage tracking.
- **Ollama local provider adapter (P2-T3):** `OllamaAdapter` with model discovery (`GET /api/tags`), health probe (`GET /`), and non-streaming chat completions (`POST /api/chat`). Full mapping of HTTP/transport errors to `ProviderError` taxonomy.
- **Capability metadata normalization (P2-T5):** `detect_ollama_capabilities` normalizes streaming (`True`), vision, and tool calling without claiming unsupported capabilities. Preserves unknown context windows as `None` (unknown, not zero).
- **Provider registry:** `ProviderRegistry` for decoupled adapter registration and lookup without hardcoded vendor branching.
- **Unified Model Catalog (`backend/catalog/`):** `ModelCatalog` and `CatalogEntry` with unambiguous composite IDs (`<provider_id>:<model_id>`), isolated provider discovery, concurrency-safe locking (`asyncio.Lock`) and snapshotting, stale retention on refresh failures, model departure detection, empty model list handling, deduplication, capability/locality filtering, and SQLite repository binding.
- **Routing Engine & Automatic Failover (`backend/routing/`):**
  - Colon-safe model resolution (`ModelResolver`) preserving raw model tags (`ollama:llama3.2:3b`).
  - Strict explicit routing: explicit deployment requests (`provider:model`) never silently fallback.
  - Routing profiles (`default`, `coding`, `fast`, `reasoning`) with priority-ordered candidate selection and `list_profiles()` introspection.
  - Capability constraints: automatically filters candidates that do not meet request requirements (streaming, tools, vision).
  - Health tracking and configurable cooldown (`CooldownTracker`) with temporary exclusion after consecutive failures.
  - Bounded retry budget and failover only on retryable errors (`timeout`, `unavailable`, `rate_limit`). Non-retryable errors (`auth`, `invalid_request`) abort immediately.
  - Structured routing telemetry (`RoutingDecisionEvent`) without logging prompt or message contents.
- **OpenAI-Compatible Gateway API (`backend/api/`):**
  - `GET /v1/models` (P6-T1): Lists available routing profile aliases (including restored custom profiles) and active catalog deployments in standard OpenAI list format without contacting external providers.
  - `POST /v1/chat/completions` (P6-T2): Executes non-streaming completions via `RoutingEngine`. Preserves honest token usage metadata.
  - Error normalization (P6-T3): Custom exception handlers map `ProviderError`, `HTTPException`, and `RequestValidationError` into OpenAI envelope shapes (`error.message`, `error.type`, `error.code`, `error.param`). Zero leakage of prompts, secrets, or internal stack traces.
  - Streaming disclosure (P6-T4): `stream=True` is explicitly rejected with HTTP 400 without false claims.
  - Dependency injection: `backend/api/deps.py` provides clean injection for `ModelCatalog`, `RoutingEngine`, `verify_token`, `ProviderRegistry`, and `DatabaseManager`.
- **SQLite Persistence & Startup Restoration (P4-T1):**
  - Standard-library `sqlite3` implementation in `backend/db/` (`DatabaseManager`, `CatalogRepository`, `run_migrations`).
  - `PRAGMA user_version = 1` sequential, transactional migration runner. Tables: `providers`, `catalog_models`, `routing_profiles`.
  - Performance & safety pragmas: WAL mode (`PRAGMA journal_mode = WAL`), foreign keys, busy timeout (`5000ms`), thread synchronization via `threading.RLock` ensuring safe execution across worker thread dispatches and direct callers.
  - Lifespan initialization and restoration: models restored marked `is_stale = True` until refreshed; custom routing profiles rehydrated into `RoutingEngine`; non-secret provider configurations loaded without credentials.
  - Transactional provider refreshes: atomic replacement of active models, mark omitted models as stale, transaction rollback on failure preserving in-memory consistency.
  - Forensic corruption handling: corrupt database files preserved as `<name>.corrupt.<timestamp_ms>_<counter>.db` with millisecond collision resistance before in-memory fallback.
  - Honest degraded mode: health endpoint reports degraded status, reason, and mode (`wal`, `memory`, `in_memory_fallback`, `none`).
  - Strict privacy: zero credentials, API keys, bearer tokens, prompts, or message payloads persisted.
- **Authenticated Management API (Phase 7, Milestone P7-M1):**
  - `GET /api/providers`: Returns registered adapters, base URLs, locality, and credential presence without leaking secrets.
  - `POST /api/providers/{provider_id}/test`: Executes non-destructive health and latency probe (`test_connection(ctx)`), returning sanitized errors.
  - `GET /api/catalog`: Returns active and stale catalog models with provider filtering and capability flags.
  - `POST /api/catalog/refresh`: Initiates concurrency-safe live discovery for all or single provider with SQLite synchronization.
  - `GET /api/profiles`: Lists built-in and dynamic routing profiles with candidate order and retry configurations.
  - `GET /api/diagnostics`: Reports gateway operational status, persistence mode (WAL vs. degraded), and catalog/profile counts with file path and token sanitization.
- **Web Dashboard App Shell & Overview (Phase 7, Milestone P7-M2):**
  - `GET /dashboard`: Responsive, dark-first HTML application shell served via FastAPI with semantic sidebar navigation, top header, status pills, refresh controls, and overview metrics cards.
  - `GET /`: Clean HTTP 307 redirect to `/dashboard`.
  - Static asset delivery: `/dashboard/static/dashboard.css` and `/dashboard/static/dashboard.js` with zero external CDN dependencies.
  - Secure in-memory token authentication: `FREEFLOW_API_TOKEN` is held strictly in volatile page memory, never saved to `localStorage`, `sessionStorage`, cookies, query parameters, or disk.
  - Genuine API data rendering: Gateway status, SQLite WAL/degraded persistence health, provider counts, catalog counts, stale model counts, and active routing profiles are populated directly from `GET /api/diagnostics` and `GET /api/providers`.
- **Provider Management & Live Probe Interface (Phase 7, Milestone P7-M3):**
  - Functional sidebar navigation between Overview (`#overview`) and Providers (`#providers`) with accessible semantics (`aria-current="page"`).
  - Dedicated Provider Management view (`#providers-view`) rendering detailed cards for all registered providers (display name, id, locality badge, endpoint URL, credential presence, enabled status).
  - Explicit on-demand connection testing (`POST /api/providers/{provider_id}/test`) with per-provider duplicate click prevention, loading state, latency reporting, and sanitized error display.
- **Multi-Provider Management & Operational Integration (Step 4 & 4.1):**
  - Extended `ProviderItem` with orthogonal operational states: `configuration_state` (`configured` vs `unconfigured`), `connection_health` (`healthy`, `unhealthy`, `not_tested`, `unknown` - default `not_tested`), and `discovery_state` (`success`, `empty_success`, `unsupported`, `failed`, `not_attempted`).
  - Added `is_curated: bool = False` across `CatalogEntry`, `CatalogModelItem`, and `/api/catalog` to distinguish live-discovered endpoints from curated fallback models with distinct UI badges (`badge-curated` / `badge-discovered`).
  - Added operational guidance for unconfigured cloud providers with specific `required_env_vars` (`FREEFLOW_OPENAI_API_KEY`, etc.) rendered as callout boxes in the Web Dashboard.
  - Disabled providers reject connection tests cleanly returning `status="disabled"`, `latency_ms=None` without network calls; unchecked disabled providers preserve `not_tested` connection health and previously tested providers preserve historical results.
  - Application-scoped connection test store on `app.state.provider_test_results` eliminates cross-application state leakage.
  - Zero external network requests during startup; zero credential exposure. All 280 tests pass cleanly.
  - Strictly prevents implicit background probing on view load, navigation, or provider list refresh.
  - Per-provider in-memory probe result caching during the session.
  - XSS-safe DOM creation avoiding `innerHTML` interpolation of provider attributes.
- **Model Catalog Explorer & On-Demand Discovery Refresh (Phase 7, Milestone P7-M4):**
  - Activated Model Catalog in navigation with responsive hash routing (`#catalog`).
  - Dedicated Model Catalog view panel (`#catalog-view`) with cards layout, metadata tags, and capability badges.
  - Displays composite IDs (`<provider_id>:<model_id>`), provider ownership, locality classification (`Local` vs. `Hosted`), context window tokens, and last seen timestamps.
  - Honest Stale Model Presentation: models restored from SQLite are highlighted with distinct `Stale` badges and warning callouts explaining that live availability is unverified.
  - Client-side provider filtering dropdown without triggering implicit discovery requests.
  - Explicit on-demand discovery refresh (`POST /api/catalog/refresh`) supporting complete discovery, partial discovery reporting with sanitized provider error messages, duplicate click prevention, in-flight loading spinners, and automatic catalog re-fetching.
  - Zero token or secret leakage; DOM manipulation strictly uses `document.createElement` and `textContent`.
- **Routing Profile Explorer & Diagnostics Inspector (Phase 7, Milestone P7-M5):**
  - Activated Routing Profiles (`#profiles`, `#routing`) and Diagnostics (`#diagnostics`) in sidebar navigation, leaving the "Soon" badge exclusively on Settings.
  - Dedicated Routing Profiles panel (`#profiles-view`) rendering profile cards with name, read-only status badge, description, candidate priority sequence (#1 Primary, #2 Failover, etc.), retry budget (`max_retries`), timeout ceiling, and required capability tags.
  - Explicit operator disclaimer explaining read-only profile behavior without claiming runtime profile editing capabilities.
  - Dedicated Diagnostics Inspector panel (`#diagnostics-view`) rendering Gateway Runtime status, Persistence Subsystem operational state (WAL mode, availability, journal mode, degradation status with honest reason if degraded, schema version note), Subsystem Inventory counts (registered providers, catalog entries, stale models, active profiles), and Operational Warnings / Degradation Feed.
  - Manual on-demand refresh buttons (`#refresh-profiles-btn`, `#refresh-diagnostics-btn`) with in-flight loading spinners and duplicate-click guards.
  - Strictly prevents implicit background polling, implicit connection probing, or implicit discovery refreshes.
  - Zero secret or token leakage; all rendering uses `document.createElement` and `textContent`.
- **Reliability, Security Hardening & Usability Audit (Phase 8):**
  - Routing profile timeout enforcement: profile-level `timeout_seconds` is propagated to `ProviderContext` during execution.
  - Exception containment & failover: non-`ProviderError` unexpected adapter crashes are caught and normalized to retryable `ProviderUnavailableError`, preventing unhandled crashes, recording failures in telemetry/cooldown, and enabling failover to subsequent candidates.
  - Task cancellation preservation: `asyncio.CancelledError` is strictly unswallowed throughout routing and adapter lifecycles.
- **DeepSeek Provider Adapter (Step 5.1 & Step 5.1.2):**
  - `backend/providers/deepseek.py`: Implemented `DeepSeekAdapter` inheriting from `OpenAICompatibleAdapter`.
  - Base URL: `https://api.deepseek.com`, Chat endpoint: `/chat/completions`, Discovery endpoint: `/models`.
  - Authentication: Standard Bearer token via `FREEFLOW_DEEPSEEK_API_KEY` with fallback to `DEEPSEEK_API_KEY`.
  - Model Discovery & Metadata: Dynamic discovery from `/models` extracting `id`, `name`/`display_name`, `context_window`, and modalities. Sets `supports_vision=True` on `deepseek-flash` (image inputs) and `supports_vision=False` on `deepseek-v4-pro`. Both support streaming and text output. Missing dynamic context metadata remains `None` without falling back to curated values.
  - Curated Fallbacks: Provenance tracking via `is_curated=True` across official models (`deepseek-flash`, `deepseek-v4-pro`) with verified context window of `1,048,576` (1M) tokens matching official documentation. Retired legacy aliases (`deepseek-chat`, `deepseek-reasoner`) removed from curated offerings while retained in internal recognition for capability heuristics. Discovery failures raise `ProviderUnavailableError` without silently falling back to curated records.
  - Thinking Mode & Reasoning Boundaries: Reasoning content is never exposed on `ChatMessage` or `ChatCompletionResponse` and never merged into normal assistant content. Thinking-mode requests with tools are explicitly rejected with `InvalidRequestError` because FreeFlow AI does not preserve `reasoning_content` across multi-turn tool turns. Thinking-mode without tools and non-thinking-mode with tools are fully supported.
  - Error Normalization: Maps upstream 400 context-length to `ContextLengthError`, 400 invalid request to `InvalidRequestError`, 401 to `AuthenticationError`, 403 to `PermissionError`, 404 to `ModelNotFoundError`, 429 with `Retry-After` parsing to `RateLimitError`, and 5xx to `ProviderUnavailableError`.
  - Centralized Factory & Management Registration: Registered `deepseek` in `backend/providers/factory.py` (`SUPPORTED_PROVIDERS`, `_DEFAULT_BASE_URLS`, `_DISPLAY_NAMES`, config discovery, adapter instantiation) and added required env vars to `backend/management/routes.py`.
  - Zero secrets stored in SQLite; zero startup network calls. 17 unit/wire tests in `tests/test_provider_deepseek.py`.
- **OpenRouter Provider Adapter (Step 5.2):**
  - `backend/providers/openrouter.py`: Implemented `OpenRouterAdapter` inheriting from `OpenAICompatibleAdapter`.
  - Base URL: `https://openrouter.ai/api/v1`, Chat endpoint: `/chat/completions`, Discovery endpoint: `/models`. URL normalization ensures clean endpoint composition without duplicate path segments.
  - Authentication & Attribution: Standard `BearerTokenAuth` resolving `FREEFLOW_OPENROUTER_API_KEY` (primary) and `OPENROUTER_API_KEY` (fallback); resolves to `MissingAuth` when unconfigured. Protected `_build_headers` supports optional `HTTP-Referer` and `X-Title` attribution headers from `ProviderContext.extra_headers` while strictly stripping caller-supplied `Authorization` to prevent credential spoofing.
  - Dynamic Discovery & Capabilities: Parses upstream `data` array with strict evidence-based capability extraction without model-name heuristics: context length from `context_length`, vision from `"image" in architecture.input_modalities`, tools from `"tools" in supported_parameters`. Chat model filtering excludes embeddings and image-only output models while preserving valid chat models that lack optional metadata fields (e.g. `instruct_type`).
  - Curated Fallback: Minimal curated list (`openrouter/auto`) tagged `is_curated=True`. Failed dynamic discovery raises `ProviderUnavailableError` without silent fallback.
  - Error Normalization: Maps upstream 400 context-length to `ContextLengthError`, 400 invalid request to `InvalidRequestError`, 401 to `AuthenticationError`, 403 to `PermissionError`, 404 to `ModelNotFoundError`, 429 with `Retry-After` parsing to `RateLimitError`, and 5xx to `ProviderUnavailableError`.
  - Centralized Factory & Management Integration: Registered `openrouter` in `SUPPORTED_PROVIDERS` (8 total supported providers), default base URL, display name, env var resolution, and management required env vars.
  - Zero secrets stored in SQLite; zero startup network calls. 18 hermetic unit/wire tests in `tests/test_provider_openrouter.py`. All 315 tests pass.
- **Together AI Provider Adapter (Step 5.3):**
  - `backend/providers/together.py`: Implemented `TogetherAdapter` inheriting from `OpenAICompatibleAdapter`.
  - Base URL: `https://api.together.ai/v1`, Chat endpoint: `/chat/completions`, Discovery endpoint: `/models`. URL normalization prevents duplicated `/v1` segments.
  - Authentication & Security: Standard `BearerTokenAuth` resolving `FREEFLOW_TOGETHER_API_KEY` (primary) and `TOGETHER_API_KEY` (fallback); resolves to `MissingAuth` when unconfigured. Protected `_build_headers` ensures caller-supplied `Authorization` headers in any casing cannot override authentic bearer token credentials.
  - Dynamic Discovery & Model Filtering: Uses Together's `type == "chat"` primary filter for `/chat/completions`, strictly excluding `language` base models, embedding, image, code, and moderation types. Evidence-based capability extraction derives context length from `context_length`, vision from `architecture.input_modalities`, `capabilities.vision`, or `multimodal` flags, tools from `capabilities.tools` or `supported_parameters`, and streaming (`supports_streaming=True`). Unknown/missing metadata defaults to `None`/`False` without heuristic fabrication.
  - Curated Fallback: Minimal curated entry (`meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo`) explicitly tagged `is_curated=True`. Discovery failure raises normalized `ProviderError` without silent curated fallback; catalog retains prior models marked `is_stale=True`.
  - Error Normalization: Maps upstream 400 context length to `ContextLengthError`, 400 invalid request to `InvalidRequestError`, 401 to `AuthenticationError`, 403 to `PermissionError`, 404 to `ModelNotFoundError`, 429 with `Retry-After` parsing to `RateLimitError`, and 5xx to `ProviderUnavailableError`.
  - Centralized Factory & Management Integration: Registered `together` in `SUPPORTED_PROVIDERS` (9 total supported providers), default base URL, display name, env var resolution, and management required env vars.
  - Zero secrets stored in SQLite; zero startup network calls. 21 hermetic unit/wire tests in `tests/test_provider_together.py`. All 336 tests pass.
- **Perplexity Provider Adapter (Step 5.4):**
  - `backend/providers/perplexity.py`: Implemented `PerplexityAdapter` inheriting from `OpenAICompatibleAdapter`.
  - Base URL: `https://api.perplexity.ai`, Chat endpoint: `/chat/completions`, Discovery endpoint: `models_path = None` (Perplexity does not document a public dynamic `/models` endpoint; discovery is curated-only).
  - Authentication & Security: Standard `BearerTokenAuth` resolving `FREEFLOW_PERPLEXITY_API_KEY` (primary) and `PERPLEXITY_API_KEY` (fallback); resolves to `MissingAuth` when unconfigured. Protected `_build_headers` ensures caller-supplied `Authorization` headers cannot override authentic bearer token credentials.
  - Curated Catalog & Provenance: Minimal curated catalog of official Sonar native models (`sonar` with 128k context, `sonar-pro` with 200k context, `sonar-reasoning-pro` with 128k context). All entries tagged `is_curated=True`. `list_models` makes zero network requests.
  - Conservative Request Payload: `_build_chat_payload` forwards only standard sampling parameters (`model`, `messages`, `stream`, `temperature`, `max_tokens`, `top_p`, `stop`), omitting unsupported parameters like `tools` or search-specific flags.
  - Citation Handling: Preserves normalized message content and inline citation markers (`[1]`, `[2]`) intact. Root-level `citations` arrays are safely ignored by `_parse_chat_response` without corruption, error, or unapproved schema modification.
  - Error Normalization: Maps upstream 400 context length to `ContextLengthError`, 400 invalid request to `InvalidRequestError`, 401 to `AuthenticationError`, 403 to `PermissionError`, 404 to `ModelNotFoundError`, 429 with `Retry-After` parsing to `RateLimitError`, and 5xx to `ProviderUnavailableError`.
  - Centralized Factory & Management Integration: Registered `perplexity` in `SUPPORTED_PROVIDERS` (10 total supported providers), default base URL, display name, env var resolution, and management required env vars.
  - Zero secrets stored in SQLite; zero startup network calls. 20 hermetic unit/wire tests in `tests/test_provider_perplexity.py`. All 356 tests pass.
  - Unhandled 500 error sanitization: generic exception handler registered on FastAPI returns standard OpenAI error envelope (`api_error` / `internal_server_error`) with zero stack trace or path leakage.
  - Management error sanitization expansion: `sanitize_error` extended to eliminate `password` and `secret` patterns in addition to tokens, keys, and paths.
  - Request validation limits: added bounds on `model` (max 256), `role` (max 64), and `name` (max 64) against memory bloat.
  - Graceful shutdown lifecycle: `ProviderRegistry.aclose()` and `OllamaAdapter.aclose()` cleanly terminate underlying HTTP sessions on app lifespan shutdown before database closure.
  - Dashboard usability hardening: added redundant view switch guards preventing double-renders on hash changes, and `:focus-visible` styling for sidebar links to ensure keyboard accessibility.
- **Packaging, Distribution, CI/CD & Portfolio Release (Phase 9):**
  - Production `Dockerfile`: multi-stage Python 3.12-slim build with non-root security (`freeflow:freeflow`, UID 1000), volume persistence (`/data`), healthcheck instruction using Python `urllib.request` against `/health`, and deterministic `uv` dependency installation.
  - Local-first network isolation: documented host loopback publishing (`-p 127.0.0.1:8000:8000`) and Ollama host connectivity via `FREEFLOW_OLLAMA_BASE_URL=http://host.docker.internal:11434`.
  - Docker Compose operational template in [`docs/DEPLOYMENT.md`](DEPLOYMENT.md) with volume mounts, environment templates, and healthchecks.
  - Multi-OS GitHub Actions CI matrix ([`.github/workflows/ci.yml`](../.github/workflows/ci.yml)) testing across `ubuntu-latest` and `windows-latest` with dependency caching and least-privilege permissions. Live GitHub Actions run verified passing on both platforms (Run ID `42048841829`, conclusion: `success`).
  - Licensing audit: dependency licenses verified as permissive (MIT, BSD-3, Apache-2.0); project license held as provisional pending owner decision (OQ-001).
- **Multi-Provider Integration — Step 1: Authentication Architecture & OpenAI-Compatible Base:**
  - Implemented extensible `ProviderAuth` base strategy and concrete implementations in `backend/providers/auth.py`: `NoAuth` (explicit unauthenticated), `MissingAuth` (explicit unconfigured credentials with zero network attempts), `BearerTokenAuth` (Pydantic `SecretStr`-backed `Authorization: Bearer <token>`), and `HeaderApiKeyAuth` (custom header support).
  - Secret masking: credentials wrapped in `SecretStr` prevent secret leakage in `__repr__`, `__str__`, logs, and Pydantic model serialization.
  - Request-oriented authentication contract: async `apply(request: httpx.Request)` modifies outgoing request asynchronously before network dispatch.
  - Backward compatibility: `ProviderContext` preserves legacy `api_key` constructor argument and accessor property while distinguishing unspecified auth (`None`) from explicit unauthenticated execution (`NoAuth()`).
  - Base OpenAI-compatible adapter in `backend/providers/openai_compatible.py`: reusable template-method pattern with configurable paths, default headers, honest token usage normalization, structured HTTP and transport error mapping, subclass customization hooks, and HTTP client lifecycle ownership (`owns_http_client`).
  - Zero external network requests during test runs; mocked transports only. Zero database schema migrations.
- **Multi-Provider Integration — Step 2: Core Provider Adapter Implementations:**
  - Implemented 5 core provider adapters in `backend/providers/`:
    - `OpenAIAdapter`: official OpenAI endpoint (`/models`, `/chat/completions`), Bearer token auth, custom organization/project headers, capability detection, curated fallback models.
    - `GroqAdapter`: Groq LPU endpoint, dynamic `context_window` discovery extraction, rate-limit header parsing (`x-ratelimit-reset-requests`), curated models.
    - `MistralAdapter`: Mistral API endpoint, dynamic `max_context_length` discovery extraction, capability dict parsing, curated models.
    - `AnthropicAdapter`: native `ProviderAdapter` implementation targeting Messages API (`/messages`), `x-api-key` and `anthropic-version: 2023-06-01` headers, system-message extraction to top-level parameter, strict user/assistant message alternating, required `max_tokens` default, input/output token usage normalization, `stop_reason` mapping, Anthropic error taxonomy (including 529 `overloaded_error`), and client lifecycle management.
    - `GeminiAdapter`: native `ProviderAdapter` implementation targeting Google Gemini `generateContent` API, `x-goog-api-key` header, `systemInstruction` extraction, `user`/`model` role translation, `blockReason` safety handling, `usageMetadata` normalization, finishReason mapping, and client lifecycle management.
  - Zero external network requests during test runs; mocked transports only. Zero database schema migrations.
- **Multi-Provider Integration — Step 2.1: Core Provider Correctness Audit:**
  - Dynamic discovery correctness: eliminated silent curated catalog fallback on discovery failure; missing credentials raise `AuthenticationError` without network calls; empty API discovery returns `[]` distinctly; all statically curated models carry `is_curated=True` while live discovered models carry `is_curated=False`.
  - Pagination loops implemented: Anthropic cursor pagination (`has_more`, `after_id`) and Google Gemini page-token pagination (`nextPageToken`).
  - Conversation translation correctness: Anthropic and Gemini adapters explicitly reject unsupported roles (`tool`, `function`, etc.) via `InvalidRequestError` (no message is silently dropped); consecutive same-role messages are merged to strictly respect upstream alternating turn rules; empty/whitespace content is normalized safely to avoid upstream 400 rejections.
  - Non-chat / embedding filtering: OpenAI filters embeddings, audio, moderation, and image models; Groq filters `whisper` models; Mistral filters embeddings and models without chat capability; Gemini strictly requires `generateContent` in `supportedGenerationMethods`.
  - Output-token and context handling: user `max_tokens` is preserved; Anthropic supports configurable `default_max_tokens` (default 4096); Gemini omits `maxOutputTokens` when unspecified to enable native generation; unknown context windows remain `None`.
  - Zero external network requests during test runs; mocked transports only. Zero database schema migrations.
- **Multi-Provider Integration — Step 3: Provider Factory & Dynamic Startup Registration:**
  - Implemented centralized `ProviderFactory` (`backend/providers/factory.py`) discovering configuration from environment variables, SQLite persisted provider state, and adapter defaults for all 6 supported providers (OpenAI, Groq, Mistral, Anthropic, Gemini, Ollama).
  - Lifespan integration in `backend/main.py`: automatic adapter registration into `ProviderRegistry` on startup; clean HTTP client shutdown via `registry.aclose()` on shutdown. Zero network requests during startup.
  - Configuration precedence: `FREEFLOW_` prefixed variables take deterministic precedence over canonical variables (`FREEFLOW_OPENAI_API_KEY` > `OPENAI_API_KEY`); Gemini 4-tier fallback (`FREEFLOW_GEMINI_API_KEY` > `FREEFLOW_GOOGLE_API_KEY` > `GEMINI_API_KEY` > `GOOGLE_API_KEY`); environment overrides beat persisted SQLite custom base URLs and enabled states.
  - Missing credentials safety: unconfigured providers receive `MissingAuth`, preventing unauthorized network calls and automatically excluding them from profile routing candidate selection, while accurately reporting `has_credentials=False` in the Management API without leaking secrets.
  - Zero database schema migrations; zero credentials stored in SQLite or logs.
- **Tests:** 383 tests across 25 test modules (API v1, management API, dashboard shell/providers/catalog/profiles/diagnostics, persistence, health, auth, logging/redaction, mock provider, ollama adapter, model catalog, routing engine, reliability and security audit, packaging and config, provider auth strategies, OpenAI-compatible base adapter, OpenAI, Groq, Mistral, Anthropic, Gemini, DeepSeek, OpenRouter, Together AI, Perplexity, provider factory). All pass deterministically without external network calls.
- **Harder Extraction Variants, Per-Model Thinking Setting & Config Warning (`7034c8c` + config/collector hardening):**
  - Upgraded `eval/extraction_gen.py` and `docs/DATA_CARDS/extraction_review_sample_20.md` with five harder variants (`two_entities_distractor`, `conflicting_numbers`, `missing_null`, `messy_mixed_units`, `varied_clean`), tightened `verify_extraction` (`null` equality + unexpected-key rejection), and added verifier tests for every new case (`tests/test_eval_verifiers.py`).
  - Added per-model `thinking_mode_setting` recording (`resolve_thinking_mode_setting`) to `CollectedSample` in `eval/collector.py` and documented models/adapters where thinking cannot be disabled (`gemini-2.5-*`, reasoning-only architectures) in `docs/EVALUATION_PROTOCOL.md`.
  - Added `warn_unknown_freeflow_env_vars` (logs unknown `FREEFLOW_*` variable names only at startup, never values) in `backend/config.py` + `backend/main.py`, and added commented Gemini/Groq/OpenRouter placeholders to `.env.example`.
  - Enforced hardened Docker execution (`--network none`, `--read-only`, `--tmpfs /tmp:rw,noexec,nosuid,size=16m`, `--cpus 0.5`, `--memory 128m`, `--pids-limit 64`, `--security-opt no-new-privileges`, `python -I -`, hard timeout; no host fallback) in `eval/verifiers.py` for non-seed code items, keeping host `python -I` restricted strictly to the 5-item MIT offline seed.
  - Added `ChatCompletionRequest.disable_thinking`, `"think": false` support in `OllamaAdapter` (verified live on `ollama 0.40.22` with `qwen3.5:0.8b`), Gemini `thoughtsTokenCount` accounting in `GeminiAdapter`, `max_tokens >= 512` thinking floor + shared `GenerationParams` parity in `eval/collector.py`, contamination note in `docs/EVALUATION_PROTOCOL.md`, and `extra="ignore"` on `Settings` (`backend/config.py`) so non-`FREEFLOW_` provider keys in `.env` do not break startup.
  - Built `eval/extraction_gen.py` and generated `docs/DATA_CARDS/extraction_review_sample_20.md` (20 non-PII extraction items across 5 schemas) for owner manual review before scaling; updated `P13-T3` rules so sizing is proposed from real verified quotas rather than assumed.
- **Resumable Live-Discovery Collector (`P13-T4`):** Implemented `eval/collector.py` discovering model IDs strictly from active provider `list_models()` responses (never `config/prices.json`), persisting incremental cache-keyed JSONL (`SHA-256` over prompt hash, `composite_id`, and params), retrying `rate_limit` with configurable backoff, recording failures and unknown token/cost fields honestly (`None`), and breaking out local (`$0.00` API cost) vs. hosted simulated API cost in `summarize_samples`. Verified with 3 hermetic mock tests (`tests/test_eval_collector.py`) and live local Ollama (`ollama:qwen3.5:0.8b`) smoke + resume run (2/2 calls succeeded on run 1; 0 chat calls on run 2 cache resume).
- **Deterministic Verifiers & Adversarial Tests (`P13-T5`):** Implemented `eval/verifiers.py` covering all 5 task families deterministically (`verify_math` with `####`/boxed/decimal/fraction extraction, `verify_code` running assertions inside isolated `python -I` temp subprocesses with stripped env and timeouts, `verify_extraction` with strict JSON type checks distinguishing `bool` vs `int`, `verify_classification` rejecting multi-label hedging, and `verify_instruction_following` checking word/line/bullet/JSON/casing/substring/regex constraints); verified with 6 unit & adversarial test suites in `tests/test_eval_verifiers.py`.
- **Deterministic Frozen Splits & Manifest (`P13-T2`):** Implemented `eval/splits.py` (group-stratified 70/15/15 splitter with `seed=42`, OS-independent LF JSONL output, SHA-256 `manifest.json` generation, and `verify_manifest`/`load_and_verify_split` tamper checks) plus `eval/offline_seed.py` materializing the 25-item MIT offline seed (`data/eval_offline_seed/`, 15 train / 5 dev / 5 test) for offline verification while `P13-T3` sizing remains blocked on hosted `.env` keys; verified with 4 tests in `tests/test_eval_splits.py`.
- **Task Families, Data Cards & Eval Schema (`P13-T1`):** Selected 5 deterministically verifiable task families (`math`, `code`, `classification`, `instruction_following`, `extraction`), verified permissive upstream licenses & split sizes, and created `docs/DATA_CARDS/` (`README.md`, `gsm8k.md` [MIT], `mbpp_sanitized.md` [CC-BY-4.0], `banking77.md` [CC-BY-4.0], `ifeval.md` [Apache-2.0], `structured_extraction_v1.md` [MIT]) plus canonical `EvalItem` schema in `eval/schema.py` and tests in `tests/test_eval_schema.py`.
- **Phase 13 Protocol & Local-Model Cost Rule:** Created [`EVALUATION_PROTOCOL.md`](EVALUATION_PROTOCOL.md) (verifiable task families, frozen split/anti-leakage policy, live-discovery collector protocol, local-vs-hosted cost breakout rule, baselines, and bootstrap CI rules) and codified the local-model zero-API-cost policy in [`DATA_MODEL.md`](DATA_MODEL.md), `config/prices.json` (`local_zero_api_cost_providers`), and `backend/db/pricing.py` (local `ollama:*` incurs `$0.00` hosted API cost only when tokens are known, hardware/electricity excluded, and must be reported separately from hosted simulated API cost).
- **Request Events Privacy, Redaction & Unknown-Token Tests (`P12-T4`):** Added `tests/test_request_events.py` (3 hermetic end-to-end integration tests against real SQLite + `RequestEventRepository` + `PriceTable`) enforcing that sentinel prompt text, system messages, assistant replies, upstream keys, and Bearer tokens never reach any SQLite table or `GET /api/events` across non-streaming, SSE streaming, and failed routing requests; verifying unknown tokens (`mock:mock-no-usage`) and unlisted model prices (`mock:mock-chat-v1`) persist as SQL `NULL` / JSON `null` (`None`), never `0.0`; and verifying combined query filtering + pagination. Also hardened `backend/api/routes.py` (`sink_called` guard) so pre-execution routing errors (`ModelNotFoundError`, `UnsupportedCapabilityError`, etc.) are persisted cleanly.
- **Events API & Usage & Events Dashboard (`P12-T3`):** Added `GET /api/events` (`backend/management/routes.py`, `backend/management/models.py`) supporting `model`, `outcome_category`, and `routing_strategy` filters, `limit`/`offset` pagination, aggregate `summary`, and explicit `"Simulated cost at published prices"` disclosure without prompt/response fields. Implemented the "Usage & Events" (`#events`) view in `backend/dashboard/` (`dashboard.html`, `dashboard.css`, `dashboard.js`) guided by the `impeccable` UI skill and verified with `impeccable detect` (placeholders meeting WCAG contrast, safe `createElement`/`textContent` DOM nodes, tabular numerals, explicit `Unknown` badges, pagination, and real-data empty states), tested in `tests/test_management_api.py` and `tests/test_dashboard.py`.
- **Versioned Simulated Pricing (`P12-T2`):** Added `config/prices.json` (with published per-1M token rates, official `source_url`s, and `accessed_at: "2026-12-16"` for Gemini, Groq, OpenRouter free router, and local Ollama) and `backend/db/pricing.py` (`PriceTable`, `ModelPriceEntry`, `load_price_table`, `lookup_price`, `compute_simulated_cost_usd`). Wired simulated cost calculation into `backend/main.py`, `backend/api/deps.py`, and `_persist_request_event` in `backend/api/routes.py`, ensuring unknown models, null prices, or unknown token counts always store `NULL` (never `0.0`); verified in `tests/test_pricing.py`.
- **Metadata-only Request Events (`P12-T1`):** Upgraded SQLite schema to `PRAGMA user_version = 2` (`backend/db/schema.py`) adding the `request_events` table and indexes (`idx_request_events_timestamp`, `idx_request_events_outcome`, `idx_request_events_model`), plus `RequestEventRecord` (`extra="forbid"`) and `RequestEventRepository` (`save_event`, `list_events`, `get_summary`) in `backend/db/repositories.py`. Extended `RoutingDecisionEvent` with `candidate_list` and `RoutingEngine.complete_chat` with an optional `event_sink`, initialized `app.state.event_repo` in `backend/main.py`, and wired `_persist_request_event` across both non-streaming and SSE streaming outcomes in `backend/api/routes.py` storing operational metadata and `NULL` for unknown tokens/costs without ever persisting prompts or response text.
- **Feature-Flagged Credential Store (`P11-T4`):** Added `backend/providers/credentials.py` (`EnvOnlyCredentialStore` default + `KeyringCredentialStore` for Windows Credential Manager), gated behind `Settings.enable_credential_store` (`FREEFLOW_ENABLE_CREDENTIAL_STORE=false` by default per `OQ-005`). Integrated into `ProviderFactory` and `backend/main.py` lifespan with strict env > store precedence, zero plaintext SQLite persistence, and zero GET/log exposure; verified with 4 hermetic tests in `tests/test_credentials.py`.
- **SSE Streaming (`P11-T3`):** Added `ChatStreamChunk`, `ProviderAdapter.supports_streaming` capability flag, and `stream_chat` implementations across `OpenAICompatibleAdapter` (SSE), `OllamaAdapter` (NDJSON), `GeminiAdapter` (`streamGenerateContent?alt=sse`), `AnthropicAdapter` (Messages SSE), `DeepSeekAdapter` (thinking-mode guard), and `MockProviderAdapter` (while `PerplexityAdapter` declares `supports_streaming=False`). Added `RoutingEngine.stream_chat()` enforcing pre-first-token failover only (never switching providers after the first chunk). Updated `POST /v1/chat/completions` to emit `text/event-stream` SSE (`chat.completion.chunk` + `[DONE]`) when `stream=True`, and verified with 8 new streaming tests across API, routing, and adapters.
- **Primary Hosted Providers & Smoke Script (`P11-T2`):** Verified official documentation URLs, endpoints, auth, and free-tier rate-limit notes (accessed `2026-12-16`) for **Gemini**, **Groq**, and optional **OpenRouter** in `docs/PROVIDER_INTEGRATIONS.md` (marking the remaining 7 hosted adapters `mock-tested, not live-verified`). Hardened `GeminiAdapter._build_headers()` against caller header spoofing. Added `scripts/smoke_hosted.py` (owner-run, secret-safe: outputs only `provider: OK` or `provider: failed (<ErrorType>)`) and 4 hermetic tests in `tests/test_smoke_hosted.py`.
- **Generic OpenAI-Compatible Endpoint (`P11-T1`):** Reused `OpenAICompatibleAdapter` (`backend/providers/openai_compatible.py`) with optional `api_key`/`auth_header` parameters and header-spoofing protection in `_build_headers()`; added opt-in `openai_compat` discovery in `ProviderFactory` (active only when `FREEFLOW_OPENAI_COMPAT_BASE_URL` is configured) and management env guidance; verified against a real loopback fake HTTP server (`tests/test_openai_compatible_base.py`) and factory tests (`tests/test_provider_factory.py`).
- **Documentation reconciliation (`P11-T0`):** Reconciled stale docs, recorded owner decisions (`OQ-005` keyring off by default, `OQ-009` FreeFlow AI name, `ADR-0002` draft for Phase 18 multi-user deployment), added Router Track Phases 11–18 to `IMPLEMENTATION_PLAN.md`, created `INTERVIEW_NOTES.md` and `RESUME_FACTS.md`, and marked the 9 hosted adapters as `mock-tested, not live-verified` in `PROVIDER_INTEGRATIONS.md`.

---

## Partially implemented

- Phase 7: Web Dashboard (Milestones P7-M1, P7-M2, P7-M3, P7-M4, and P7-M5 complete; Settings view remains planned).

---

## Not started

- Phase 13 remaining (`P13-T3` prompt-set sizing & full assembly blocked on owner `.env` API keys and real quota checks; hosted collection & `P13-T6` score store await `P13-T3`).
- Phases 14–18 (learned router, evaluation report, guardrails, feedback loop, and `ADR-0002` multi-user deployment).
- Settings dashboard view and runtime routing profile editing.

---

## Current blockers & items blocked on API keys

1. **Blocked on owner local `.env` API keys (no keys stored or requested in chat):**
   - Live smoke verification of **Gemini** and **Groq** (`uv run python -m scripts.smoke_hosted`): both are currently **mock-tested, awaiting live smoke test**.
   - Live smoke verification of optional **OpenRouter** (`--include-openrouter`): **mock-tested, awaiting live smoke test**.
   - Live hosted catalog discovery (`POST /api/catalog/refresh` for hosted providers) and Phase 13 hosted data collection when external tiers are queried.
2. **Design / approval gates:**
   - `ADR-0002`: Drafted (`2026-12-16`); Phase 18 multi-user deployment cannot begin until written owner approval and host choice.

---

## Latest test status

**Run on 2026-12-16T19:54:33+05:30 (Harder Extraction + Thinking Recording + Unknown `FREEFLOW_*` Warning):**

| Tool | Command | Result |
|---|---|---|
| pytest | `uv run pytest -q` | 437 passed (exit 0) |
| ruff lint | `uv run ruff check .` | All checks passed (exit 0) |
| ruff format | `uv run ruff format --check .` | 221 files already formatted (exit 0) |
| mypy | `uv run mypy backend scripts eval` | Success: no issues found in 55 source files (exit 0) |

---

## Risks needing attention

- R-001/R-002: catalog honesty once providers exist.
- R-003: do not persist plaintext keys if Phase 3 starts before OQ-005 is decided.
- Docker Desktop daemon was not running on host during local check (`docker version 29.6.2` CLI present); start Docker Desktop before running scaled MBPP code verification.

Full list: [`RISKS_AND_OPEN_QUESTIONS.md`](RISKS_AND_OPEN_QUESTIONS.md).

---

## Next 1–3 recommended tasks

1. Owner reviews the 20 extraction items (`docs/DATA_CARDS/extraction_review_sample_20.md`) and confirms `uv run python -m scripts.smoke_hosted` passes once `.env` keys are ready.
2. Read actual free-tier quotas, propose a concrete `P13-T3` prompt-set size from them (do not assume `3,000–5,000`), and await owner approval before any hosted collection.
3. Ensure Docker Desktop is running when executing scaled MBPP code verification (`P13-T5`/`P13-T6`).

---

## Consistency notes

- Backend health endpoint, auth, mock provider, Ollama adapter, model catalog, routing engine, persistence, OpenAI-compatible API (`/v1`), management API (`/api`), and dashboard app shell (`/dashboard`) with provider management are implemented and tested.
- All `/api` routes strictly enforce Bearer token authentication.
- Dashboard holds the user token strictly in JavaScript page memory.
- Provider probing is purely on-demand and explicit.
- Zero secret leakage guaranteed across API responses, error envelopes, and static assets.
