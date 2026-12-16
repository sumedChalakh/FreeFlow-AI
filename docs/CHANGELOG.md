# Changelog

**Last updated:** 2026-12-16T19:54:33+05:30  

Timestamped significant changes. Do not paste full diffs. Use real Asia/Kolkata times.

---

## 2026-12-16T19:54:33+05:30 — Harder Extraction Variants, Thinking-Mode Recording & Unknown `FREEFLOW_*` Startup Warning

**Summary:** Upgraded `freeflow-extraction-v1` with harder variants (`two_entities_distractor`, `conflicting_numbers`, `missing_null`, `messy_mixed_units`, and `varied_clean`) + strict `null`/unexpected-key verifier tests, added per-model `thinking_mode_setting` recording to `CollectedSample` (documenting models where thinking cannot be disabled), added a startup warning for unknown `FREEFLOW_*` variable names (names only, never values), and documented exact provider env vars in `.env.example`.

**Changed areas / files:**
- Modified `eval/extraction_gen.py`, `eval/verifiers.py`, `docs/DATA_CARDS/structured_extraction_v1.md`, `docs/DATA_CARDS/extraction_review_sample_20.md`, `tests/test_eval_verifiers.py`, `tests/test_extraction_gen.py`: Added harder distractor/conflict/null/mixed-unit variants and verifier tests (`7034c8c`).
- Modified `eval/collector.py`, `docs/EVALUATION_PROTOCOL.md`, `tests/test_eval_collector.py`: Added `resolve_thinking_mode_setting()` and `thinking_mode_setting` field on `CollectedSample`, plus documented per-model non-disableable cases.
- Modified `backend/config.py`, `backend/main.py`, `.env.example`, `tests/test_packaging_and_config.py`: Added `KNOWN_FREEFLOW_ENV_VARS`, `find_unknown_freeflow_env_vars`, `warn_unknown_freeflow_env_vars` (names only), and commented placeholders for Gemini/Groq/OpenRouter.
- Updated `docs/PROJECT_STATUS.md`, `docs/RESUME_FACTS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Startup logs warn about mistyped `FREEFLOW_*` names without exposing values, `.env.example` shows all Gemini/Groq/OpenRouter env vars, and the 20-item extraction sample now exercises realistic distractors, conflicts, nulls, and unit conversions.

**Technical impact:** Eliminates false-positive extraction passes on extra keys/type coercions and preserves per-model thinking transparency in collected JSONL artifacts.

---

## 2026-12-16T19:46:52+05:30 — Phase 13 Pre-Scaling Safeguards (Docker Sandbox, Thinking Policy, Contamination Note & Extraction Review)

**Summary:** Completed all four pre-scaling safeguards requested after offline Phase 13 approval: hardened Docker sandbox execution for non-seed Python code tasks, Qwen3.5-0.8B thinking-mode parity policy (`"think": false` where supported or `max_tokens >= 512` + reasoning token accounting, identical `GenerationParams` across models), benchmark contamination disclosure in `EVALUATION_PROTOCOL.md`, and a deterministic synthetic extraction generator (`eval/extraction_gen.py`) with 20 review items (`docs/DATA_CARDS/extraction_review_sample_20.md`). Also set `extra="ignore"` on `Settings` (`backend/config.py`) so non-`FREEFLOW_` keys in a user's `.env` do not trigger Pydantic validation errors.

**Changed areas / files:**
- Modified `eval/verifiers.py`, `eval/offline_seed.py`, `docs/DATA_CARDS/mbpp_sanitized.md`, `tests/test_eval_verifiers.py`: Enforced `--network none --read-only --cpus 0.5 --memory 128m --pids-limit 64 --security-opt no-new-privileges` Docker sandbox for scaled code tasks, keeping `python -I` strictly for the 5-item MIT offline seed (`d75c7fe`).
- Modified `backend/providers/base.py`, `backend/providers/ollama.py`, `backend/providers/gemini.py`, `backend/config.py`, `eval/collector.py`, `docs/EVALUATION_PROTOCOL.md`, `tests/*`: Added `disable_thinking` / `"think": false`, `thoughtsTokenCount` accounting, `max_tokens >= 512` validator, contamination note, quota-derived sizing rule, and `Settings` `.env` `extra="ignore"` fix (`b41946e`).
- Created `eval/extraction_gen.py`, `docs/DATA_CARDS/extraction_review_sample_20.md`, `tests/test_extraction_gen.py`; updated `docs/DATA_CARDS/structured_extraction_v1.md`, `docs/IMPLEMENTATION_PLAN.md`, `docs/FILE_MAP.md`, `docs/PROJECT_STATUS.md`, `docs/RESUME_FACTS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Developers can store `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, and `GROQ_API_KEY` in `.env` without breaking `Settings()`, inspect the 20 synthetic extraction items directly, and run Qwen3.5-0.8B cleanly with `think=false`.

**Technical impact:** Eliminates silent host-subprocess fallback on scaled code tasks and enforces equal generation settings across model tiers.

---

## 2026-12-16T19:34:52+05:30 — Phase 13 (`P13-T4`): Resumable Live-Discovery Collector

**Summary:** Implemented `eval/collector.py` providing resumable, cache-keyed (`SHA-256` over prompt hash, `composite_id`, and params), rate-limit-aware collection across live-discovered provider models (`ProviderAdapter.list_models()` / `ModelCatalog`), never reading model IDs from `config/prices.json`. Separates local `$0.00` API cost from hosted simulated API cost, preserves `None` on unknown tokens/prices, and records failures honestly. Verified with hermetic mock tests (`tests/test_eval_collector.py`) and a live local Ollama run (`ollama:qwen3.5:0.8b`). Stopped at the offline Phase 13 boundary (`P13-T3` sizing remains blocked on hosted `.env` API keys).

**Changed areas / files:**
- Created `eval/collector.py`: `GenerationParams`, `LiveTarget`, `CollectedSample`, `make_cache_key`, `discover_live_targets`, `collect_split`, `summarize_samples`, and CLI entrypoint.
- Created `tests/test_eval_collector.py`: Added 3 hermetic tests for live model discovery (never `prices.json`), cache-key resume + rate-limit retry, and failure/unknown-usage honesty.
- Updated `docs/FILE_MAP.md`, `docs/IMPLEMENTATION_PLAN.md`, `docs/PROJECT_STATUS.md`, `docs/INTERVIEW_NOTES.md`, `docs/RESUME_FACTS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Offline evaluation collection now runs against local Ollama (`qwen3.5:0.8b`) cleanly with zero redundant calls on resume.

**Technical impact:** Completes all offline Phase 13 tasks (`P13-T1`, `P13-T2`, `P13-T5`, `P13-T4`). Paused before `P13-T3` prompt-set sizing pending owner `.env` keys and quota checks.

---

## 2026-12-16T19:30:53+05:30 — Phase 13 (`P13-T5`): Deterministic Verifiers & Adversarial Tests

**Summary:** Implemented deterministic programmatic verifiers for all 5 evaluation task families (`math`, `code`, `extraction`, `classification`, `instruction_following`) in `eval/verifiers.py`, including isolated `python -I` subprocess code execution with timeout protection and strict type/hedging checks, verified with unit and adversarial tests in `tests/test_eval_verifiers.py`.

**Changed areas / files:**
- Created `eval/verifiers.py`: `VerificationResult`, `verify_math`, `verify_code`, `verify_extraction`, `verify_classification`, `verify_instruction_following`, and `verify_item`.
- Created `tests/test_eval_verifiers.py`: Added 6 normal + adversarial test suites covering right-number-wrong-final math, infinite-loop timeouts, `bool`-vs-`int` extraction traps, multi-label classification hedging, and constraint compliance.
- Updated `docs/FILE_MAP.md`, `docs/IMPLEMENTATION_PLAN.md`, `docs/PROJECT_STATUS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Evaluation scoring is 100% deterministic and offline without relying on judge models.

**Technical impact:** Code execution is isolated per prompt in a temporary directory with stripped env and timeout enforcement.

---

## 2026-12-16T19:28:29+05:30 — Phase 13 (`P13-T2`): Frozen Stratified Splits & SHA-256 Manifest Verification

**Summary:** Implemented `eval/splits.py` (deterministic group-stratified 70/15/15 splitter with fixed `seed=42`, LF JSONL persistence, and SHA-256 tamper detection via `verify_manifest` / `load_and_verify_split`) and `eval/offline_seed.py`, freezing the 25-item MIT offline seed splits (`15 train / 5 dev / 5 test`) into `data/eval_offline_seed/`. Left `P13-T3` full prompt-set sizing blocked on owner `.env` API keys.

**Changed areas / files:**
- Created `eval/splits.py`: `SplitRatios`, `SplitManifest`, `assign_splits`, `freeze_splits`, `verify_manifest`, `load_and_verify_split`.
- Created `eval/offline_seed.py` and generated `data/eval_offline_seed/{train.jsonl,dev.jsonl,test.jsonl,manifest.json}`.
- Modified `.gitignore`: Track `data/eval_offline_seed/` while continuing to ignore runtime/large `data/*` artifacts.
- Created `tests/test_eval_splits.py`: Added 4 tests covering determinism, `group_id` split disjointness, SHA-256 tamper rejection, and committed seed integrity.
- Updated `docs/FILE_MAP.md`, `docs/IMPLEMENTATION_PLAN.md`, `docs/PROJECT_STATUS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Evaluation splits cannot silently drift across runs; any edit to `test.jsonl` triggers a hash mismatch failure.

**Technical impact:** Reusable split/freeze infrastructure ready for `P13-T3` once live hosted quotas are verified.

---

## 2026-12-16T19:26:08+05:30 — Phase 13 (`P13-T1`): Verified Task Families, Data Cards & `EvalItem` Schema

**Summary:** Selected 5 deterministically verifiable task families (`math`, `code`, `classification`, `instruction_following`, `extraction`), verified upstream dataset licenses & sizes (avoiding `ag_news` due to unknown/non-commercial metadata), created per-dataset data cards in `docs/DATA_CARDS/`, and added the `eval/` package (`eval/schema.py`) with `EvalItem` validation and deterministic prompt hashing.

**Changed areas / files:**
- Created `docs/DATA_CARDS/README.md`, `gsm8k.md` (MIT), `mbpp_sanitized.md` (CC-BY-4.0), `banking77.md` (CC-BY-4.0), `ifeval.md` (Apache-2.0), `structured_extraction_v1.md` (MIT).
- Created `eval/__init__.py`, `eval/schema.py`: Added `TaskFamily`, `SplitName`, `EvalItem` (`extra="forbid"`), and `prompt_sha256()`.
- Created `tests/test_eval_schema.py`: Added 2 tests verifying data-card completeness and schema validation/hash determinism.
- Updated `docs/FILE_MAP.md`, `docs/IMPLEMENTATION_PLAN.md`, `docs/PROJECT_STATUS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Evaluation benchmark choices and license provenance are documented before assembling or collecting prompt splits.

**Technical impact:** `eval/` package established and typed cleanly under `mypy backend scripts eval`.

---

## 2026-12-16T19:24:14+05:30 — Evaluation Protocol & Local-Model Simulated Cost Rule

**Summary:** Documented the unambiguous single rule for local-model cost in `docs/DATA_MODEL.md`, `docs/EVALUATION_PROTOCOL.md`, `config/prices.json`, and `backend/db/pricing.py`: verified local runtimes (`ollama`) incur `$0.00` hosted API token cost when tokens are known (`None` when unknown), hardware/electricity are excluded, and evaluation comparisons must report local share separately from hosted simulated API cost. Also established `docs/EVALUATION_PROTOCOL.md` before Phase 13 data work, specifying live-discovered model IDs for the collector rather than reading `config/prices.json`.

**Changed areas / files:**
- Created `docs/EVALUATION_PROTOCOL.md`: Task families, frozen split/hash rules, live-discovery collector protocol, local-vs-hosted cost separation rule, baselines, and bootstrap CI rules.
- Modified `config/prices.json`, `backend/db/pricing.py`, `tests/test_pricing.py`: Added `local_zero_api_cost_providers` rule (`ollama`) requiring known token counts (`None` when unknown) and verified with `test_local_ollama_zero_api_cost_rule_requires_known_tokens`.
- Updated `docs/DATA_MODEL.md`, `docs/FILE_MAP.md`, `docs/PROJECT_STATUS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Local Ollama calls report `$0.00` API cost uniformly when usage tokens are reported and remain `unknown` when omitted.

**Technical impact:** Pre-Phase 13 governance locked before dataset/verifier/collector implementation.

---

## 2026-12-16T19:12:59+05:30 — Phase 12 (`P12-T4`): No-Prompt-Persistence, Redaction, Pagination & Unknown-Token Tests

**Summary:** Added hermetic end-to-end integration tests (`tests/test_request_events.py`) verifying that sentinel prompt text, system messages, assistant replies, upstream keys, and Bearer tokens never reach any SQLite table or `GET /api/events` across non-streaming, SSE streaming, and failed routing paths; verifying unknown tokens and unknown model prices stay `NULL` (`None`) rather than `0.0`; and verifying combined query filtering + pagination. Also tightened pre-execution routing failure event persistence in `backend/api/routes.py` using a `sink_called` guard.

**Changed areas / files:**
- Created `tests/test_request_events.py`: Added 3 comprehensive privacy, unknown-token/price, and pagination/filter integration tests.
- Modified `backend/api/routes.py`: Replaced `provider_id` check with `sink_called` guard so pre-execution routing errors (`ModelNotFoundError`, `UnsupportedCapabilityError`, cooldown exhaustion) consistently persist failure metadata without double-recording.
- Updated `docs/TESTING_STRATEGY.md`, `docs/FILE_MAP.md`, `docs/IMPLEMENTATION_PLAN.md`, `docs/PROJECT_STATUS.md`, `docs/INTERVIEW_NOTES.md`, `docs/RESUME_FACTS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Pre-execution routing failures (e.g., unknown model 404s) now appear consistently in `GET /api/events` and Usage & Events while remaining strictly metadata-only.

**Technical impact:** Completes Phase 12 (`P12-T1`–`P12-T4`) with 411 passing hermetic tests; paused at Phase 12 exit gate for owner review before Phase 13.

---

## 2026-12-16T19:09:54+05:30 — Phase 12 (`P12-T3`): `GET /api/events` & Usage & Events Dashboard Page

**Summary:** Added authenticated `GET /api/events` (filtering by `model`, `outcome_category`, and `routing_strategy`, plus `limit`/`offset` pagination and aggregate simulated-cost summary) and built the "Usage & Events" (`#events`) view in `backend/dashboard/` using only real API data, safe DOM construction, tabular numerals, explicit `Unknown` badges for missing tokens/prices, and clear `"Simulated Cost at Published Prices"` labels.

**Changed areas / files:**
- Modified `backend/management/models.py`, `backend/management/routes.py`: Added `RequestEventItem`, `RequestEventSummary`, `RequestEventListResponse`, and `GET /api/events`.
- Modified `backend/dashboard/templates/dashboard.html`, `backend/dashboard/static/dashboard.css`, `backend/dashboard/static/dashboard.js`: Added `#nav-link-events` and `#events-view` with filters, summary strip, paginated metadata table, and empty/error states guided by `impeccable`.
- Modified `tests/test_management_api.py`, `tests/test_dashboard.py`: Added integration tests for `/api/events` auth/filtering/pagination and dashboard Usage & Events rendering.
- Updated `docs/API_SPECIFICATION.md`, `docs/FRONTEND_SPECIFICATION.md`, `docs/IMPLEMENTATION_PLAN.md`, `docs/PROJECT_STATUS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Operators can inspect metadata-only request history, filter by model/outcome/strategy, page through events, and view simulated cost at published prices inside the local dashboard.

**Technical impact:** Completes Phase 12 API and UI visibility; zero prompt/response fields exposed or stored.

---

## 2026-12-16T19:04:42+05:30 — Phase 12 (`P12-T2`): Versioned Pricing Table & Simulated Cost Calculation

**Summary:** Added `config/prices.json` (versioned published per-1M token pricing with official `source_url` and `accessed_at` date `2026-12-16`) and `backend/db/pricing.py` to compute `simulated_cost_usd` (`prompt_tokens * input_rate + completion_tokens * output_rate`) during request event persistence. Unlisted models, null rates, and unknown token counts always preserve `None` (`NULL`), never `0.0`.

**Changed areas / files:**
- Created `config/prices.json`: Versioned published rates (`schema_version: 2026-12-16.1`) with source URLs (`ai.google.dev`, `groq.com`, `openrouter.ai`, `ollama.com`) and access dates.
- Created `backend/db/pricing.py` & updated `backend/db/__init__.py`: Added `ModelPriceEntry`, `PriceTable`, `load_price_table`, `lookup_price`, and `compute_simulated_cost_usd`.
- Modified `backend/api/deps.py`, `backend/api/routes.py`, `backend/main.py`: Loaded `app.state.price_table` at startup and computed `simulated_cost_usd` inside `_persist_request_event`.
- Created `tests/test_pricing.py`: Added 3 unit tests covering source/date metadata, known cost calculation, and unknown-price/unknown-token `None` preservation.
- Updated `docs/DATA_MODEL.md`, `docs/FILE_MAP.md`, `docs/IMPLEMENTATION_PLAN.md`, `docs/PROJECT_STATUS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Persisted request events for priced models with known usage counts now record simulated cost at published prices; unknown values remain explicitly `null`.

**Technical impact:** Simulated costs are computed deterministically without external calls and isolated from free-tier quota billing.

---

## 2026-12-16T19:00:13+05:30 — Phase 12 (`P12-T1`): Metadata-Only `request_events` SQLite Migration

**Summary:** Upgraded SQLite schema to v2 (`PRAGMA user_version = 2`), adding the `request_events` table and `RequestEventRecord` / `RequestEventRepository` to record per-request routing metadata, token counts (`NULL` when unknown), outcome categories, retries, and `simulated_cost_usd` (`NULL` until `P12-T2` price table wiring) without ever persisting prompt, message, or response text. Wired metadata event emission across non-streaming and SSE streaming paths in `POST /v1/chat/completions`.

**Changed areas / files:**
- Modified `backend/db/schema.py`, `backend/db/repositories.py`, `backend/db/__init__.py`: Added `SCHEMA_V2` (`request_events` + 3 indexes), `_migrate_v2`, `RequestEventRecord` (`extra="forbid"`), and `RequestEventRepository` (`save_event`, `list_events`, `get_summary`).
- Modified `backend/routing/models.py`, `backend/routing/engine.py`: Added `candidate_list` to `RoutingDecisionEvent` and optional `event_sink` on `complete_chat`.
- Modified `backend/api/deps.py`, `backend/api/routes.py`, `backend/main.py`: Initialized `app.state.event_repo` and wired `_persist_request_event` for non-streaming and streaming completions and pre-execution errors.
- Modified `tests/test_persistence.py`: Updated v2 schema assertion and added `test_v1_to_v2_migration_and_request_event_repository`.
- Updated `docs/DATA_MODEL.md`, `docs/IMPLEMENTATION_PLAN.md`, `docs/PROJECT_STATUS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Requests through `/v1/chat/completions` now record metadata-only operational events into SQLite when initialized.

**Technical impact:** Schema version bumped `1 -> 2`; existing v1 SQLite files upgrade cleanly in place without data loss.

---

## 2026-12-16T18:49:51+05:30 — Phase 11 (`P11-T4`): Feature-Flagged Secure Credential Store (`OQ-005`)

**Summary:** Implemented `backend/providers/credentials.py` providing `EnvOnlyCredentialStore` (active default) and `KeyringCredentialStore` (for OS Credential Manager / Windows `keyring`), gated behind `Settings.enable_credential_store` (`FREEFLOW_ENABLE_CREDENTIAL_STORE=false` by default per `OQ-005`). Integrated optional credential lookup into `ProviderFactory` and `backend/main.py` lifespan with strict `env > keyring` precedence, keeping credential write HTTP APIs disabled and ensuring zero secrets ever appear in SQLite, GET responses, logs, or test fixtures. Completed Phase 11 exit-gate documentation updates across `README.md`, `docs/SECURITY_AND_PRIVACY.md`, `docs/DATA_MODEL.md`, `docs/PROVIDER_INTEGRATIONS.md`, `docs/IMPLEMENTATION_PLAN.md`, `docs/FILE_MAP.md`, `docs/PROJECT_STATUS.md`, `docs/INTERVIEW_NOTES.md`, `docs/RESUME_FACTS.md`, `docs/CHANGELOG.md`, and `docs/SESSION_LOG.md`. Verified with 402 passing tests.

**Changed areas / files:**
- Created `backend/providers/credentials.py`: Added `CredentialStore`, `EnvOnlyCredentialStore`, `KeyringCredentialStore`, `create_credential_store`, and typed exceptions.
- Modified `backend/config.py`, `.env.example`: Added `enable_credential_store: bool = False` (`FREEFLOW_ENABLE_CREDENTIAL_STORE`).
- Modified `backend/providers/__init__.py`, `backend/providers/factory.py`, `backend/main.py`: Wired optional credential store with `env > store` precedence and disabled-by-default safety.
- Created `tests/test_credentials.py`: Added 4 hermetic tests verifying disabled-by-default behavior, fake keyring CRUD, missing `keyring` handling, secret redaction, and zero SQLite/API leakage.
- Updated `README.md`, `docs/SECURITY_AND_PRIVACY.md`, `docs/DATA_MODEL.md`, `docs/PROVIDER_INTEGRATIONS.md`, `docs/IMPLEMENTATION_PLAN.md`, `docs/FILE_MAP.md`, `docs/PROJECT_STATUS.md`, `docs/INTERVIEW_NOTES.md`, `docs/RESUME_FACTS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Credentials remain environment-only by default; operators who choose to opt into OS `keyring` storage can toggle `FREEFLOW_ENABLE_CREDENTIAL_STORE=true` once `keyring` is installed.

**Technical impact:** Completes Phase 11 (`P11-T0`–`P11-T4`). Paused at Phase 11 exit gate for owner review before Phase 12.

---

## 2026-12-16T18:45:45+05:30 — Phase 11 (`P11-T3`): SSE Streaming & Pre-First-Token Failover

**Summary:** Implemented end-to-end SSE streaming (`stream=True`) for `POST /v1/chat/completions` across adapters, `RoutingEngine`, and OpenAI v1 routes. Added `ChatStreamChunk` and `ProviderAdapter.supports_streaming` capability flags; implemented `stream_chat()` on `OpenAICompatibleAdapter`, `OllamaAdapter`, `GeminiAdapter`, `AnthropicAdapter`, `DeepSeekAdapter`, and `MockProviderAdapter`, while `PerplexityAdapter` sets `supports_streaming=False`. Added `RoutingEngine.stream_chat()` priming the first chunk before returning the stream iterator so retryable failures before the first token fail over cleanly while mid-stream errors after the first token never switch providers and emit a terminal SSE error payload + `[DONE]`. Updated `API_SPECIFICATION.md`, `ROUTING_AND_FAILOVER.md`, `PROVIDER_INTEGRATIONS.md`, `README.md`, `PROJECT_STATUS.md`, `IMPLEMENTATION_PLAN.md`, `CHANGELOG.md`, and `SESSION_LOG.md`. Verified with 398 passing tests.

**Changed areas / files:**
- Modified `backend/providers/base.py`, `backend/providers/__init__.py`: Added `ChatStreamChunk`, `supports_streaming`, and `stream_chat()`.
- Modified `backend/providers/openai_compatible.py`, `ollama.py`, `gemini.py`, `anthropic.py`, `deepseek.py`, `perplexity.py`, `mock.py`: Implemented streaming and capability flags.
- Modified `backend/routing/engine.py`: Extracted `_prepare_execution()` and implemented `stream_chat()` with pre-first-token failover only.
- Modified `backend/api/routes.py`, `backend/api/models.py`: Enabled `stream=True` `text/event-stream` SSE responses on `POST /v1/chat/completions`.
- Modified `tests/test_api_v1.py`, `tests/test_routing.py`, `tests/test_openai_compatible_base.py`, `tests/test_ollama.py`, `tests/test_provider_gemini.py`, `tests/test_provider_anthropic.py`: Added 8 hermetic streaming & failover tests.
- Updated `README.md`, `docs/API_SPECIFICATION.md`, `docs/ROUTING_AND_FAILOVER.md`, `docs/PROVIDER_INTEGRATIONS.md`, `docs/IMPLEMENTATION_PLAN.md`, `docs/PROJECT_STATUS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Clients sending `stream=True` to `POST /v1/chat/completions` now receive OpenAI-compatible SSE `chat.completion.chunk` streams terminating with `data: [DONE]`.

**Technical impact:** Pre-first-token failures return standard HTTP JSON status codes or fail over cleanly; post-first-token failures never duplicate/corrupt output across providers.

---

## 2026-12-16T18:34:58+05:30 — Phase 11 (`P11-T2`): Hosted Free-Tier Docs & Secret-Safe Manual Smoke Script

**Summary:** Verified current official documentation (accessed `2026-12-16`) for **Gemini**, **Groq**, and optional **OpenRouter** in `docs/PROVIDER_INTEGRATIONS.md`, leaving the remaining 7 hosted adapters explicitly marked `mock-tested, not live-verified`. Hardened `GeminiAdapter._build_headers()` against caller-supplied header spoofing. Added an owner-run manual smoke-test script (`scripts/smoke_hosted.py`) that reads `.env` / environment variables locally and outputs strictly `provider: OK` or `provider: failed (<ErrorType>)` without ever printing keys, headers, or payloads. Verified with 4 hermetic tests in `tests/test_smoke_hosted.py` (zero live API calls).

**Changed areas / files:**
- Created `scripts/__init__.py` and `scripts/smoke_hosted.py`: Secret-safe manual smoke script defaulting to `gemini` and `groq`, with `--include-openrouter` and `--chat` flags.
- Modified `backend/providers/gemini.py`: Stripped caller-supplied `authorization` and `x-goog-api-key` in `_build_headers()`.
- Created `tests/test_smoke_hosted.py`: 4 hermetic tests verifying strict output formatting, zero secret/header leakage, `.env` precedence, and `--chat` flow.
- Modified `pyproject.toml`: Added `pythonpath = ["."]` under `[tool.pytest.ini_options]` so `pytest` resolves `scripts/` cleanly.
- Updated `docs/PROVIDER_INTEGRATIONS.md`, `docs/MODEL_CATALOG.md`, `docs/IMPLEMENTATION_PLAN.md`, `docs/FILE_MAP.md`, `docs/PROJECT_STATUS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Owner can run `uv run python -m scripts.smoke_hosted` locally with `.env` keys to verify Gemini, Groq, and optionally OpenRouter (`--include-openrouter`) safely without exposing credentials.

**Technical impact:** Automated suite remains 100% network-free and passes 390 tests.

---

## 2026-12-16T18:33:42+05:30 — Phase 11 (`P11-T1`): Generic OpenAI-Compatible Adapter & Fake-Server Verification

**Summary:** Reused `backend/providers/openai_compatible.py` (`OpenAICompatibleAdapter`) under `ponytail` rather than duplicating an adapter module, adding optional `api_key` / `auth_header` convenience parameters, header-spoofing protection in `_build_headers()`, and opt-in generic `openai_compat` endpoint support in `ProviderFactory` (registered only when `FREEFLOW_OPENAI_COMPAT_BASE_URL` is configured). Added real loopback fake HTTP server tests covering configurable base URL, custom auth headers, model discovery, chat completions, real socket timeouts, and normalized error taxonomy. Quality gate passes with 386 tests.

**Changed areas / files:**
- Modified `backend/providers/openai_compatible.py`: Added `api_key`, `auth_header`, and `_protected_header` spoofing filter in `_build_headers()`.
- Modified `backend/providers/factory.py`: Added opt-in `openai_compat` discovery/instantiation (`FREEFLOW_OPENAI_COMPAT_BASE_URL`, `FREEFLOW_OPENAI_COMPAT_API_KEY`, `FREEFLOW_OPENAI_COMPAT_AUTH_HEADER`, `FREEFLOW_OPENAI_COMPAT_DISPLAY_NAME`, `FREEFLOW_OPENAI_COMPAT_ENABLED`).
- Modified `backend/management/routes.py`: Added `openai_compat` required env var guidance.
- Modified `.env.example`: Documented optional commented `FREEFLOW_OPENAI_COMPAT_*` placeholders.
- Modified `tests/test_openai_compatible_base.py`: Added header-spoofing test and full loopback `ThreadingHTTPServer` fake-server suite.
- Modified `tests/test_provider_factory.py`: Added `openai_compat` factory registration & zero-secret persistence test.
- Updated `docs/PROVIDER_INTEGRATIONS.md`, `docs/MODEL_CATALOG.md`, `docs/IMPLEMENTATION_PLAN.md`, `docs/PROJECT_STATUS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Operators can point FreeFlow AI at any custom OpenAI-compatible local or remote server via `FREEFLOW_OPENAI_COMPAT_BASE_URL` and an optional custom auth header without modifying code.

**Technical impact:** Eliminated adapter duplication, closed header-spoofing gap in `OpenAICompatibleAdapter`, and verified real HTTP transport over loopback.

---

## 2026-12-16T18:31:06+05:30 — Licensing (`OQ-001`) & Hosted Provider Decisions (`OQ-004`)

**Summary:** Added the owner-approved MIT `LICENSE` (`Copyright (c) 2026 Sumed Chalakh`), updated `pyproject.toml`, `README.md`, `docs/FILE_MAP.md`, `docs/PROJECT_STATUS.md`, and `docs/RISKS_AND_OPEN_QUESTIONS.md`, and recorded the owner's `OQ-004` decision selecting **Gemini** and **Groq** as the two primary free-tier hosted providers (with **OpenRouter** as an optional third, ~50 free requests/day).

**Changed areas / files:**
- Created `LICENSE`: MIT License (`Sumed Chalakh`, 2026).
- Modified `pyproject.toml`, `README.md`, `docs/RISKS_AND_OPEN_QUESTIONS.md`, `docs/FILE_MAP.md`, `docs/PROJECT_STATUS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Repository now carries an explicit MIT license; Phase 11 blockers `OQ-001` and `OQ-004` are resolved.

**Technical impact:** Unblocks `P11-T2` official-docs verification and manual smoke-test script for Gemini, Groq, and optional OpenRouter.

---

## 2026-12-16T18:24:01+05:30 — Router Track Initialization & P11-T0 Documentation Reconciliation

**Summary:** Committed the pending Multi-Provider Integration working-tree changes as 5 logical commits (`54f0e7d`..`8025851`, full quality gate passing on each with zero secrets staged), reconciled all stale baseline documentation (`AGENTS.md`, `README.md`, `ARCHITECTURE.md`, `DATA_MODEL.md`, `API_SPECIFICATION.md`, `FRONTEND_SPECIFICATION.md`, `FILE_MAP.md`, `PROVIDER_INTEGRATIONS.md`, `MODEL_CATALOG.md`, `ROUTING_AND_FAILOVER.md`, `SECURITY_AND_PRIVACY.md`, `TESTING_STRATEGY.md`, `DEVELOPMENT_SETUP.md`, `PROJECT_STATUS.md`, `IMPLEMENTATION_PLAN.md`, `RISKS_AND_OPEN_QUESTIONS.md`), drafted `ADR-0002` for future Phase 18 public multi-user deployment, recorded owner decisions on `OQ-005` and `OQ-009`, marked the 9 hosted provider adapters as `mock-tested, not live-verified`, added Router Track Phases 11–18 (`P11-T0`–`P18-T6`), and initialized `docs/INTERVIEW_NOTES.md` and `docs/RESUME_FACTS.md`.

**Changed areas / files:**
- Updated `AGENTS.md`, `README.md`, `docs/ARCHITECTURE.md`, `docs/DATA_MODEL.md`, `docs/API_SPECIFICATION.md`, `docs/FRONTEND_SPECIFICATION.md`, `docs/PROVIDER_INTEGRATIONS.md`, `docs/MODEL_CATALOG.md`, `docs/ROUTING_AND_FAILOVER.md`, `docs/SECURITY_AND_PRIVACY.md`, `docs/TESTING_STRATEGY.md`, `docs/DEVELOPMENT_SETUP.md`, `docs/IMPLEMENTATION_PLAN.md`, `docs/RISKS_AND_OPEN_QUESTIONS.md`, `docs/PROJECT_STATUS.md`, `docs/FILE_MAP.md`, `docs/SESSION_LOG.md`, `docs/CHANGELOG.md`.
- Updated `docs/decisions/ADR-0001-local-first-architecture.md`.
- Created `docs/decisions/ADR-0002-public-multi-user-deployment.md`, `docs/INTERVIEW_NOTES.md`, `docs/RESUME_FACTS.md`.

**User-visible impact:** Documentation now accurately reflects the implemented 383-test gateway and sets clear gating and resume instructions for Phases 11–18.

**Technical impact:** Clean git baseline established, `P11-T0` complete, `OQ-001` and `OQ-004` clearly tracked as open blockers before `P11-T2` and licensing.

---

## 2026-11-08T23:15:00+05:30 — Multi-Provider Integration: Step 5.4: Perplexity Provider Adapter

**Summary:** Implemented the Perplexity provider adapter (`PerplexityAdapter`) extending `OpenAICompatibleAdapter` as the tenth supported inference provider in FreeFlow AI. Configured endpoint behavior targeting `https://api.perplexity.ai` with chat completions path `/chat/completions`. Set `models_path = None` reflecting Perplexity's lack of a public dynamic `/models` endpoint; model discovery uses a curated catalog of official Sonar native models (`sonar` with 128k context, `sonar-pro` with 200k context, `sonar-reasoning-pro` with 128k context), all marked `is_curated=True`. Calling `list_models` executes zero network requests. Authenticates via standard `BearerTokenAuth` resolving `FREEFLOW_PERPLEXITY_API_KEY` (primary) and `PERPLEXITY_API_KEY` (legacy fallback), resolving to `MissingAuth` when unconfigured. Implemented strict header protection ensuring caller-supplied `Authorization` headers cannot override authentic bearer token credentials. Constructed conservative chat payloads forwarding only standard OpenAI sampling parameters (`model`, `messages`, `stream`, `temperature`, `max_tokens`, `top_p`, `stop`) while omitting unsupported fields like `tools`. Handled Perplexity citation responses by preserving generated content and inline citation markers (`[1]`, `[2]`) intact while ignoring root-level `citations` arrays without corrupting content or modifying shared schemas. Normalized errors map upstream 400 context length to `ContextLengthError`, 400 invalid request to `InvalidRequestError`, 401 to `AuthenticationError`, 403 to `PermissionError`, 404 to `ModelNotFoundError`, 429 with `Retry-After` parsing to `RateLimitError`, and 5xx to `ProviderUnavailableError`. Integrated Perplexity into `ProviderFactory` (`SUPPORTED_PROVIDERS`, defaults, env lookup, adapter creation) and Management API (`required_env_vars`). Added 20 hermetic tests in `tests/test_provider_perplexity.py`. Quality gates pass: 356 tests passed, Ruff clean, Ruff format clean, Mypy clean across 70 source files.

**Changed areas / files:**
- Created `backend/providers/perplexity.py`: Implemented `PerplexityAdapter` subclassing `OpenAICompatibleAdapter`.
- Modified `backend/providers/__init__.py`: Exported `PerplexityAdapter`.
- Modified `backend/providers/factory.py`: Added `perplexity` to `SUPPORTED_PROVIDERS` (10 total providers), default base URLs, display names, env resolution, and adapter creation.
- Modified `backend/management/routes.py`: Added required env vars for `perplexity` in `get_provider_required_env_vars()`.
- Created `tests/test_provider_perplexity.py`: 20 comprehensive hermetic unit/wire tests covering all Perplexity contracts.
- Modified `tests/test_provider_factory.py`: Updated supported provider count assertions from 9 to 10.
- Modified `tests/test_management_api.py`: Updated provider count assertions from 9 to 10.
- Updated `docs/FILE_MAP.md`, `docs/PROJECT_STATUS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Operators can configure Perplexity inference via `FREEFLOW_PERPLEXITY_API_KEY` or `PERPLEXITY_API_KEY`, access Sonar search-augmented models (`sonar`, `sonar-pro`, `sonar-reasoning-pro`) in the catalog, execute completions, and monitor Perplexity operational status in the dashboard and management API.

**Technical impact:** Established curated-only discovery pattern for providers without dynamic `/models` endpoints, conservative payload filtering against unsupported parameters, and safe handling of citation arrays without shared schema mutations or secret leakage.

---

## 2026-11-08T22:58:00+05:30 — Multi-Provider Integration: Step 5.3: Together AI Provider Adapter

**Summary:** Implemented the Together AI provider adapter (`TogetherAdapter`) extending `OpenAICompatibleAdapter` as the ninth supported inference provider in FreeFlow AI. Configured endpoint behavior targeting `https://api.together.ai/v1` with chat completion path `/chat/completions` and live model discovery path `/models`. URL composition cleanly normalizes base URLs to prevent duplicated `/v1` segments. Authenticates via standard `BearerTokenAuth` resolving `FREEFLOW_TOGETHER_API_KEY` (primary) and `TOGETHER_API_KEY` (legacy fallback), resolving to `MissingAuth` when unconfigured. Implemented strict header protection ensuring caller-supplied `Authorization` headers cannot override genuine credentials. Enforced Together's `type == "chat"` primary model filter for `/chat/completions`, strictly excluding `language` base models, embedding, image, code, and moderation types. Derives model capabilities from evidence-based upstream metadata without name-based heuristics: context length from `context_length`, vision from `architecture.input_modalities`, `capabilities.vision`, or `multimodal` flags, tools from `capabilities.tools` or `supported_parameters`, and streaming (`supports_streaming=True`). Unknown/missing metadata defaults to `None`/`False`. Curated fallback provides minimal `meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo` tagged `is_curated=True`. Discovery failure raises normalized provider errors without silent curated fallback; existing catalog models are preserved and marked stale. Error normalization maps upstream 400 context length to `ContextLengthError`, 400 invalid request to `InvalidRequestError`, 401 to `AuthenticationError`, 403 to `PermissionError`, 404 to `ModelNotFoundError`, 429 with `Retry-After` parsing to `RateLimitError`, and 5xx to `ProviderUnavailableError`. Integrated Together AI into `ProviderFactory` (`SUPPORTED_PROVIDERS`, defaults, env lookup, adapter creation) and Management API (`required_env_vars`). Added 21 hermetic tests in `tests/test_provider_together.py`. Quality gates pass: 336 tests passed, Ruff clean, Ruff format clean, Mypy clean across 68 source files.

**Changed areas / files:**
- Created `backend/providers/together.py`: Implemented `TogetherAdapter` subclassing `OpenAICompatibleAdapter`.
- Modified `backend/providers/__init__.py`: Exported `TogetherAdapter`.
- Modified `backend/providers/factory.py`: Added `together` to `SUPPORTED_PROVIDERS` (9 total providers), default base URLs, display names, env resolution, and adapter creation.
- Modified `backend/management/routes.py`: Added required env vars for `together` in `get_provider_required_env_vars()`.
- Created `tests/test_provider_together.py`: 21 comprehensive hermetic unit/wire tests covering all Together AI contracts.
- Modified `tests/test_provider_factory.py`: Updated supported provider count assertions from 8 to 9.
- Modified `tests/test_management_api.py`: Updated provider count assertions from 8 to 9.
- Updated `docs/FILE_MAP.md`, `docs/PROJECT_STATUS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Operators can configure Together AI inference via `FREEFLOW_TOGETHER_API_KEY` or `TOGETHER_API_KEY`, discover chat models dynamically with accurate capability flags, execute chat completions, and monitor Together AI operational status in the dashboard and management API.

**Technical impact:** Established robust type-based chat filtering pattern, evidence-based multimodal and tool capability derivation, and full integration into the provider factory and management API with zero credential persistence or startup network calls.

---

## 2026-11-08T12:15:00+05:30 — Multi-Provider Integration: Step 5.2: OpenRouter Provider Adapter

**Summary:** Implemented the OpenRouter provider adapter (`OpenRouterAdapter`) extending `OpenAICompatibleAdapter` as the eighth supported provider in FreeFlow AI. Base URL configured as `https://openrouter.ai/api/v1` with clean URL resolution preventing path duplication. Authenticates via standard `BearerTokenAuth` resolving `FREEFLOW_OPENROUTER_API_KEY` (primary) and `OPENROUTER_API_KEY` (fallback). Protected header composition enables optional `HTTP-Referer` and `X-Title` attribution headers passed via `ProviderContext.extra_headers` while strictly stripping caller-supplied `Authorization` to prevent credential spoofing. Dynamic model discovery parses upstream `/models` payload using evidence-based capability extraction without model-name heuristics: context length from `context_length`, vision from `"image" in architecture.input_modalities`, tools from `"tools" in supported_parameters`. Chat model filtering excludes embeddings and image-only output models while preserving valid chat models that lack optional metadata fields. Curated fallback provides minimal `openrouter/auto` explicitly tagged `is_curated=True`. Error normalization maps upstream 400 context length to `ContextLengthError`, 400 invalid request to `InvalidRequestError`, 401 to `AuthenticationError`, 403 to `PermissionError`, 404 to `ModelNotFoundError`, 429 with `Retry-After` parsing to `RateLimitError`, and 5xx to `ProviderUnavailableError`. Integrated OpenRouter into `ProviderFactory` (`SUPPORTED_PROVIDERS`, defaults, env lookup, adapter creation) and Management API (`required_env_vars`). Added 18 new hermetic tests in `tests/test_provider_openrouter.py`. All 315 tests pass; Ruff linting, formatting, and Mypy are clean across 66 source files.

**Changed areas / files:**
- Created `backend/providers/openrouter.py`: Implemented `OpenRouterAdapter` subclassing `OpenAICompatibleAdapter`.
- Modified `backend/providers/__init__.py`: Exported `OpenRouterAdapter`.
- Modified `backend/providers/factory.py`: Added `openrouter` to `SUPPORTED_PROVIDERS` (8 total providers), default base URLs, display names, env resolution, and adapter creation.
- Modified `backend/management/routes.py`: Added required env vars for `openrouter` in `get_provider_required_env_vars()`.
- Created `tests/test_provider_openrouter.py`: 18 comprehensive hermetic unit/wire tests covering all OpenRouter contracts.
- Modified `tests/test_provider_factory.py`: Updated supported provider count assertions from 7 to 8.
- Modified `tests/test_management_api.py`: Updated provider count assertions from 7 to 8.
- Updated `docs/FILE_MAP.md`, `docs/PROJECT_STATUS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Operators can configure OpenRouter via `FREEFLOW_OPENROUTER_API_KEY` or `OPENROUTER_API_KEY`, discover available models dynamically with accurate capability flags, query chat completions, and inspect OpenRouter operational status in the dashboard and management API.

**Technical impact:** Established reusable multi-model router adapter pattern with evidence-based metadata extraction, header security hardening against credential spoofing, and zero startup network calls or credential persistence.

---

## 2026-11-07T16:45:00+05:30 — Multi-Provider Integration: Step 5.1.2: DeepSeek Curated Catalog Metadata Correction

**Summary:** Corrected DeepSeek curated model metadata and fallback offerings to match current official documentation (1M token context window) and retired legacy aliases. Updated `deepseek-flash` and `deepseek-v4-pro` curated context windows from 128,000 to `1,048,576` tokens. Removed retired legacy aliases (`deepseek-chat` and `deepseek-reasoner`) from `_get_curated_models()` so they are not presented as current curated offerings, while retaining internal recognition for capability mapping. Updated dynamic model capability detection so that upstream context window metadata is preserved when present, and missing dynamic metadata remains `None` rather than falling back to curated numbers. Added regression tests verifying 1M context windows, curated fallback model list contents, and missing dynamic metadata behavior. All 297 tests pass; Ruff linting, formatting, and Mypy are clean across 64 source files.

**Changed areas / files:**
- Modified `backend/providers/deepseek.py`: Added `_CURATED_DEEPSEEK_MODELS` with `1,048,576` context window for `deepseek-flash` and `deepseek-v4-pro`; updated `_get_curated_models()` to iterate over `_CURATED_DEEPSEEK_MODELS` omitting legacy aliases; updated `_detect_model_capabilities()` to preserve `context_window` from `raw_item` without overwriting with curated values or defaulting missing values.
- Modified `tests/test_provider_deepseek.py`: Updated `test_deepseek_curated_fallback_provenance` to verify 1M context window and absence of `deepseek-chat` and `deepseek-reasoner`; added `test_deepseek_dynamic_discovery_context_window_handling` verifying upstream context window preservation and missing upstream value remaining `None`.
- Updated `docs/PROJECT_STATUS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`, `docs/FILE_MAP.md`.

**User-visible impact:** Operators querying curated fallback models for DeepSeek see accurate 1,048,576 token context windows for current models (`deepseek-flash` and `deepseek-v4-pro`) without retired aliases cluttering the curated catalog.

**Technical impact:** Strict boundary separation between curated fallback offerings and internal recognition dictionaries, ensuring honest metadata reporting and zero synthetic default context values for dynamically discovered models.

---

## 2026-11-07T16:30:00+05:30 — Multi-Provider Integration: Step 5.1: DeepSeek Provider Adapter

**Summary:** Implemented the DeepSeek provider adapter (`DeepSeekAdapter`) by subclassing `OpenAICompatibleAdapter`. Configured endpoint behavior targeting `https://api.deepseek.com` with chat completion path `/chat/completions` and live model discovery path `/models`. Utilizes existing `BearerTokenAuth` resolving `FREEFLOW_DEEPSEEK_API_KEY` (primary) and `DEEPSEEK_API_KEY` (legacy fallback). Implemented capability detection supporting official model IDs (`deepseek-flash`, `deepseek-v4-pro`) and compatibility aliases (`deepseek-chat`, `deepseek-reasoner`), assigning `supports_vision=True` on `deepseek-flash` (image inputs) and `supports_vision=False` on `deepseek-v4-pro`. Enforced strict thinking-mode reasoning boundaries: reasoning content is never exposed on public `ChatMessage` or `ChatCompletionResponse` models, and never merged into normal assistant content. Requests attempting thinking mode with tools are explicitly rejected with `InvalidRequestError` because FreeFlow AI does not preserve `reasoning_content` across multi-turn tool turns. Integrated DeepSeek into `ProviderFactory` (`SUPPORTED_PROVIDERS`, defaults, env lookup, adapter creation) and Management API (`required_env_vars`). Added 16 new test functions in `tests/test_provider_deepseek.py` covering auth, discovery, metadata extraction, capabilities, thinking mode guards, tool calling, error taxonomy mapping, and secret redaction. Quality gates passing: 296 tests passed (`uv run pytest`), Ruff clean, Ruff format clean, Mypy clean across 64 source files.

**Changed areas / files:**
- Created `backend/providers/deepseek.py`: Implemented `DeepSeekAdapter` subclassing `OpenAICompatibleAdapter`.
- Modified `backend/providers/__init__.py`: Exported `DeepSeekAdapter`.
- Modified `backend/providers/base.py`: Enabled `extra="allow"` on `ChatCompletionRequest` via `ConfigDict(extra="allow")` for tool and auxiliary request attributes.
- Modified `backend/providers/factory.py`: Added `deepseek` to `SUPPORTED_PROVIDERS`, default base URLs, display names, env resolution, and adapter creation.
- Modified `backend/management/routes.py`: Added required env vars for `deepseek` in `get_provider_required_env_vars()`.
- Created `tests/test_provider_deepseek.py`: 16 comprehensive unit and wire tests (32 executions across asyncio/trio) testing all DeepSeek adapter contracts.
- Modified `tests/test_provider_factory.py`: Updated provider count and list assertions from 6 to 7 supported providers.
- Modified `tests/test_management_api.py`: Updated provider count and list assertions in `test_all_six_providers_operational_metadata_with_factory` from 6 to 7 providers.
- Updated `docs/FILE_MAP.md`, `docs/PROJECT_STATUS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Operators can configure DeepSeek inference via `FREEFLOW_DEEPSEEK_API_KEY` or `DEEPSEEK_API_KEY`, discover models, query completions using `deepseek-flash` or `deepseek-v4-pro`, and view DeepSeek in the dashboard and management API.

**Technical impact:** Established reusable foundation for extended provider adapters with explicit reasoning mode guardrails, zero credential persistence, and zero startup network calls.

---

## 2026-11-07T15:41:00+05:30 — Multi-Provider Integration: Step 4.1: Operational State Correctness & Lifecycle Audit

**Summary:** Completed correctness audit and lifecycle hardening of provider operational states across backend and frontend. Corrected disabled provider connection testing: testing disabled providers now returns `status="disabled"` with `latency_ms=None` and skips network probes without updating `last_tested_at` or fabricating an `unhealthy` state; preserves `connection_health="not_tested"` if no prior test occurred, and strictly preserves prior genuine test results if tested previously. Eliminated process-global `_provider_test_results` dictionary in favor of application-scoped state (`request.app.state.provider_test_results`) initialized on startup and cleared on shutdown, preventing cross-application state leakage. Hardened configuration-state determination so cloud providers requiring credentials are classified as `unconfigured` under `MissingAuth` or explicit `NoAuth()`, while local runtimes (Ollama) with intentional `NoAuth()` remain `configured`. Verified catalog and discovery integrity under failure conditions, ensuring stored models are preserved and marked stale without silently falling back to curated catalogs. Extended dashboard JS to render `Disabled` status badges. Added 5 new tests across `tests/test_management_api.py` and `tests/test_dashboard.py`; test baseline expanded from 275 to 280 passing tests; Ruff linting, Ruff formatting, and Mypy are 100% clean across 62 source files.

**Changed areas / files:**
- Modified `backend/management/models.py`: Updated `ProviderTestResponse.status` description to explicitly include `"disabled"`.
- Modified `backend/management/routes.py`: Replaced process-global `_provider_test_results` with application-scoped `get_provider_test_store(request.app)` and `clear_provider_test_results(app)`; updated `test_provider_connection()` to return `status="disabled"`, `latency_ms=None`, without recording to store; updated `list_providers()` to evaluate credential requirements per provider type (cloud requires credentials, local does not) and preserve historical test results and catalog entry counts on discovery failures.
- Modified `backend/main.py`: Attached `app.state.provider_test_results = {}` in lifespan startup and cleared on shutdown.
- Modified `backend/dashboard/static/dashboard.js`: Handled `probeRes.status === 'disabled'` in `renderProvidersTable` and `renderProvidersCards` with `Disabled` neutral badge and skipped timestamp.
- Modified `tests/test_management_api.py`: Added tests for disabled provider connection skipping and historical preservation, cloud `MissingAuth`/`NoAuth` configuration state, and discovery failure stale preservation and non-double-counting.
- Modified `tests/test_dashboard.py`: Added contract tests for disabled provider connection testing and JS loading/disabled state guards.
- Updated `docs/FILE_MAP.md`, `docs/PROJECT_STATUS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Operators testing disabled providers receive a clear `Disabled` status without latency or false `Unhealthy` indicators, and historical test records are no longer overwritten when a provider is disabled.

**Technical impact:** Fully decoupled connection test state from process-level memory into application-scoped lifecycle, eliminating cross-app state leakage while maintaining zero database schema changes and zero credential persistence.

---

## 2026-11-07T15:26:00+05:30 — Multi-Provider Integration: Step 4: Provider Management & Operational Integration

**Summary:** Implemented comprehensive operational management and monitoring for all six inference providers (OpenAI, Groq, Mistral, Anthropic, Google Gemini, and Ollama) across the Management API and Web Dashboard. Introduced an orthogonal operational state model separating **Configuration state** (`configured` vs `unconfigured`), **Enablement state** (`enabled` vs `disabled`), **Connection health** (`healthy`, `unhealthy`, `not_tested`, `unknown` - connection probes remain independent from credentials, defaulting to `not_tested` prior to active checks; disabled adapters return unhealthy without probing network), and **Discovery state** (`success`, `empty_success`, `failed`, `unsupported`, `not_attempted` - tracked per provider in `ModelCatalog`). Exposed static curated models vs. live-discovered endpoints (`is_curated: bool`) across `CatalogEntry`, `/api/catalog`, and the Dashboard with distinct UI badges (`badge-curated` / `badge-discovered`). Implemented clear, actionable environment variable setup guidance (`FREEFLOW_<PROVIDER>_API_KEY`) for unconfigured cloud providers in `/api/providers` and rendered as guidance callout boxes in the Dashboard UI. Preserved the 266-test baseline, added 9 new tests (6 management API operational tests, 3 dashboard tests); all 275 tests pass; Ruff linting, Ruff formatting, and Mypy are 100% clean across 62 source files.

**Changed areas / files:**
- Modified `backend/catalog/models.py`: Added `is_curated: bool = False` to `CatalogEntry`, copied in `CatalogEntry.from_provider_model()`; added `discovery_state`, `discovered_count`, `curated_count` to `CatalogRefreshResult`.
- Modified `backend/catalog/service.py`: Added `_discovery_results` tracking and `get_provider_discovery_result()` to `ModelCatalog`; updated `refresh_provider()` to record discovery state (`success`, `empty_success`, `unsupported`, `failed`), discovered vs. curated counts, and preserve `entry.is_curated`.
- Modified `backend/management/models.py`: Extended `ProviderItem` with `configuration_state`, `connection_health`, `last_tested_at`, `last_test_result`, `last_test_error`, `last_test_latency_ms`, `discovery_state`, `discovered_models_count`, `curated_models_count`, and `required_env_vars`; extended `CatalogModelItem` with `is_curated: bool = False`; extended `ProviderRefreshSummary` with `discovery_state`, `discovered_count`, `curated_count`.
- Modified `backend/management/routes.py`: Added `_provider_test_results`, `clear_provider_test_results()`, and `get_provider_required_env_vars()`; updated `list_providers()` to synthesize operational states; updated `test_provider_connection()` to reject disabled providers without probing and store test results; updated `get_catalog_models()` and `refresh_catalog()` to expose `is_curated` and discovery state summaries.
- Modified `backend/dashboard/static/dashboard.js`: Updated provider cards and table to render configuration badges, connection states, models count breakdown (`discovered • curated`), discovery state, unconfigured guidance cards listing required env vars, and origin badges on catalog cards.
- Modified `backend/dashboard/static/dashboard.css`: Added styles for `.badge-curated`, `.badge-discovered`, `.unconfigured-guidance`, `.guidance-title`, and `.guidance-desc`.
- Modified `tests/test_management_api.py`: Added 6 unit/integration tests for operational states, disabled provider testing, test result caching, discovery states, curated flag exposure, and all 6 providers with factory initialization.
- Modified `tests/test_dashboard.py`: Added 3 tests verifying unconfigured guidance, origin badges, and operational state indicator rendering in static JS/CSS.
- Updated `docs/FILE_MAP.md`, `docs/PROJECT_STATUS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Operators can now inspect provider configuration status, connection health, discovery state, live vs. curated model breakdowns, and required environment variable setup instructions directly from the Web Dashboard and `/api/providers`.

**Technical impact:** Fully integrated multi-provider operational monitoring into the existing management API and frontend dashboard while preserving zero-secret leakage, zero-network startup, and complete backward compatibility.

---

## 2026-11-07T14:11:00+05:30 — Multi-Provider Integration: Step 3: Provider Factory & Dynamic Startup Registration

**Summary:** Implemented centralized `ProviderFactory` and dynamic startup registration for FreeFlow AI, supporting all six core inference providers (OpenAI, Groq, Mistral, Anthropic, Google Gemini, and Ollama). Providers are automatically discovered and registered into `ProviderRegistry` during FastAPI application lifespan without performing external network calls. Implemented deterministic configuration resolution precedence (`FREEFLOW_` prefix over canonical variables, Gemini credential fallback chain `FREEFLOW_GEMINI` > `FREEFLOW_GOOGLE` > `GEMINI` > `GOOGLE`, and environment overrides beating persisted SQLite custom base URLs and enabled flags). Integrated unconfigured state via `MissingAuth`, ensuring unconfigured cloud providers are strictly excluded from routing candidate selection while remaining visible in the Management API (`has_credentials=False`) without leaking secrets. Added 17 new tests in `tests/test_provider_factory.py`; baseline expanded from 249 to 266 passing tests; Ruff linting, Ruff formatting, and Mypy are 100% clean across 62 source files.

**Changed areas / files:**
- Created `backend/providers/factory.py`: Implemented `ProviderConfig`, `ProviderFactory`, `SUPPORTED_PROVIDERS`, `parse_bool_env`, `resolve_env_var`, and `initialize_providers` helper.
- Modified `backend/providers/__init__.py`: Exported `ProviderConfig`, `ProviderFactory`, `default_factory`, `initialize_providers`, and `SUPPORTED_PROVIDERS`.
- Modified `backend/providers/base.py`: Added `enabled: bool = True` and `is_local: bool = False` to `ProviderAdapter`.
- Modified `backend/providers/ollama.py`: Configured `is_local = True`, default `NoAuth()`, and exported `@property default_auth`.
- Modified `backend/main.py`: Replaced manual Ollama-only startup with `initialize_providers(default_registry, default_catalog, catalog_repo)` during lifespan startup.
- Modified `backend/management/routes.py`: Updated `GET /api/providers` to accurately reflect `adapter.enabled`, `is_local`, and `has_credentials` without exposing secrets.
- Modified `backend/routing/resolver.py`: Added `is_provider_routable(provider_id)` to filter out disabled or unconfigured providers (`MissingAuth`).
- Modified `backend/routing/engine.py`: Filtered candidate models in `_select_profile_candidates()` with `resolver.is_provider_routable()`.
- Created `tests/test_provider_factory.py`: 17 comprehensive unit, wire, and contract tests covering all precedence rules, unconfigured auth, custom endpoints, disabled states, network-free startup, idempotency, clean shutdown, zero secrets in SQLite, and Management API reporting.
- Updated `docs/FILE_MAP.md`, `docs/PROJECT_STATUS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** All six core inference providers can now be configured via standard environment variables and appear in the management API and provider catalog automatically at startup. Unconfigured providers are cleanly displayed as unauthenticated and skipped during routing.

**Technical impact:** Replaced hardcoded single-provider startup with an extensible, configuration-driven factory architecture that strictly adheres to zero-network startup and secret-safe storage constraints.

---

## 2026-11-07T11:55:00+05:30 — Multi-Provider Integration: Step 2.1: Core Provider Correctness Audit

**Summary:** Completed systematic correctness audit and hardening across the five core inference provider adapters: Anthropic, Gemini, OpenAI, Groq, and Mistral. Resolved dynamic discovery fallback defects, strictly distinguishing statically curated metadata (`is_curated=True`) from dynamically verified endpoints (`is_curated=False`) across all adapters; guaranteed unconfigured credentials raise `AuthenticationError` without network activity and failed discoveries raise normalized `ProviderError` without silently falling back to curated catalogs. Implemented pagination loops for Anthropic (`has_more`, `after_id`) and Gemini (`nextPageToken`). Hardened Anthropic and Gemini conversation translation by explicitly rejecting unsupported message roles (`tool`, `function`, etc.) via `InvalidRequestError`, merging consecutive same-role turns to satisfy upstream alternation constraints, and normalizing empty/whitespace content. Implemented non-chat / embedding model filtering across OpenAI (`text-embedding-`, `whisper-`, `tts-`, `dall-e-`, etc.), Groq (`whisper-`), Mistral (`mistral-embed`, `completion_chat: false`), and Gemini (strictly requiring `generateContent`). Preserved user `max_tokens` while omitting `maxOutputTokens` when unspecified on Gemini and supporting configurable `default_max_tokens` (default 4096) on Anthropic. Added 25 new tests across 5 provider test suites; all 249 tests pass cleanly; Ruff check, Ruff format, and Mypy are 100% clean across 60 source files.

**Changed areas / files:**
- Modified `backend/providers/base.py`: Added `is_curated: bool = False` to `ProviderModel` metadata.
- Modified `backend/providers/openai_compatible.py`: Added extensible `_is_chat_model()` filtering hook to `_parse_models_response()`.
- Modified `backend/providers/openai.py`: Overrode `_is_chat_model()` to filter out embeddings, audio, moderation, and image models; set `is_curated=True` on curated list.
- Modified `backend/providers/groq.py`: Overrode `_is_chat_model()` to filter out `whisper` models; set `is_curated=True` on curated list.
- Modified `backend/providers/mistral.py`: Overrode `_is_chat_model()` to filter out embedding and non-chat models; set `is_curated=True` on curated list.
- Modified `backend/providers/anthropic.py`: Implemented cursor pagination loop (`has_more`, `after_id`); eliminated silent curated fallback; raised `AuthenticationError` on unconfigured auth; added `default_max_tokens`; merged consecutive same-role messages; rejected unsupported roles (`tool`, `function`) with `InvalidRequestError`; normalized empty content.
- Modified `backend/providers/gemini.py`: Implemented `nextPageToken` pagination loop; eliminated silent curated fallback; strictly required `generateContent` in `supportedGenerationMethods`; merged consecutive turns into multi-part content; rejected unsupported roles with `InvalidRequestError`; normalized empty content; omitted `maxOutputTokens` when `request.max_tokens` is None.
- Updated `tests/test_provider_anthropic.py`: Added 9 new tests covering role rejection, consecutive turn merging, empty content safety, pagination, error raising, unconfigured auth, empty discovery, and curated flags.
- Updated `tests/test_provider_gemini.py`: Added 10 new tests covering role rejection, multi-part merging, empty content safety, pagination, embedding filtering, error raising, unconfigured auth, empty discovery, and token configuration.
- Updated `tests/test_provider_openai.py`: Added tests for non-chat model filtering, curated flag verification, and empty discovery.
- Updated `tests/test_provider_groq.py`: Added tests for whisper filtering, curated flag verification, and empty discovery.
- Updated `tests/test_provider_mistral.py`: Added tests for embedding/non-chat filtering, curated flag verification, and empty discovery.
- Updated `docs/FILE_MAP.md`, `docs/PROJECT_STATUS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** None at this step; internal provider adapters hardened for reliability and correct contract behavior.

**Technical impact:** Robust, compliant provider adapters eliminating alternation failures, role leakage, silent fallbacks, and unconfirmed model claims.

---

## 2026-11-06T22:56:00+05:30 — Multi-Provider Integration: Step 2: Core Provider Adapter Implementations

**Summary:** Implemented the five core inference provider adapters: OpenAI, Groq, Mistral, Anthropic, and Google Gemini. OpenAI, Groq, and Mistral inherit from `OpenAICompatibleAdapter` with provider-specific endpoints, model capability detections, error normalizations, and curated fallbacks. Anthropic and Google Gemini are built as native `ProviderAdapter` implementations, accurately handling proprietary wire formats: Anthropic Messages API (`/messages`, `x-api-key`, `anthropic-version`, top-level `system` extraction, required `max_tokens`, `input_tokens`/`output_tokens`, `stop_reason` mapping, 529 `overloaded_error`) and Google Gemini (`/models/{model}:generateContent`, `x-goog-api-key`, `systemInstruction`, `user`/`model` roles, `finishReason` mapping, `usageMetadata` normalization, and safety `blockReason` exception handling). Added 35 new unit and wire-format tests across 5 dedicated test modules (`test_provider_openai.py`, `test_provider_groq.py`, `test_provider_mistral.py`, `test_provider_anthropic.py`, `test_provider_gemini.py`). All 224 automated tests pass deterministically; Ruff check, Ruff format, and Mypy are completely clean across 60 source files. Zero external provider calls made; zero SQLite migrations introduced.

**Changed areas / files:**
- Created `backend/providers/openai.py`: `OpenAIAdapter` with Bearer auth, org/project headers, capability detection, and curated models.
- Created `backend/providers/groq.py`: `GroqAdapter` with dynamic `context_window` parsing and `x-ratelimit-reset-requests` rate limit header parsing.
- Created `backend/providers/mistral.py`: `MistralAdapter` with dynamic `max_context_length` parsing and `capabilities` dict parsing.
- Created `backend/providers/anthropic.py`: Native `AnthropicAdapter` targeting Messages API with system extraction, usage normalization, and error classification.
- Created `backend/providers/gemini.py`: Native `GeminiAdapter` targeting generateContent API with systemInstruction, role translation, usageMetadata normalization, and safety policy error handling.
- Modified `backend/providers/__init__.py`: Exported all five new adapters.
- Created `tests/test_provider_openai.py`: 7 tests covering auth, project/org headers, discovery, chat, errors, and client lifecycle.
- Created `tests/test_provider_groq.py`: 7 tests covering auth, discovery, context_window, rate limits, errors, and client lifecycle.
- Created `tests/test_provider_mistral.py`: 6 tests covering auth, discovery, capabilities, chat, errors, and client lifecycle.
- Created `tests/test_provider_anthropic.py`: 7 tests covering x-api-key, system extraction, Messages wire format, usage, 529 overload, and client lifecycle.
- Created `tests/test_provider_gemini.py`: 8 tests covering x-goog-api-key, model normalization, systemInstruction, role mapping, usageMetadata, safety blocks, errors, and client lifecycle.
- Updated `docs/FILE_MAP.md`, `docs/PROJECT_STATUS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** None at this step; internal adapter contracts ready for provider factory and dynamic registration in subsequent steps.

**Technical impact:** Fully verified core adapters for the 5 major commercial AI providers, supporting both OpenAI-compatible and native proprietary wire protocols.

---

## 2026-11-06T22:25:00+05:30 — Multi-Provider Integration: Step 1: Authentication Architecture & OpenAI-Compatible Base

**Summary:** Implemented Step 1 of the Universal Multi-Provider architecture expansion. Built extensible, secret-safe provider authentication strategies (`NoAuth`, `MissingAuth`, `BearerTokenAuth`, `HeaderApiKeyAuth`) with an asynchronous request-oriented interface (`apply(request)`). Integrated backward-compatible credential handling in `ProviderContext` preserving legacy `api_key` constructor argument and accessor properties while distinguishing unspecified context authentication (`None`) from explicit unauthenticated requests (`NoAuth`). Built reusable template-method `OpenAICompatibleAdapter` with configurable paths, default headers, honest token usage handling, structured error mapping, transport exception normalization, subclass hook extension points, and explicit HTTP client lifecycle ownership. Added 22 new unit and contract tests across `tests/test_provider_auth.py` and `tests/test_openai_compatible_base.py`. Zero external provider network calls were made; zero SQLite migrations were introduced. All 189 tests pass deterministically; Ruff check, Ruff format, and Mypy are completely clean across 50 source files.

**Changed areas / files:**
- Created `backend/providers/auth.py`: `ProviderAuth` base class, `NoAuth`, `MissingAuth`, `BearerTokenAuth`, and `HeaderApiKeyAuth` utilizing Pydantic `SecretStr`.
- Modified `backend/providers/base.py`: Integrated `auth: ProviderAuth | None` field with secret masking, `@model_validator(mode="before")` legacy parameter translation, `api_key` backward-compatible accessor property, and `has_credentials` status property.
- Modified `backend/providers/errors.py`: Added optional `retry_after: float | None = None` support to `ProviderUnavailableError`.
- Created `backend/providers/openai_compatible.py`: Reusable `OpenAICompatibleAdapter` with model discovery parsing, non-streaming chat completions, honest token usage handling, robust error normalization, and client ownership lifecycle.
- Modified `backend/providers/__init__.py`: Exported new auth strategies and `OpenAICompatibleAdapter`.
- Created `tests/test_provider_auth.py`: 11 unit tests covering auth headers, secret redaction, missing auth detection, legacy compatibility, and Pydantic serialization masking.
- Created `tests/test_openai_compatible_base.py`: 11 unit and contract tests covering model discovery, payload construction, honest usage normalization, context overrides, explicit NoAuth suppression, error mapping, subclass hooks, and client lifecycle ownership.
- Updated `docs/FILE_MAP.md`, `docs/PROJECT_STATUS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** None at this step; internal provider infrastructure and adapter contracts ready for individual provider implementations.

**Technical impact:** Established reusable, secure foundation for all OpenAI-compatible providers (OpenAI, Groq, Mistral, OpenRouter, Together, DeepSeek, vLLM, etc.) with verified backward compatibility for all existing Ollama and Mock adapter contracts.

---

## 2026-11-05T20:25:00+05:30 — Phase 9: Verified GitHub Actions CI Workflow Execution

**Summary:** Executed remote GitHub Actions CI verification on branch `main` at commit `4bb9446175374b1f6fe408717da97a8dbeb67120`. Both matrix jobs succeeded without error:
- Windows job: `Test & Lint (windows-latest - Py3.12)` (Job ID: `127319117423`) → **SUCCESS** (Ruff check, Ruff format, Mypy, 167 Pytest tests passed).
- Ubuntu job: `Test & Lint (ubuntu-latest - Py3.12)` (Job ID: `127319117573`) → **SUCCESS** (Ruff check, Ruff format, Mypy, 167 Pytest tests passed).
Workflow run URL: `https://github.com/sumedChalakh/FreeFlow-AI/actions/runs/42048841829` (Run ID: `42048841829`).

---

## 2026-11-05T20:15:00+05:30 — Phase 9: Verification Audit & Docker Runtime Hardening

**Summary:** Completed systematic Phase 9 verification audit. Detected that Docker Desktop daemon is active on the host (`Docker version 29.6.2`). Executed real runtime container build and lifecycle verification: resolved a build permissions issue where `uv sync` executed during image build as root created `freeflow_ai.egg-info` with root ownership, preventing the non-root `freeflow` user from updating timestamps at startup; switched build stage to `USER freeflow` with `ENV PATH="/app/.venv/bin:$PATH"` and invoked `/app/.venv/bin/uvicorn` directly in `ENTRYPOINT`. Successfully built `freeflow-ai:test`, started container with persistent volume, verified non-root execution (`uid=1000(freeflow)`), verified health check (`/health` returned 200 with WAL database status), verified `/data` volume write permissions, created test SQLite data and marker file, stopped and removed container, recreated with identical volume, and verified 100% data preservation across recreation. Clarified Docker Compose documentation in `README.md` and `docs/DEPLOYMENT.md` noting that Compose is a reference template (no standalone `docker-compose.yml` pre-checked into repo root). All 167 automated unit/integration tests pass, Ruff check clean, Ruff format clean, Mypy clean.

**Changed areas / files:**
- Modified `Dockerfile`: Switched to `USER freeflow` before virtual environment sync so package metadata and virtual environment files are strictly owned by UID 1000; configured `ENV PATH="/app/.venv/bin:$PATH"`; updated `ENTRYPOINT` to execute `uvicorn` directly.
- Modified `tests/test_packaging_and_config.py`: Added assertions verifying `ENV PATH="/app/.venv/bin:$PATH"` in Dockerfile.
- Modified `README.md`: Clarified that Docker Compose is a reference template in `docs/DEPLOYMENT.md`.
- Modified `docs/DEPLOYMENT.md`: Clarified that `docker-compose.yml` is not checked into the repository root by default and provided the reference configuration.
- Updated `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`, `docs/PROJECT_STATUS.md`.

**User-visible impact:** Operators can build and run the Docker image seamlessly as non-root UID 1000 without permission errors; SQLite data in `/data` volume reliably survives container recreation.

**Technical impact:** Real runtime container verification executed and confirmed; all 167 automated tests passing; static analysis clean.

---

## 2026-11-05T19:55:00+05:30 — Phase 9: Packaging, Distribution, CI/CD & Portfolio Release

**Summary:** Completed packaging, reproducibility, CI/CD automation, and portfolio release preparation for FreeFlow AI. Added production-conscious multi-stage `Dockerfile` with non-root user execution (`freeflow:freeflow`, UID 1000), volume persistence (`/data`), healthcheck instruction using standard library `urllib.request` against `/health`, and deterministic `uv` dependency installation; added `.dockerignore` excluding ephemeral caches, virtualenvs, credentials, and databases; added multi-OS GitHub Actions workflow ([`.github/workflows/ci.yml`](../.github/workflows/ci.yml)) testing across `ubuntu-latest` and `windows-latest` on Python 3.12 with dependency caching and least-privilege permissions; updated `pyproject.toml` declaring `httpx>=0.27.0` directly in runtime dependencies; added `ollama_base_url` configuration setting in `backend/config.py` enabling containerized instances to reach host Ollama daemons via `FREEFLOW_OLLAMA_BASE_URL`; created comprehensive operational and deployment guide in `docs/DEPLOYMENT.md`; significantly enriched `README.md` with full architecture diagrams, request lifecycle explanations, cURL examples, Docker Compose instructions, and honest limitation disclosures; conducted dependency licensing audit verifying all direct and indirect dependencies as permissive (MIT, BSD-3, Apache-2.0); verified with 6 new automated tests in `tests/test_packaging_and_config.py` (167 tests total across 13 test files).

**Changed areas / files:**

- Created `Dockerfile`: Multi-stage Python 3.12-slim-bookworm container with `uv`, non-root user `freeflow`, declared volume `/data` for SQLite persistence, internal loopback healthcheck, and uvicorn entrypoint.
- Created `.dockerignore`: Filtered out Git, virtualenvs, local `.env` files, SQLite databases, caches, test suites, and internal scratch directories.
- Created `.github/workflows/ci.yml`: GitHub Actions workflow with `contents: read` permissions, testing Ruff linting, Ruff formatting, Mypy type-checking, and full pytest execution across `ubuntu-latest` and `windows-latest`.
- Modified `pyproject.toml`: Added `httpx>=0.27.0` explicitly to runtime `dependencies`.
- Modified `backend/config.py`: Added `ollama_base_url` setting with `FREEFLOW_` prefix support (`FREEFLOW_OLLAMA_BASE_URL`).
- Modified `backend/main.py`: Initialized default `OllamaAdapter` using `settings.ollama_base_url`.
- Modified `.env.example`: Updated with accurate setting names (`FREEFLOW_DB_PATH`, `FREEFLOW_API_PORT=8000`, `FREEFLOW_OLLAMA_BASE_URL`).
- Modified `docs/DEPLOYMENT.md`: Comprehensive operational manual covering native deployment, containerized Docker deployment, loopback host publishing (`-p 127.0.0.1:8000:8000`), host Ollama networking across platforms, Docker Compose configuration, WAL backup, and forensic corruption recovery.
- Modified `README.md`: Major portfolio enrichment with architecture diagrams, request lifecycle explanations, cURL examples, Docker Compose instructions, verification status, and verified limitations.
- Created `tests/test_packaging_and_config.py`: Added 6 automated tests validating configuration defaults, environment overrides, custom Ollama base URL, Dockerfile security directives, `.dockerignore` filters, and CI workflow matrix structure.
- Updated documentation: `README.md`, `docs/PROJECT_STATUS.md`, `docs/FILE_MAP.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Developers and operators can now run FreeFlow AI natively or via Docker with durable database persistence, easily point containerized instances to host Ollama models, verify builds across Linux and Windows in CI, and review clean documentation and API examples.

**Technical impact:** Test suite expanded from 161 to 167 tests across 13 test files. Pytest, Ruff linting, Ruff formatting, and Mypy type checks pass cleanly with zero regressions.

**Tests run and result:** `uv run pytest -v` (167 passed in 3.85s); `uv run ruff check .` (exit 0); `uv run ruff format --check .` (exit 0); `uv run mypy .` (exit 0).

---

## 2026-11-05T19:45:00+05:30 — Phase 8: Reliability, Security Hardening & Usability Audit

**Summary:** Completed systematic reliability, security, and usability audit of FreeFlow AI. Enforced routing profile timeout overrides on execution context; added exception containment for unexpected adapter crashes with automatic failover and telemetry recording; preserved unswallowed `asyncio.CancelledError` throughout all async boundaries; registered generic 500 handler formatting unhandled server exceptions into OpenAI error envelopes without stack trace or filesystem leakage; expanded management API error sanitization to strip `password` and `secret` patterns; added schema bounds on request models (`model` <= 256, `role` <= 64); implemented graceful shutdown lifecycle for provider adapters (`registry.aclose()`); hardened dashboard against redundant hash view double-rendering and added `:focus-visible` styling for sidebar links to ensure keyboard accessibility. Verified with 12 new deterministic tests in `tests/test_reliability_and_security.py` (161 tests total across 12 files).

**Changed areas / files:**

- Modified `backend/routing/engine.py`: Propagated `profile.timeout_seconds` to `ProviderContext` during candidate execution; added containment for unexpected non-`ProviderError` adapter exceptions into retryable `ProviderUnavailableError` enabling failover to subsequent candidates and telemetry recording; strictly preserved `asyncio.CancelledError` without swallowing.
- Modified `backend/api/errors.py`: Registered `unhandled_exception_handler` for `Exception` to map uncaught 500 errors to standard OpenAI error envelope (`api_error` / `internal_server_error`) with zero stack trace or internal implementation leakage.
- Modified `backend/api/models.py`: Added upper bounds `max_length=256` to `model` in `ChatCompletionRequestPayload`, and `max_length=64` to `role` and `name` in `ChatMessageInput`.
- Modified `backend/management/routes.py`: Extended `sanitize_error` with regex patterns redacting `password[=:]` and `secret[=:]` credential tokens in addition to bearer tokens, api keys, and paths.
- Modified `backend/providers/registry.py`: Added async `aclose()` method to close all registered adapters with cleanup methods.
- Modified `backend/providers/ollama.py`: Added async `aclose()` method with `contextlib.suppress(Exception)` to safely close owned HTTP client connections.
- Modified `backend/main.py`: Updated lifespan shutdown to invoke `await default_registry.aclose()` before closing the SQLite database connection.
- Modified `backend/dashboard/static/dashboard.js`: Added duplicate render guard in `switchView` when already on the target view and hash is synchronized.
- Modified `backend/dashboard/static/dashboard.css`: Added `.nav-link:focus-visible` outline for keyboard navigation accessibility.
- Created `tests/test_reliability_and_security.py`: Added 12 automated unit and integration tests covering profile timeout override, unexpected exception containment and failover, explicit crash abortion, cancellation propagation, unhandled 500 OpenAI envelope mapping, payload bounds validation, comprehensive secret/path sanitization, graceful shutdown adapter and DB cleanup, and cooldown recovery after window expiry.
- Updated documentation: `README.md`, `docs/PROJECT_STATUS.md`, `docs/FILE_MAP.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Operators and client applications experience improved resilience against intermittent adapter crashes, tighter timeout guarantees on latency-sensitive routing profiles, cleaner error envelopes without internal trace leaks, and improved keyboard focus visibility throughout the dashboard.

**Technical impact:** Test suite expanded from 149 to 161 tests across 12 test files. Pytest, Ruff linting, Ruff formatting, and Mypy type checks pass cleanly with zero regressions.

**Tests run and result:** `uv run pytest -v` (161 passed in 4.24s); `uv run ruff check .` (exit 0); `uv run ruff format --check .` (exit 0); `uv run mypy .` (exit 0).

---

## 2026-11-05T19:25:00+05:30 — Phase 7 Milestone P7-M5: Routing Profile Explorer & Diagnostics Inspector

**Summary:** Implemented the dedicated Routing Profile Explorer and Diagnostics Inspector views in the FreeFlow AI dashboard. Activated sidebar navigation to `#profiles` (alias `#routing`) and `#diagnostics`, leaving "Soon" badge exclusively on Settings. Added read-only routing profile cards displaying priority-ordered candidate sequences (#1 Primary, #2 Failover, etc.), retry budgets, timeouts, capability requirement tags, and read-only operator disclaimers. Added the diagnostics inspector rendering gateway runtime status, persistence subsystem health (WAL mode, availability, journal mode, degradation status with honest reason if degraded, schema version note), inventory counters, and operational warnings / degradation feed. Implemented manual refresh buttons with in-flight loading guards, backed by 6 new integration tests (29 tests in `test_dashboard.py`, 149 total across all 11 test files).

**Changed areas / files:**

- Modified `backend/dashboard/templates/dashboard.html`: Activated Routing Profiles (`#profiles`, `id="nav-link-profiles"`, `data-view="profiles"`) and Diagnostics (`#diagnostics`, `id="nav-link-diagnostics"`, `data-view="diagnostics"`) sidebar navigation items (removed disabled attributes and "Soon" badges); added `#profiles-view` panel with header, on-demand refresh button (`#refresh-profiles-btn`), profiles cards container (`#profiles-cards-container`), empty state, and error alert; added `#diagnostics-view` panel with header, on-demand refresh button (`#refresh-diagnostics-btn`), degraded alert banner, diagnostics content container (`#diagnostics-content-container`), and error alert container.
- Modified `backend/dashboard/static/dashboard.css`: Added styling for profiles cards grid, profile cards, candidate sequence boxes, candidate priority badges (`#1 Primary`, `#2 Failover`), capability requirement tags, profile parameters grid, diagnostics inspector container, section blocks, diagnostics grid, item boxes with labels/values/subtext, operational warning cards, and healthy diagnostics cards.
- Modified `backend/dashboard/static/dashboard.js`: Expanded client-side routing (`switchView`) to support `'profiles'` (with `'routing'` alias) and `'diagnostics'`; added in-memory state caches `cachedProfiles` and `cachedDiagnostics` with in-flight guards (`isFetchingProfiles`, `isFetchingDiagnostics`); implemented `fetchProfilesData()` invoking `GET /api/profiles` with Bearer auth; implemented `renderProfilesCards()` with safe DOM creation; implemented `fetchDiagnosticsData()` invoking `GET /api/diagnostics` with Bearer auth; implemented `renderDiagnostics()` structuring diagnostics into Gateway Runtime, Persistence Subsystem, Subsystem Inventory, and Operational Warnings / Degradation Feed; wired manual refresh buttons; preserved in-memory auth lifecycle across view switches.
- Modified `tests/test_dashboard.py`: Updated navigation structure assertions to verify Overview, Providers, Catalog, Profiles, and Diagnostics links are active, with only Settings remaining disabled; added 6 integration tests covering profiles view DOM elements, diagnostics view DOM elements, profiles list and card rendering contract (verifying primary and failover sequence, retry ceiling, and capability constraints), diagnostics normal and degraded contracts (verifying WAL reporting, degraded in-memory mode, and secret/path sanitization), diagnostics uninitialized database reporting, and verification that listing/refreshing profiles and diagnostics executes zero implicit background probes or discovery calls.
- Updated documentation: `README.md`, `docs/PROJECT_STATUS.md`, `docs/FILE_MAP.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Operators can now navigate to the Routing Profiles view in the dashboard to inspect all built-in and restored routing profiles, review candidate failover sequences, retry ceilings, and capability requirements, and clearly understand read-only profile behavior. Operators can also navigate to the Diagnostics view to inspect live gateway operational health, persistence WAL/degradation status, subsystem resource counts, and active operational warnings.

**Technical impact:** Test suite expanded from 143 to 149 tests across 11 test files. Pytest, Ruff linting, Ruff formatting, and Mypy type checks pass cleanly with zero regressions.

**Tests run and result:** `uv run pytest -v` (149 passed in 5.47s); `uv run ruff check .` (exit 0); `uv run ruff format --check .` (exit 0); `uv run mypy .` (exit 0).

---

## 2026-11-05T18:59:00+05:30 — Phase 7 Milestone P7-M4: Model Catalog Explorer & On-Demand Discovery Refresh

**Summary:** Implemented the dedicated Model Catalog Explorer view and explicit on-demand discovery refresh in the FreeFlow AI dashboard. Enabled sidebar navigation to `#catalog`, detailed model deployment cards rendering composite IDs with safe colon handling (`ollama:llama3.2:latest`), provider ownership, locality (`Local` vs `Hosted`), capabilities tags (streaming, tools, vision), context window limits, and last discovered timestamps. Added honest representation of stale models restored from SQLite with distinct warning badges and callouts. Implemented on-demand discovery refresh (`POST /api/catalog/refresh`) with complete/partial/error summary reporting and automatic view synchronization, backed by 7 new integration tests (23 tests in `test_dashboard.py`, 143 total).

**Changed areas / files:**

- Modified `backend/dashboard/templates/dashboard.html`: Activated Model Catalog sidebar navigation item (removed disabled state and "Soon" badge); added `#catalog-view` panel with dedicated header, provider filter dropdown (`#catalog-provider-filter`), on-demand refresh button (`#refresh-catalog-btn`), refresh summary alert banner (`#catalog-refresh-alert`), cards container (`#catalog-cards-container`), empty state (`#catalog-empty-state`), and error alert container (`#catalog-error-alert`).
- Modified `backend/dashboard/static/dashboard.css`: Added styling for catalog controls, filter select dropdown, catalog cards grid, model card headers, title wraps, composite ID code blocks, metadata grid, capability tags (active and inactive states), stale warning callouts with SVG icons, and refresh summary reporting lists.
- Modified `backend/dashboard/static/dashboard.js`: Implemented client-side view routing (`switchView`) supporting `#catalog`; added in-memory catalog data caching (`cachedCatalog`), provider filter selection, DOM-safe card rendering using `document.createElement` and `textContent`, explicit on-demand discovery refresh via `POST /api/catalog/refresh` with duplicate-submission prevention (`isRefreshingCatalog`), complete/partial/error status banners with sanitized provider error messages, and post-refresh catalog view synchronization.
- Modified `tests/test_dashboard.py`: Added 7 new integration tests (23 total) covering active catalog navigation semantics, catalog view DOM elements, active vs. stale model card rendering, colon-tagged model IDs, missing optional metadata handling, verification that listing catalog never runs implicit discovery, successful catalog refresh contract, partial provider failure with sanitized error messages, provider-filtered refresh, and 404 on unregistered providers.
- Updated documentation: `README.md`, `docs/PROJECT_STATUS.md`, `docs/FILE_MAP.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Operators can now navigate to the Model Catalog view in the dashboard, explore all restored and active model deployments, filter by provider, inspect supported capabilities and context window limits, clearly identify stale models awaiting discovery confirmation, and trigger explicit on-demand discovery refreshes with live status reporting.

**Technical impact:** Test suite expanded from 136 to 143 tests across 11 test files. Pytest, Ruff linting, Ruff formatting, and Mypy type checks pass cleanly with zero regressions.

**Tests run and result:** `uv run pytest -v` (143 passed in 12.47s); `uv run ruff check .` (exit 0); `uv run ruff format --check .` (exit 0); `uv run mypy .` (exit 0).

---

## 2026-11-02T01:21:00+05:30 — Phase 7 Milestone P7-M3: Provider Management & Live Probe Dashboard Interface

**Summary:** Implemented the dedicated Provider Management view and explicit live connection probing in the FreeFlow AI dashboard. Enabled sidebar navigation to `#providers`, detailed provider cards rendering non-secret configurations and locality, on-demand connection testing (`POST /api/providers/{provider_id}/test`) with per-provider latency/sanitized error reporting, duplicate test protection, and 6 new integration tests (16 tests in `test_dashboard.py`, 136 total).

**Changed areas / files:**

- Modified `backend/dashboard/templates/dashboard.html`: Activated Providers sidebar navigation item (removed disabled state and "Soon" badge), added `#providers-view` panel with dedicated header, on-demand refresh button, providers cards container (`#providers-cards-container`), empty state, and error alert containers.
- Modified `backend/dashboard/static/dashboard.css`: Added styling for providers management view, provider cards grid, metadata lists, probe status boxes with state badges, and empty states adhering to craft-floor standards.
- Modified `backend/dashboard/static/dashboard.js`: Implemented client-side view routing (`switchView`), in-memory probe result tracking (`providerProbeResults`), duplicate click prevention (`activeProbes`), explicit connection testing via `POST /api/providers/{provider_id}/test`, and safe DOM node rendering.
- Modified `tests/test_dashboard.py`: Added 6 integration tests covering active navigation semantics, provider view DOM elements, healthy/unhealthy connection probe contracts, 404 on unknown providers, safe DOM manipulation, and verification that listing/refreshing never executes implicit background probes.
- Updated documentation: `README.md`, `docs/PROJECT_STATUS.md`, `docs/FILE_MAP.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Operators can now navigate to the Providers view in the dashboard, review registered provider details, and click "Test Connection" to perform explicit, on-demand reachability probes with live latency and sanitized error feedback.

**Technical impact:** Test suite increased from 130 to 136 tests across 11 files. Pytest, Ruff linting, Ruff formatting, and Mypy type checks clean.

**Tests run and result:** `uv run pytest -v` (136 passed in 6.35s); `uv run ruff check .` (exit 0); `uv run ruff format --check .` (exit 0); `uv run mypy .` (exit 0).

---

## 2026-11-02T01:05:00+05:30 — Phase 7 Milestone P7-M2: Web Dashboard App Shell & Overview

**Summary:** Implemented the FreeFlow AI Web Dashboard application shell and operational overview interface served directly by FastAPI. Added responsive, accessible dark-first UI with sidebar navigation, status pills, in-memory Bearer token authentication, metric cards (Gateway, Persistence, Providers, Catalog, Routing Profiles), provider summary table, and root redirect, backed by 10 integration tests.

**Changed areas / files:**

- Created `backend/dashboard/templates/dashboard.html`: Semantic HTML5 application shell with sidebar navigation, "Soon" pill badges on future items, top header with status pill and refresh button, in-memory token connection panel, degraded persistence warning banner, metric cards, and provider summary table.
- Created `backend/dashboard/static/dashboard.css`: Professional, zero-CDN dark-first stylesheet with high-contrast palette, accessible focus indicators, custom scrollbars, responsive layout, and state badges.
- Created `backend/dashboard/static/dashboard.js`: Zero-dependency JavaScript controller managing in-memory token lifecycle, debounced refresh, concurrent fetching of `/api/diagnostics` and `/api/providers`, XSS-safe text rendering via DOM nodes, and degraded/error state handling.
- Created `backend/dashboard/routes.py`: FastAPI routes serving `/dashboard` (HTML) and `/` (HTTP 307 redirect to `/dashboard`).
- Created `backend/dashboard/__init__.py`: Package export for `dashboard_router`.
- Modified `backend/main.py`: Mounted `/dashboard/static` static files directory and included `dashboard_router`.
- Created `tests/test_dashboard.py`: 10 integration tests verifying dashboard HTML delivery, root redirect, static asset delivery, semantic shell elements, disabled future links, zero secret leakage, strictly enforced API auth, and non-interference with existing endpoints.
- Updated documentation: `README.md`, `docs/PROJECT_STATUS.md`, `docs/FILE_MAP.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`.

**User-visible impact:** Operators can open `http://127.0.0.1:8000/` or `http://127.0.0.1:8000/dashboard` in their local browser, enter their API token in-memory, and view live gateway health, persistence mode, registered providers, catalog size, and routing profiles without installing Node/npm or external dependencies.

**Technical impact:** Test suite increased from 120 to 130 tests across 11 files. Pytest, Ruff linting, Ruff formatting, and Mypy clean.

**Tests run and result:** `uv run pytest -v` (130 passed in 1.05s); `uv run ruff check .` (exit 0); `uv run ruff format --check .` (exit 0); `uv run mypy .` (exit 0).

---

## 2026-11-01T11:45:00+05:30 — Phase 7 Milestone P7-M1: Authenticated Management API Endpoints

**Summary:** Implemented secure, authenticated management API under `/api` powering the upcoming FreeFlow AI web dashboard. Added 6 management endpoints (`GET /api/providers`, `POST /api/providers/{provider_id}/test`, `GET /api/catalog`, `POST /api/catalog/refresh`, `GET /api/profiles`, `GET /api/diagnostics`) with zero secret leakage, sanitized error handling, strict Bearer authentication, and 15 new integration tests.

**Changed areas / files:**

- Created `backend/management/models.py`: Strongly-typed Pydantic schemas for provider representations, health test results, catalog entries, refresh summaries, routing profiles, and gateway diagnostics.
- Created `backend/management/routes.py`: Implemented `management_router = APIRouter(prefix="/api")` housing all 6 management endpoints, including sanitization helpers redacting tokens, keys, passwords, and file paths.
- Created `backend/management/__init__.py`: Package export for `management_router`.
- Modified `backend/api/deps.py`: Added `get_provider_registry` and `get_db_manager` FastAPI dependency injection helpers.
- Modified `backend/main.py`: Mounted `management_router` onto the main FastAPI application.
- Modified `backend/db/repositories.py`: Added automatic parent provider row insertion (`ON CONFLICT(id) DO NOTHING;`) during provider refresh transactions to prevent foreign-key violations on unseeded providers.
- Created `tests/test_management_api.py`: 15 comprehensive integration tests covering 401 unauthenticated requests across all routes, zero credential/token leakage, healthy and unhealthy provider test probes, 404 on unregistered providers, active and stale catalog querying with provider filtering and colon tag preservation, atomic refresh workflows, routing profiles inspection, and diagnostics reporting in WAL and degraded in-memory modes.
- Updated documentation: `docs/API_SPECIFICATION.md`, `docs/PROJECT_STATUS.md`, `docs/FILE_MAP.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`, and `README.md`.

**User-visible impact:** External clients and management dashboards can now securely introspect registered providers, trigger connection probes, browse active/stale catalog models, run atomic discovery refreshes, view routing profiles, and inspect gateway persistence diagnostics over authenticated `/api` endpoints without leaking secrets.

**Technical impact:** Test suite increased from 105 to 120 tests (10 test files). Pytest, Ruff linting, Ruff formatting, and mypy type checks pass with 0 warnings/errors.

**Tests run and result:** `uv run pytest -v` (120 passed in 5.26s); `uv run ruff check .` (exit 0); `uv run ruff format --check .` (exit 0); `uv run mypy .` (exit 0).

---

## 2026-11-01T00:23:00+05:30 — Persistence Implementation Audit & Phase 7 Preparation

**Summary:** Completed comprehensive technical audit of SQLite persistence, lifecycle management, connection concurrency, and catalog restoration. Hardened thread synchronization using `threading.RLock`, added collision-resistant forensic corruption backups, enabled dynamic routing profile exposure in `GET /v1/models`, and added 5 regression tests covering offline startup, built-in profile preservation, multi-colon model tags, read-only write failures, and clean connection teardown.

**Changed areas / files:**

- Modified `backend/db/connection.py`: Replaced `threading.Lock` with `threading.RLock` for safe re-entrant locking, added `write_lock` property, added millisecond timestamp precision and collision retry loops in `_preserve_corrupt_file`, and guarded against duplicate corruption preservation during initialization.
- Modified `backend/db/repositories.py`: Wrapped all SQLite database transactions and cursor queries in `with self.db.write_lock:` to guarantee atomic thread isolation across both thread pool worker dispatches and direct callers.
- Modified `backend/main.py`: Enhanced `lifespan` startup to register default local `OllamaAdapter` (zero network calls), restore non-secret provider configurations into catalog contexts without credentials, restore catalog models as stale, restore custom routing profiles, and cleanly close database connections upon shutdown.
- Modified `backend/routing/engine.py`: Added `list_profiles()` and `get_all_profiles()` methods to `RoutingEngine`.
- Modified `backend/api/routes.py`: Updated `GET /v1/models` to dynamically query `engine.list_profiles()` (including restored custom profiles) and catalog entries including restored models (`include_stale=True`).
- Modified `tests/test_persistence.py`: Added 5 targeted regression tests (14 persistence tests total) proving offline startup with Ollama down, restored catalog model visibility in `GET /v1/models`, preservation of built-in routing profiles, multi-colon model tags (`ollama:deepseek-r1:7b:q4_k_m`), read-only write failure rollback, and clean connection cleanup.
- Updated documentation: `docs/PROJECT_STATUS.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`, `README.md`.

**User-visible impact:** `GET /v1/models` dynamically exposes all built-in profiles, custom profiles, and restored catalog models immediately on startup without network access. Corrupt database recovery provides collision-free forensic preservation.

**Technical impact:** Test suite grew from 100 to 105 tests. All 105 pass in 0.74s. Ruff linting, ruff formatting, and mypy clean across 37 source files.

**Tests run and result:** `uv run pytest -v` (105 passed in 0.74s); `uv run ruff check .` (exit 0); `uv run ruff format --check .` (exit 0); `uv run mypy .` (exit 0).

---

## 2026-10-31T23:22:00+05:30 — Phase 4 Task P4-T1: SQLite Persistence & Startup Restoration

**Summary:** Implemented standard-library SQLite persistence for the Model Catalog, non-secret provider configurations, and custom routing profiles, complete with PRAGMA user_version schema versioning, WAL journal mode, lifespan startup restoration with stale marking, transactional rollback, honest degraded mode, and zero secret leakage.

**Changed areas / files:**

- Created `backend/db/schema.py`: PRAGMA user_version migration system with v1 DDL for `providers`, `catalog_models`, and `routing_profiles`.
- Created `backend/db/connection.py`: `DatabaseManager` providing WAL mode, busy timeouts, integrity probes (`PRAGMA quick_check`), thread-safe worker execution via `threading.Lock`, forensic corruption backup (`.corrupt.<timestamp>.db`), and observable in-memory degraded mode fallback.
- Created `backend/db/repositories.py`: `CatalogRepository` for atomic multi-model discovery upserts (`save_provider_refresh`), stale marking (`mark_provider_stale`), provider registry configuration, startup restoration, and custom routing profile persistence.
- Created `backend/db/__init__.py`: Database package exports.
- Modified `backend/config.py`: Added `db_path: str = Field("freeflow.db", ...)` supporting `FREEFLOW_DB_PATH`.
- Modified `backend/catalog/service.py`: Added repository binding, startup restoration (`restore_from_repository`), and atomic persistence transactional hooks during provider refreshes with automatic rollback on error.
- Modified `backend/main.py`: Added FastAPI `lifespan` handler to initialize `DatabaseManager`, run migrations, bind repository to `default_catalog`, restore models as stale, restore custom routing profiles into `RoutingEngine`, and report database health in `GET /health`.
- Modified `.gitignore`: Added `*.db-wal` and `*.db-shm`.
- Created `tests/test_persistence.py`: 9 integration tests covering schema creation, startup restoration, stale reconciliation, zero secret leakage, transaction rollback, concurrent WAL writes, corruption preservation and degraded mode, health reporting, and profile persistence.
- Updated documentation: `docs/IMPLEMENTATION_PLAN.md`, `docs/PROJECT_STATUS.md`, `docs/DATA_MODEL.md`, `docs/FILE_MAP.md`, `docs/CHANGELOG.md`, `docs/SESSION_LOG.md`, `README.md`.

**User-visible impact:** Discovered models and custom routing profiles persist across application restarts. `GET /health` reports detailed database availability and degraded mode status.

**Technical impact:** Test suite grew from 91 to 100 tests. All 100 pass in 0.94s. Ruff linting, formatting, and mypy clean across 37 source files.

**Tests run and result:** `uv run pytest -v` (100 passed in 0.94s); `uv run ruff check .` (exit 0); `uv run ruff format --check .` (exit 0); `uv run mypy .` (exit 0).

**Related:** Phase 4 task P4-T1.

---

## 2026-10-31T23:07:00+05:30 — Phase 6: OpenAI-Compatible API

**Summary:** Implemented the OpenAI-compatible v1 HTTP gateway exposing `GET /v1/models` and `POST /v1/chat/completions`, normalized error envelopes, Bearer authentication, honest streaming rejection, and integration tests.

**Changed areas / files:**

- Created `backend/api/models.py`: OpenAI-compliant request and response Pydantic models (`ModelListResponse`, `ModelCard`, `ChatCompletionRequestPayload`, `ChatCompletionResponsePayload`, `OpenAiErrorEnvelope`).
- Created `backend/api/deps.py`: FastAPI dependencies providing `ModelCatalog`, `RoutingEngine`, and `verify_token` Bearer authentication.
- Created `backend/api/errors.py`: Exception handlers normalizing `ProviderError`, `HTTPException`, and `RequestValidationError` into standard OpenAI error envelopes (`type`, `message`, `param`, `code`) without leaking prompts or stack traces.
- Created `backend/api/routes.py`: `v1_router` implementing `GET /v1/models` and `POST /v1/chat/completions`.
- Created `backend/api/__init__.py`: Package exports for `v1_router` and `register_error_handlers`.
- Modified `backend/main.py`: Mounted `v1_router` and registered OpenAI error handlers while preserving `/health` and `/protected`.
- Created `tests/test_api_v1.py`: 12 integration tests covering Bearer auth, model listing, non-streaming completions, profile routing, colon-tagged model routing, streaming rejection with 400, error mapping (400/404/429/504), and privacy.
- Updated documentation: `docs/IMPLEMENTATION_PLAN.md`, `docs/PROJECT_STATUS.md`, `docs/API_SPECIFICATION.md`, `docs/FILE_MAP.md`, `README.md`.

**User-visible impact:** Standard OpenAI-compatible clients and tools can configure `http://127.0.0.1:8000/v1` as their base URL and send standard chat completion and model listing requests to FreeFlow AI.

**Technical impact:** Test suite grew from 79 to 91 tests. All 91 pass in 0.43s. Ruff linting, ruff formatting, and mypy clean across 32 source files.

**Tests run and result:** `uv run pytest -v` (91 passed in 0.43s); `uv run ruff check .` (exit 0); `uv run ruff format --check .` (exit 0); `uv run mypy .` (exit 0).

**Related:** Phase 6 tasks P6-T1 through P6-T5.

---

## 2026-10-31T22:57:00+05:30 — Phase 5: Routing Engine & Automatic Failover

**Summary:** Implemented the intelligent `RoutingEngine` with colon-safe target resolution, explicit non-fallback rules, routing profiles, capability filtering, deployment health tracking and cooldown windows, bounded failover for retryable errors, and structured telemetry decision events without leaking prompt text.

**Changed areas / files:**

- Modified `backend/catalog/service.py`: Added `asyncio.Lock` per provider and snapshot reads to guarantee concurrent refresh safety and prevent dictionary mutation during iteration.
- Created `backend/routing/models.py`: `TargetResolution`, `RoutingProfile`, `FailoverAttempt`, and `RoutingDecisionEvent` data models.
- Created `backend/routing/cooldown.py`: `CooldownTracker` managing consecutive failure thresholds, temporary exclusion windows, and injectable clock.
- Created `backend/routing/resolver.py`: `ModelResolver` providing colon-safe model resolution and capability validation.
- Created `backend/routing/engine.py`: `RoutingEngine` coordinating explicit vs. profile execution, failover budget, and non-retryable error aborts.
- Created `backend/routing/__init__.py`: Package exports for routing engine, resolver, cooldown tracker, and models.
- Created `tests/test_routing.py`: 11 deterministic unit tests covering concurrency, colon parsing, explicit routing, bounded failover, non-retryable aborts, capability filtering, cooldown, and telemetry privacy.
- Updated documentation: `docs/IMPLEMENTATION_PLAN.md`, `docs/PROJECT_STATUS.md`, `docs/ROUTING_AND_FAILOVER.md`, `docs/FILE_MAP.md`, `README.md`.

**User-visible impact:** Gateway intelligently routes requests according to named profiles (`default`, `coding`, `fast`, `reasoning`) or explicit deployment IDs (`ollama:llama3.2:3b`), failing over gracefully across eligible backends upon transient failures.

**Technical impact:** Total test suite increased from 68 to 79 tests. All 79 pass in 1.05s. Ruff linting, ruff formatting, and mypy clean across 26 source files.

**Tests run and result:** `uv run pytest -v` (79 passed in 1.05s); `uv run ruff check .` (exit 0); `uv run ruff format --check .` (exit 0); `uv run mypy .` (exit 0).

**Related:** Phase 5 tasks P5-T1 through P5-T7.

---

## 2026-10-31T22:30:00+05:30 — Model Catalog & Provider Management

**Summary:** Implemented the unified `ModelCatalog` engine, `CatalogEntry` with composite IDs (`<provider_id>:<model_id>`), isolated provider discovery, stale tracking, and deterministic unit tests.

**Changed areas / files:**

- Created `backend/catalog/models.py`: `CatalogEntry` and `CatalogRefreshResult` tracking capabilities, timestamps, locality, and stale status
- Created `backend/catalog/service.py`: `ModelCatalog` service managing multi-provider discovery, per-provider fault isolation, duplicate handling, and capability filtering
- Created `backend/catalog/__init__.py`: exported `CatalogEntry`, `CatalogRefreshResult`, `ModelCatalog`, `default_catalog`
- Created `tests/test_catalog.py`: 10 unit tests covering multi-provider discovery, shared model name disambiguation, provider fault isolation, stale entry retention, model departure/reappearance, capability filtering, empty list handling, and deduplication
- Updated `docs/IMPLEMENTATION_PLAN.md`, `docs/PROJECT_STATUS.md`, `docs/MODEL_CATALOG.md`, `docs/FILE_MAP.md`, and `README.md`

**User-visible impact:** Aggregates installed local and registered mock models under unambiguous IDs. One offline or failing provider does not block catalog availability of other healthy providers.

**Technical impact:** 68 automated tests passing in 0.68s. Ruff lint, ruff format, and mypy clean across 20 source files.

**Tests run and result:** `uv run pytest -v` → 68 passed in 0.68s. `uv run ruff check .` → all passed. `uv run ruff format --check .` → 140 files formatted. `uv run mypy .` → 0 issues in 20 files.

**Related:** Phase 4 tasks P4-T2, P4-T3, P4-T4, P4-T5; session log 2026-10-31T22:27:00+05:30

---

## 2026-10-31T22:20:00+05:30 — Phase 2: Ollama Adapter and Capability Metadata (P2-T3 & P2-T5)

**Summary:** Implemented the local Ollama provider adapter (`OllamaAdapter`), capability normalization (`detect_ollama_capabilities`), and hermetic test suite using `httpx.MockTransport`. Phase 2 is complete.

**Changed areas / files:**

- Created `backend/providers/ollama.py`: `OllamaAdapter` with model discovery (`GET /api/tags`), health checking (`GET /`), chat completions (`POST /api/chat`), and error taxonomy mapping
- Added capability normalization in `backend/providers/ollama.py`: `detect_ollama_capabilities` normalizes vision, tool calling, streaming (`True`), and preserves unknown context windows as `None`
- Updated `backend/providers/__init__.py`: exported `OllamaAdapter` and `detect_ollama_capabilities`
- Created `tests/test_ollama.py`: 21 automated unit tests covering discovery, capabilities, health probes, completions, honest missing usage, and error mapping without external dependencies
- Updated `docs/IMPLEMENTATION_PLAN.md`, `docs/PROJECT_STATUS.md`, `docs/PROVIDER_INTEGRATIONS.md`, `docs/FILE_MAP.md`, and `README.md`

**User-visible impact:** The gateway can discover local Ollama models and execute chat completions against local runtimes with honest usage and error reporting.

**Technical impact:** 58 automated tests passing in 0.58s. All ruff lint, ruff format, and mypy type checks passing with 0 errors across 16 source files.

**Tests run and result:** `uv run pytest -v` → 58 passed in 0.58s. `uv run ruff check .` → all passed. `uv run ruff format --check .` → 136 files formatted. `uv run mypy .` → 0 issues in 16 files.

**Related:** Phase 2 tasks P2-T3 and P2-T5; session log 2026-10-31T22:16:00+05:30

---

## 2026-10-31T17:52:00+05:30 — Phase 2: Provider Abstraction and Mock Implementation

**Summary:** Implemented provider-agnostic adapter interface (`ProviderAdapter`), typed request/response models, normalized error taxonomy, deterministic `MockProviderAdapter`, and adapter registry.

**Changed areas / files:**

- Created `backend/providers/__init__.py` exporting public provider interfaces and types
- Created `backend/providers/base.py` defining `ProviderAdapter` ABC, `ChatMessage`, `ChatCompletionRequest`, `ChatCompletionResponse`, `UsageInfo`, `ModelCapability`, `ProviderModel`, `ConnectionHealth`, and `ProviderContext`
- Created `backend/providers/errors.py` defining `ErrorCategory` enum and `ProviderError` hierarchy with `is_retryable` property
- Created `backend/providers/mock.py` implementing `MockProviderAdapter` with deterministic responses, error simulations, model discovery, and usage tracking
- Created `backend/providers/registry.py` providing decoupled adapter management
- Created `tests/test_providers.py` adding 19 unit tests covering models, errors, mock behavior, and registry

**User-visible impact:** Foundational provider interface ready for Ollama and hosted adapters. Missing usage is honestly reported as unknown rather than fabricated zero.

**Technical impact:** 37 automated tests passing in 0.29s. Zero lint, format, or type-check issues across 14 Python source files.

**Tests run and result:** `uv run pytest -v` → 37 passed in 0.29s. `uv run ruff check .` → all passed. `uv run ruff format --check .` → 134 files formatted. `uv run mypy .` → 0 issues in 14 files.

**Related:** Phase 2 tasks P2-T1, P2-T2, P2-T4; session log 2026-10-31T17:47:00+05:30

---

## 2026-10-31T17:30:00+05:30 — Phase 1 verification documentation update

**Summary:** Updated documentation to reflect verified Phase 1 backend skeleton state: `PROJECT_STATUS.md`, `CHANGELOG.md`, `SESSION_LOG.md`, `FILE_MAP.md`, and `README.md`.

**Changed areas / files:**

- Updated `docs/PROJECT_STATUS.md` with verified implementation status, test results, and next tasks
- Updated `docs/CHANGELOG.md` (this file) with Phase 1 and documentation entries
- Updated `docs/SESSION_LOG.md` with Phase 1 verification and documentation sessions
- Updated `docs/FILE_MAP.md` with all new files (backend, tests, PRODUCT.md, uv.lock)
- Updated `README.md` with current backend status, setup instructions, and test runner

**User-visible impact:** Documentation now accurately reflects what exists and what was tested.

**Technical impact:** None — documentation only, no application code changed.

**Tests run and result:** `uv run pytest -v` → 18 passed (0.25s); `uv run ruff check .` → all passed; `uv run ruff format --check .` → 128 files formatted; `uv run mypy .` → 0 issues in 8 files. Run on 2026-10-31T17:29+05:30.

**Related:** Session log 2026-10-31T17:29:00+05:30

---

## 2026-10-30T20:20:00+05:30 — Phase 1 backend skeleton verification and fixes

**Summary:** Completed Phase 1 backend skeleton verification. Fixed bugs, created missing files, added test suite, ran all quality checks.

**Changed areas / files:**

- Created `backend/__init__.py` (package init for relative imports)
- Fixed `backend/config.py`: comment syntax error, added `env_prefix = "FREEFLOW_"`, replaced deprecated `class Config` with `model_config`
- Fixed `backend/logger.py`: import sorting, formatting (ruff)
- Fixed `backend/main.py`: import sorting, formatting, `noqa: B008` for FastAPI Depends pattern
- Fixed `pyproject.toml`: removed false MIT license classifier, added ruff/mypy/pytest config sections
- Fixed `.env.example`: aligned env var names to `FREEFLOW_API_HOST`, `FREEFLOW_API_PORT`
- Created `tests/test_health.py` (3 health endpoint tests)
- Created `tests/test_auth.py` (6 auth rejection and success tests)
- Created `tests/test_logging.py` (9 secret redaction tests)
- Updated `tests/conftest.py` formatting
- Updated `uv.lock` with dev dependencies

**User-visible impact:** Backend starts and serves health check. Auth rejects unauthenticated requests.

**Technical impact:** 18 tests pass. Ruff lint, ruff format, and mypy all clean.

**Tests run and result:** `uv run pytest -v` → 18 passed in 0.25s. `uv run ruff check .` → all passed. `uv run ruff format --check .` → all formatted. `uv run mypy .` → 0 issues in 8 files.

**Related:** Phase 1 tasks P1-T1 through P1-T5; session log 2026-10-30T20:07:00+05:30

---

## 2026-10-29T15:14:00+05:30 — Documentation baseline (Phase 0)

**Summary:** Established the documentation-first repository for FreeFlow AI. No application features were implemented.

**Changed areas / files:**

- Added `AGENTS.md`, `README.md`, `.gitignore`, `.env.example`
- Added `docs/` map and design documents (requirements, plan, status, architecture, data model, API, catalog, routing, providers, frontend, security, testing, setup, deployment, file map, risks)
- Added `docs/decisions/ADR-0001-local-first-architecture.md`
- Added this changelog and `docs/SESSION_LOG.md`
- Preserved `FreeFlow_AI_Project_Plan_for_Cursor.md`

**User-visible impact:** None in software. Contributors now have an onboarding path and live status file.

**Technical impact:** Future agents are required to read `AGENTS.md` and `docs/` before coding. Meaningful changes must update docs, changelog, and session log.

**Tests run and result:** Not run — no application or test runner. Git commands failed with `fatal: not a git repository` (expected).

**Related:** ADR-0001; session log 2026-10-29T15:06:11+05:30; `PROJECT_STATUS.md`
