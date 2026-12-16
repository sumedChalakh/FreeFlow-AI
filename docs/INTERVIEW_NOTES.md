# Interview notes — FreeFlow AI

**Last updated:** 2026-12-16T19:34:52+05:30  
**Status:** Offline Phase 13 complete (`P13-T1`, `P13-T2`, `P13-T5`, `P13-T4`; `P13-T3` sizing blocked on `.env` keys). Evaluation numbers and router sections will be filled in as live Phase 13–15 runs complete.

---

## 1. Why this architecture? What did you try first and what changed?

- **Local-first gateway (`ADR-0001`):** FreeFlow AI runs as a FastAPI service bound to `127.0.0.1` by default, exposing an OpenAI-compatible subset (`/v1/models`, `/v1/chat/completions`), a management API (`/api/*`), and a zero-CDN HTML/CSS/JS dashboard (`/dashboard`).
- **Frontend pivot:** An early design doc proposed React + TypeScript + Vite in a separate `frontend/` folder, which was superseded in Phase 7 by server-served vanilla HTML/CSS/JS (`backend/dashboard/`) with volatile in-memory Bearer token auth so operators run one process with zero Node build tooling.
- **Provider abstraction:** All provider adapters implement `ProviderAdapter` (`backend/providers/base.py`) and register via `ProviderFactory` (`backend/providers/factory.py`), avoiding `if provider == ...` branches inside `RoutingEngine`. Nine OpenAI-compatible adapters share `OpenAICompatibleAdapter`, while Anthropic and Gemini implement native wire-format translation.
- **Public deployment separation (`ADR-0002` draft):** Multi-user hosting is isolated behind an explicit draft ADR (hashed user API keys, encrypted per-user provider keys, per-user rate limits, deletion on request, no prompt storage by default) rather than relaxing local loopback assumptions casually.

## 2. How is the router trained, and what are its features, labels and failure modes?

*Pending Phases 13–14. Static priority profiles (`default`, `coding`, `fast`, `reasoning`) and explicit `provider:model` routing are implemented today; learned routing is not yet built.*

## 3. How do you know it works? Show the baselines, the curve and the confidence intervals.

*Pending Phases 13 (`P13-T3` sizing & `P13-T6` score table) through 15. Offline dataset schema/cards (`docs/DATA_CARDS/`), SHA-256 frozen split verification (`eval/splits.py`), deterministic verifiers (`eval/verifiers.py`), and resumable live-discovery collector (`eval/collector.py`) are implemented and covered by 427 hermetic unit/integration tests.*

## 4. What does the router get wrong, and why?

*Pending Phase 15 failure analysis (`>= 30` hand-read failure cases on frozen test split).*

## 5. How does the system fail safely? (cooldowns, fallbacks, kill switch, guardrails)

- **Implemented now:**
  - `ModelResolver` separates explicit requests (`provider:model`, strict non-fallback) from profile routing (priority-ordered failover).
  - `is_provider_routable()` excludes disabled or unconfigured (`MissingAuth`) providers before selection.
  - `CooldownTracker` temporarily excludes deployments after consecutive retryable failures (`timeout`, `unavailable`, `rate_limit`).
  - Non-retryable errors (`auth`, `permission`, `invalid_request`, `context_length`) abort immediately without wasting retry budget.
  - **Pre-first-token streaming failover (`P11-T3`):** `RoutingEngine.stream_chat()` primes the first chunk before starting the SSE response so pre-token errors fail over cleanly, while post-token errors never switch providers.
  - Unexpected non-`ProviderError` crashes are contained and mapped to retryable `ProviderUnavailableError` while preserving `asyncio.CancelledError`.
  - Corrupt SQLite databases are preserved forensically and fall back to observable `in_memory_fallback`.
- **Planned (Phases 14, 16):** Confidence fallback and static-profile kill switch (`P14-T4`), and input/output guardrails + context budgeting (`P16`).

## 6. What are the privacy choices and the cost of the feedback loop?

- **Implemented now:** Zero prompt/completion persistence (`request_events` schema v2 stores routing/token/simulated-cost metadata only, verified by a sentinel DB scan in `tests/test_request_events.py`); `SecretStr` auth wrapping; `SecretRedactor` in `structlog`; `sanitize_error()` stripping tokens/keys/paths; environment-only credentials by default with optional Windows `keyring` gated off (`FREEFLOW_ENABLE_CREDENTIAL_STORE=false`, `P11-T4`).
- **Planned (Phase 17):** Strictly **opt-in** live sampling with retention caps and deletion on request (`P17-T1`).

## 7. What would you do with more time or budget?

*To be completed after Phase 15 evaluation results are measured.*
