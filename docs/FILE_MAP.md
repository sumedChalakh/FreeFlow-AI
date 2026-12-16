# File map

**Last updated:** 2026-12-16T19:46:52+05:30  
**Status:** Inventory of repository including backend gateway, 10 provider adapters + mock, `ProviderFactory`, Model Catalog, Routing Engine, SQLite v2 persistence (`request_events` + pricing), Management API (`/api/events`), Web Dashboard (`backend/dashboard/`, Usage & Events `#events`), offline evaluation pipeline (`eval/` + `docs/DATA_CARDS/` + `data/eval_offline_seed/`), 427 hermetic tests, Docker packaging, and GitHub Actions CI.

Update this file whenever files or folders are added, removed, moved, or change responsibility.

---

## Present now

| Path | Responsibility | Related docs |
|---|---|---|
| `AGENTS.md` | Mandatory agent protocol | This workflow |
| `README.md` | Comprehensive project overview, architecture, quickstart, API reference, verification | Product overview |
| `LICENSE` | MIT License (`Copyright (c) 2026 Sumed Chalakh`, `OQ-001`) | Licensing |
| `PRODUCT.md` | Durable product context for design tooling | Product truth |
| `Dockerfile` | Multi-stage Python 3.12-slim production container with non-root security and volume mounts | Deploy |
| `.dockerignore` | Build context ignore rules excluding caches, virtualenvs, credentials, and databases | Deploy |
| `.github/workflows/ci.yml` | GitHub Actions multi-OS CI workflow matrix (Ubuntu + Windows) | CI/CD |
| `.gitignore` | Ignore secrets, venvs, node_modules, DBs, `.impeccable/` | Security |
| `.env.example` | Placeholder environment variables with `FREEFLOW_` prefix | Setup, security |
| `config/prices.json` | Versioned published API pricing table with official source URLs and access dates (`P12-T2`) | Data, Cost |
| `FreeFlow_AI_Project_Plan_for_Cursor.md` | Owner-supplied original plan (historical) | Do not treat as live status |
| `pyproject.toml` | Package metadata, dependencies, tool config (ruff, mypy, pytest) | Setup |
| `uv.lock` | Locked dependency versions | Setup |
| `backend/__init__.py` | Backend package init | Architecture |
| `backend/main.py` | FastAPI app, `/health`, `/protected`, `/v1`, `/api` mounting, DB lifespan | API, security, persistence |
| `backend/api/__init__.py` | OpenAI API package exports | API |
| `backend/api/deps.py` | FastAPI dependencies (catalog, engine, token auth, registry, db) | API |
| `backend/api/errors.py` | OpenAI error handlers and exception mapping | API |
| `backend/api/models.py` | OpenAI-compatible request and response Pydantic models | API |
| `backend/api/routes.py` | OpenAI v1 endpoints (`/v1/models`, `/v1/chat/completions`) | API |
| `backend/management/__init__.py` | Management API package exports | API |
| `backend/management/models.py` | Management API Pydantic schemas (providers, catalog, profiles, diagnostics, events) | API |
| `backend/management/routes.py` | Authenticated `/api/*` management endpoints including `GET /api/events` | API |
| `backend/dashboard/__init__.py` | Web Dashboard package exports | Frontend |
| `backend/dashboard/routes.py` | Web Dashboard route handlers (`/dashboard`, `/` redirect) | Frontend |
| `backend/dashboard/templates/dashboard.html` | Web Dashboard application shell HTML template | Frontend |
| `backend/dashboard/static/dashboard.css` | Web Dashboard dark-first stylesheet | Frontend |
| `backend/dashboard/static/dashboard.js` | Web Dashboard client-side controller | Frontend |
| `backend/config.py` | `pydantic-settings` config with `FREEFLOW_` prefix & DB path | Setup, security |
| `backend/logger.py` | `structlog` logger with `SecretRedactor` processor | Security, logging |
| `backend/catalog/__init__.py` | Model Catalog package exports | Catalog |
| `backend/catalog/models.py` | CatalogEntry and CatalogRefreshResult models | Catalog |
| `backend/catalog/service.py` | ModelCatalog aggregation, discovery, and persistence hooks | Catalog, persistence |
| `backend/db/__init__.py` | SQLite persistence & pricing package exports | Persistence, data model |
| `backend/db/connection.py` | DatabaseManager, WAL pragmas, degraded mode, corrupt file preservation | Persistence, data model |
| `backend/db/pricing.py` | Versioned price loader and simulated cost calculator (`unknown -> None`) (`P12-T2`) | Persistence, Cost |
| `backend/db/repositories.py` | `CatalogRepository` and metadata-only `RequestEventRepository` | Persistence, catalog |
| `backend/db/schema.py` | PRAGMA user_version migrations and DDL for v1–v2 schema (`request_events`) | Persistence, data model |
| `backend/routing/__init__.py` | Routing and failover package exports | Routing |
| `backend/routing/models.py` | RoutingProfile, TargetResolution, RoutingDecisionEvent | Routing |
| `backend/routing/cooldown.py` | Deployment health tracking and cooldown windows | Routing |
| `backend/routing/resolver.py` | Colon-safe model resolution and candidate selection | Routing |
| `backend/routing/engine.py` | RoutingEngine orchestrator and bounded failover | Routing |
| `backend/providers/__init__.py` | Provider abstraction package exports | Architecture, providers |
| `backend/providers/anthropic.py` | Native Anthropic Claude Messages API adapter | Providers |
| `backend/providers/auth.py` | Extensible secret-safe ProviderAuth strategies (NoAuth, MissingAuth, BearerTokenAuth, HeaderApiKeyAuth) | Providers, security |
| `backend/providers/base.py` | Provider adapter protocol, request/response/stream models, capabilities, ProviderContext | Providers |
| `backend/providers/credentials.py` | Feature-flagged OS `keyring` / env-only credential store abstraction (`P11-T4`) | Providers, Security |
| `backend/providers/deepseek.py` | DeepSeek API adapter with thinking-mode boundaries and multimodal discovery | Providers |
| `backend/providers/errors.py` | Normalized error taxonomy and `ProviderError` hierarchy | Routing, providers |
| `backend/providers/factory.py` | Centralized ProviderFactory, configuration discovery, precedence, and startup registration | Providers, architecture |
| `backend/providers/gemini.py` | Native Google Gemini generateContent API adapter | Providers |
| `backend/providers/groq.py` | Groq high-speed LPU adapter (OpenAI-compatible base) | Providers |
| `backend/providers/mistral.py` | Mistral AI adapter (OpenAI-compatible base) | Providers |
| `backend/providers/mock.py` | Deterministic `MockProviderAdapter` for hermetic testing | Providers, testing |
| `backend/providers/ollama.py` | Local `OllamaAdapter` and capability normalization | Providers |
| `backend/providers/openai.py` | Official OpenAI API adapter (OpenAI-compatible base) | Providers |
| `backend/providers/openai_compatible.py` | Base template-method adapter for OpenAI-compatible providers | Providers |
| `backend/providers/openrouter.py` | OpenRouter multi-model router adapter with attribution headers and multimodal capability extraction | Providers |
| `backend/providers/perplexity.py` | Perplexity adapter for search-augmented inference with curated catalog and citation handling | Providers |
| `backend/providers/registry.py` | Decoupled adapter registry | Providers |
| `backend/providers/together.py` | Together AI adapter with type-based chat filtering and capability extraction | Providers |
| `tests/conftest.py` | Shared pytest fixtures (`TestClient`) | Testing |
| `tests/test_api_v1.py` | OpenAI v1 API endpoints, auth, and error tests (12 tests) | Testing, API |
| `tests/test_management_api.py` | Management `/api` endpoints, auth, operational states, disabled provider testing, events API, and sanitization tests (25 tests) | Testing, API |
| `tests/test_dashboard.py` | Web Dashboard routing, shell, navigation, provider probe, operational state badges, unconfigured guidance, catalog explorer, routing profiles, diagnostics inspector, and Usage & Events tests (35 tests) | Testing, Frontend |
| `tests/test_catalog.py` | Model Catalog aggregation, fault isolation, and filtering tests (10 tests) | Testing, catalog |
| `tests/test_credentials.py` | Hermetic tests for feature-flagged `CredentialStore`, fake keyring, and zero SQLite/API secret leakage (4 tests) | Testing, Security |
| `tests/test_persistence.py` | SQLite v1/v2 schema, startup restoration, `RequestEventRepository`, concurrency tests (15 tests) | Testing, persistence |
| `tests/test_pricing.py` | Versioned price table, simulated cost math, local zero-API-cost rule, and `None` tests (4 tests) | Testing, Cost |
| `tests/test_request_events.py` | Hermetic no-prompt-persistence DB enforcement, secret redaction, pagination/filters, and unknown token/price `None` tests (3 tests) | Testing, Security, Persistence |
| `tests/test_health.py` | Health endpoint tests (3 tests) | Testing, API |
| `tests/test_auth.py` | Auth rejection and success tests (6 tests) | Testing, security |
| `tests/test_logging.py` | Secret redaction tests (9 tests) | Testing, security |
| `tests/test_openai_compatible_base.py` | Contract and unit tests for OpenAI-compatible base adapter (11 tests) | Testing, providers |
| `tests/test_provider_anthropic.py` | Unit, wire-format, and audit tests for Anthropic adapter (16 tests) | Testing, providers |
| `tests/test_provider_auth.py` | Unit tests for provider auth strategies and ProviderContext integration (11 tests) | Testing, security, providers |
| `tests/test_provider_deepseek.py` | Unit, wire-format, thinking-mode, and capability tests for DeepSeek adapter (17 tests) | Testing, providers |
| `tests/test_provider_factory.py` | Precedence, startup registration, routing exclusion, and security tests for ProviderFactory (17 tests) | Testing, providers |
| `tests/test_provider_gemini.py` | Unit, wire-format, and audit tests for Google Gemini adapter (18 tests) | Testing, providers |
| `tests/test_provider_groq.py` | Unit, rate-limit, and audit tests for Groq adapter (10 tests) | Testing, providers |
| `tests/test_provider_mistral.py` | Unit, capability, and audit tests for Mistral adapter (9 tests) | Testing, providers |
| `tests/test_provider_openai.py` | Unit, contract, and audit tests for OpenAI adapter (10 tests) | Testing, providers |
| `tests/test_provider_openrouter.py` | Unit, wire-format, capability extraction, header protection, and error mapping tests for OpenRouter adapter (18 tests) | Testing, providers |
| `tests/test_provider_perplexity.py` | Unit, wire-format, Agent API translation, curated catalog, and error mapping tests for Perplexity adapter (47 tests) | Testing, providers |
| `tests/test_provider_together.py` | Unit, wire-format, type filtering, capability extraction, and error mapping tests for Together AI adapter (21 tests) | Testing, providers |
| `tests/test_providers.py` | Provider abstraction, mock, error, and registry tests (19 tests) | Testing, providers |
| `tests/test_ollama.py` | Ollama discovery, health, chat, and capability tests (21 tests) | Testing, providers |
| `tests/test_routing.py` | Routing engine, failover, cooldown, and telemetry tests (11 tests) | Testing, routing |
| `tests/test_reliability_and_security.py` | Reliability, timeout override, exception containment, 500 mapping, input bounds, sanitization, and shutdown tests (12 tests) | Testing, Security, Reliability |
| `tests/test_packaging_and_config.py` | Configuration defaults, environment overrides, Dockerfile structure, and CI workflow tests (6 tests) | Testing, Setup, CI/CD |
| `docs/README.md` | Documentation map | All docs |
| `docs/PRODUCT_REQUIREMENTS.md` | FR/NFR | Requirements |
| `docs/IMPLEMENTATION_PLAN.md` | Phases and task IDs | Plan |
| `docs/PROJECT_STATUS.md` | Live status | Status |
| `docs/ARCHITECTURE.md` | System design | Architecture |
| `docs/DATA_MODEL.md` | SQLite design | Data |
| `docs/EVALUATION_PROTOCOL.md` | Frozen splits, task families, local-vs-hosted cost rule, collector protocol, baselines | Evaluation |
| `docs/DATA_CARDS/README.md` | Index of verified Phase 13 datasets (`P13-T1`) | Evaluation, Data |
| `docs/DATA_CARDS/gsm8k.md` | Data card for `openai/gsm8k` (`math`, MIT) | Evaluation, Data |
| `docs/DATA_CARDS/mbpp_sanitized.md` | Data card for `google-research-datasets/mbpp` `sanitized` (`code`, CC-BY-4.0) | Evaluation, Data |
| `docs/DATA_CARDS/banking77.md` | Data card for `PolyAI/banking77` (`classification`, CC-BY-4.0) | Evaluation, Data |
| `docs/DATA_CARDS/ifeval.md` | Data card for `google/IFEval` (`instruction_following`, Apache-2.0) | Evaluation, Data |
| `docs/DATA_CARDS/structured_extraction_v1.md` | Data card for `freeflow-extraction-v1` (`extraction`, MIT) | Evaluation, Data |
| `docs/DATA_CARDS/extraction_review_sample_20.md` | 20-item manual quality-check review sample for `freeflow-extraction-v1` | Evaluation, Data |
| `data/eval_offline_seed/` | Frozen 25-item MIT offline seed (`train.jsonl`, `dev.jsonl`, `test.jsonl`, `manifest.json` with SHA-256 hashes) | Evaluation, Data |
| `eval/__init__.py` | Evaluation package init | Evaluation |
| `eval/collector.py` | Resumable, rate-limit-aware, cache-keyed collector using live provider discovery (`P13-T4`) | Evaluation, Data |
| `eval/extraction_gen.py` | Deterministic MIT synthetic structured extraction generator + 20-item review sample CLI | Evaluation, Data |
| `eval/offline_seed.py` | Deterministic 25-item MIT seed generator and manifest materializer (`P13-T2`) | Evaluation, Data |
| `eval/schema.py` | Canonical `EvalItem`, `TaskFamily`, and `SplitName` Pydantic models (`P13-T1`) | Evaluation, Data |
| `eval/splits.py` | Deterministic group-stratified 70/15/15 splitter and SHA-256 manifest verifier (`P13-T2`) | Evaluation, Data |
| `eval/verifiers.py` | Deterministic programmatic verifiers across all 5 task families (`P13-T5`) | Evaluation, Testing |
| `tests/test_eval_schema.py` | Data-card presence and `EvalItem` validation/hash tests (2 tests) | Testing, Evaluation |
| `tests/test_eval_splits.py` | Split determinism, group isolation, tamper detection, and seed manifest tests (4 tests) | Testing, Evaluation |
| `tests/test_eval_verifiers.py` | Normal and adversarial unit tests for all 5 verifiers (6 tests) | Testing, Evaluation |
| `tests/test_eval_collector.py` | Hermetic live-discovery, cache-key resume, rate-limit, thinking-budget, and unknown-usage collector tests (4 tests) | Testing, Evaluation |
| `tests/test_extraction_gen.py` | Deterministic synthetic extraction generator and 20-item review sync tests (2 tests) | Testing, Evaluation |
| `docs/API_SPECIFICATION.md` | Proposed HTTP API | API |
| `docs/MODEL_CATALOG.md` | Catalog rules | Catalog |
| `docs/ROUTING_AND_FAILOVER.md` | Router policy | Routing |
| `docs/PROVIDER_INTEGRATIONS.md` | Adapters | Providers |
| `docs/FRONTEND_SPECIFICATION.md` | Dashboard | Frontend |
| `docs/SECURITY_AND_PRIVACY.md` | Threat model | Security |
| `docs/TESTING_STRATEGY.md` | Test policy | Testing |
| `docs/DEVELOPMENT_SETUP.md` | How to run | Setup |
| `docs/DEPLOYMENT.md` | Local vs future prod | Deploy |
| `docs/FILE_MAP.md` | This inventory | — |
| `docs/CHANGELOG.md` | Significant changes | Changelog |
| `docs/SESSION_LOG.md` | Session audit | Sessions |
| `docs/RISKS_AND_OPEN_QUESTIONS.md` | Risks and OQs | Risks |
| `docs/decisions/ADR-0001-local-first-architecture.md` | Local-first ADR | Architecture |
| `docs/decisions/ADR-0002-public-multi-user-deployment.md` | Public multi-user deployment architecture ADR (draft) | Architecture, Security |
| `docs/INTERVIEW_NOTES.md` | Plain-language architecture & evaluation notes | Portfolio |
| `docs/RESUME_FACTS.md` | Verified resume claims linked to result files | Portfolio |
| `scripts/__init__.py` | Utility scripts package init | Operations |
| `scripts/smoke_hosted.py` | Owner-run secret-safe manual smoke test for Gemini, Groq, and optional OpenRouter | Providers, Testing |
| `tests/test_smoke_hosted.py` | Hermetic tests for `scripts/smoke_hosted.py` output format and zero secret leakage (4 tests) | Testing, Providers |

---

## Planned (Router Track — Phases 11–18)

| Path | Responsibility | Phase |
|---|---|---|
| `docs/ROUTER_DESIGN.md` | Learned router features, labels, policy, shadow mode | P14 |
| `docs/RESULTS/` | Script-generated evaluation outputs only | P15 |
| `docs/GUARDRAILS.md` | Threat model, input/output checks, context budgeting | P16 |
| `docs/FEEDBACK_LOOP.md` | Opt-in sampling, scoring, drift, retraining, promotion | P17 |

---

## Intentionally absent

- Separate `frontend/` Node workspace: superseded by zero-CDN HTML/CSS/JS served directly from `backend/dashboard/`.
