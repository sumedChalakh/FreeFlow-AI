# Implementation plan

**Last updated:** 2026-12-16T18:49:51+05:30  
**Current phase:** Phase 11 complete (`P11-T0`–`P11-T4` verified; awaiting Phase 11 owner review before Phase 12).  
**Next task:** `P12-T1` (`request_events` metadata migration) after Phase 11 review.

Effort figures are **ranges and estimates**, not commitments. Do not silently mark a task done; require evidence in `PROJECT_STATUS.md` and tests/logs.

---

## How to read this plan

- Task IDs are stable (`P0-T1`, `P1-T2`, …).
- Dependencies are other task IDs or phase exit gates.
- Docs/tests listed for a phase are required before that phase can be marked complete.
- Technology choices in later phases remain **proposed** until recorded in an ADR.

---

## Phase 0 — Repository audit and documentation baseline

**Status:** Complete and superseded by implemented Phases 1–9.

| ID | Task | Depends | Acceptance | Status |
|---|---|---|---|---|
| P0-T1 | Inspect directory, Git, existing files | — | Findings recorded honestly | **Done** |
| P0-T2 | Create `AGENTS.md` and `docs/` system | P0-T1 | Required files exist | **Done** |
| P0-T3 | Define requirements, architecture, API, data model | P0-T2 | Docs internally consistent | **Done** |
| P0-T4 | Record risks, assumptions, open questions, ADR-0001 | P0-T3 | Unresolved decisions explicit | **Done** |
| P0-T5 | Owner review of documentation baseline | P0-T4 | Superseded by implementation | **Done** |

---

## Phase 1 — Backend skeleton and local health

**Status:** Complete and verified (`backend/main.py`, `config.py`, `logger.py`, `/health`, Bearer auth, `pyproject.toml`, `.github/workflows/ci.yml`).

| ID | Task | Depends | Acceptance | Status |
|---|---|---|---|---|
| P1-T1 | Create backend package and configuration | P0-T5 | App starts from documented commands | **Done (verified)** |
| P1-T2 | `GET /health` | P1-T1 | Returns documented JSON; test passes | **Done (verified)** |
| P1-T3 | Local API authentication | P1-T1 | Unauthenticated requests rejected | **Done (verified)** |
| P1-T4 | Structured, redacted logging | P1-T1 | Secrets not present in log fixtures | **Done (verified)** |
| P1-T5 | Format, lint, typecheck, test commands | P1-T1 | Commands documented and run | **Done (verified)** |
| P1-T6 | Minimal CI workflow | Owner approval | `.github/workflows/ci.yml` passing | **Done (verified)** |

---

## Phase 2 — Provider abstraction and local inference

**Status:** Complete and verified (`P2-T1`, `P2-T2`, `P2-T3`, `P2-T4`, `P2-T5` all verified).  
**Estimated effort:** 2–4 days.

| ID | Task | Depends | Acceptance | Status |
|---|---|---|---|---|
| P2-T1 | Provider adapter protocol/interface | P1 exit | Interface documented and imported by tests | **Done (verified)** |
| P2-T2 | Mock provider | P2-T1 | Deterministic success/timeout/invalid/unsupported | **Done (verified)** |
| P2-T3 | Ollama adapter | P2-T1 | Connection test + chat against local runtime when present; mocks otherwise | **Done (verified)** |
| P2-T4 | Error and response normalization | P2-T1 | Shared error categories used | **Done (verified)** |
| P2-T5 | Capability metadata | P2-T3 | Unknown capabilities labeled unknown | **Done (verified)** |

**Exit gate:** Requests can be routed to a local model when configured; mock tests cover success, timeout, invalid response, unsupported capability; provider logic is separate from API routes and core routing. **(Exit gate passed; 58 tests passing).**

---

## Phase 3 — Hosted provider integrations (Multi-Provider Integration Steps 1–5.4)

**Status:** Mock-tested adapters implemented (`openai`, `groq`, `mistral`, `anthropic`, `gemini`, `deepseek`, `openrouter`, `together`, `perplexity`, plus `OpenAICompatibleAdapter` and `ProviderFactory`); live verification of two primary free-tier providers and streaming/credential store continue in Phase 11 (`P11-T1`–`P11-T4`).

| ID | Task | Depends | Acceptance | Status |
|---|---|---|---|---|
| P3-T1 | Select first hosted providers from official docs + credentials | Owner (`OQ-004`) | Carried forward to `P11-T2` | **Open (`OQ-004`)** |
| P3-T2 | Implement adapters one at a time | P3-T1, P2-T1 | 9 hosted adapters implemented with hermetic mocks | **Done (mock-tested)** |
| P3-T3 | Safe credential configuration | P1-T3, security design | Env-only (`MissingAuth` when absent); `keyring` carried to `P11-T4` | **Done (env-only)** |
| P3-T4 | Usage metadata and error normalization | P3-T2 | Missing usage stored as `None`, not zero | **Done (mock-tested)** |
| P3-T5 | Document limitations and terms | P3-T2 | `PROVIDER_INTEGRATIONS.md` updated; live-verify in `P11-T2` | **Partial (`P11-T2`)** |

---

## Phase 4 — Model catalog & persistence

**Status:** Completed and verified (`P4-T1` through `P4-T5` verified with deterministic tests).  
**Estimated effort:** 2–4 days.

| ID | Task | Depends | Acceptance | Status |
|---|---|---|---|---|
| P4-T1 | Catalog schema and persistence | Data model | Standard-library SQLite schema, migrations, WAL mode, degraded fallback, startup restore | **Done (verified)** |
| P4-T2 | Discovery where official APIs support it | P2/P3 | Failures keep cache, mark stale | **Done (verified)** |
| P4-T3 | Local Ollama inventory | P2-T3 | Separate from hosted entries via composite ID | **Done (verified)** |
| P4-T4 | Manual refresh and caching | P4-T1/Service | Freshness timestamp stored | **Done (verified)** |
| P4-T5 | Capability normalization | P4-T2 | Unknown fields explicit | **Done (verified)** |

**Exit gate:** Models discoverable from implemented sources; stale/unknown represented; catalog entry is not automatically an eligible inference target; SQLite persistence preserves state across restarts and handles corrupt files gracefully. Passed on 2026-10-31.

---

## Phase 5 — Routing and automatic failover

**Status:** Completed and verified (`P5-T1` through `P5-T7` verified with deterministic tests).  
**Estimated effort:** 3–5 days.

| ID | Task | Depends | Acceptance | Status |
|---|---|---|---|---|
| P5-T1 | Explicit model selection | P4, P2 | Exact deployment used; no silent fallback | **Done (verified)** |
| P5-T2 | `auto` routing profiles | P5-T1 | Profiles prioritize candidates dynamically or configured | **Done (verified)** |
| P5-T3 | Capability filters | P5-T1 | Vision/tools/streaming filters exclude incompatible backends | **Done (verified)** |
| P5-T4 | Health and cooldown | P5-T1 | Consecutive failures trigger temporary exclusion window | **Done (verified)** |
| P5-T5 | Retry budget, backoff, `Retry-After` | P5-T4 | Bounded retries; no infinite loops | **Done (verified)** |
| P5-T6 | Error classification | P5-T5 | Auth/context/invalid abort immediately; only retryable failover | **Done (verified)** |
| P5-T7 | Structured routing-decision events | P5-T1 | Telemetry audit events record metadata without prompt text | **Done (verified)** |

**Exit gate:** Deterministic tests for selection and fallback; no infinite retries; streaming limitations enforced; decisions inspectable without secrets/prompts. Passed on 2026-10-31.

---

## Phase 6 — OpenAI-compatible API

**Status:** Completed and verified (`P6-T1`, `P6-T2`, `P6-T3`, `P6-T5` verified with integration tests; `P6-T4` streaming explicitly deferred and rejected with 400).  
**Estimated effort:** 2–4 days.

| ID | Task | Depends | Acceptance | Status |
|---|---|---|---|---|
| P6-T1 | `GET /v1/models` | P4, P1-T3 | Lists aliases, profiles, and discovered catalog models | **Done (verified)** |
| P6-T2 | `POST /v1/chat/completions` non-streaming | P5, P6-T1 | OpenAI-compatible non-streaming chat completions | **Done (verified)** |
| P6-T3 | Error normalization | P6-T2 | Stable OpenAI error envelopes (`message`, `type`, `code`, `param`) | **Done (verified)** |
| P6-T4 | Streaming | P6-T2 + failure design | Explicitly unsupported in this slice; rejected honestly with 400 | **Deferred (honestly rejected)** |
| P6-T5 | IDE/client setup docs | P6-T2 | Compatible-client configuration instructions | **Done (verified)** |

**Exit gate:** Compatible client can succeed; tests cover success and failure; compatibility limits documented; bound to loopback by default. Passed on 2026-10-31.

---

## Phase 7 — Dashboard

**Status:** Core views complete (`P7-M1`–`P7-M5`: Overview, Providers, Model Catalog, Routing Profiles, Diagnostics in `backend/dashboard/`); Usage & Events (`P12-T3`), Router explanations (`P14-T5`), Guardrails (`P16-T5`), and Drift (`P17-T3`) scheduled in Router Track.

---

## Phase 8 — Reliability, security, and usability

**Status:** Complete and verified (`tests/test_reliability_and_security.py`).

---

## Phase 9 — Packaging and portfolio release

**Status:** Complete and verified (`Dockerfile`, `.dockerignore`, `.github/workflows/ci.yml`, `tests/test_packaging_and_config.py`). License (`OQ-001`) remains pending.

---

## Router Track (Phases 11–18)

### Phase 11 — Foundations and hosted providers (finish Phase 3 + streaming)

| ID | Task | Depends | Acceptance | Status |
|---|---|---|---|---|
| P11-T0 | Reconcile stale docs, record baseline gate & skills, record OQ-005/OQ-009, draft ADR-0002 | — | Docs match reality; ADR-0002 drafted; session log complete | **Done** |
| P11-T1 | Generic OpenAI-compatible adapter (`openai_compat` / `OpenAICompatibleAdapter`) | P11-T0 | Configurable base URL, auth header, discovery, timeouts, error taxonomy; fake-server tests | **Done (verified)** |
| P11-T2 | Two primary hosted free-tier adapters (`OQ-004`: Gemini & Groq + optional OpenRouter), official docs URLs/dates, manual smoke script | P11-T1 | Official docs verified; smoke script for owner; zero live calls in automated tests | **Done (verified)** |
| P11-T3 | SSE streaming for `/v1/chat/completions` | P11-T2 | Capability flags, pre-first-token failover only, mid-stream error handling, API spec updated | **Done (verified)** |
| P11-T4 | Secure credential handling (`keyring` on Windows, off by default per `OQ-005`) | P11-T0 | Flagged off by default; zero leakage in logs, GET responses, DB, or fixtures | **Done (verified)** |

### Phase 12 — Request events and cost accounting (metadata only)

| ID | Task | Depends | Acceptance | Status |
|---|---|---|---|---|
| P12-T1 | `request_events` table migration (no prompt/response text) | Phase 11 | Metadata + simulated cost stored; `DATA_MODEL.md` updated | Done |
| P12-T2 | Versioned price table with source URL & access date | P12-T1 | Unknown price stays unknown, never zero | Done |
| P12-T3 | `GET /api/events` (filters + pagination) & Usage & Events dashboard page | P12-T1 | Real data only (`impeccable` for UI) | Done |
| P12-T4 | Tests for redaction, no-prompt persistence, pagination, unknown tokens | P12-T3 | Automated test fails if prompt text reaches DB | Done |

### Phase 13 — Evaluation data and collector (offline, resumable)

| ID | Task | Depends | Acceptance | Status |
|---|---|---|---|---|
| P13-T1 | Choose 4–5 verifiable task families + data cards (`docs/DATA_CARDS/`) | `EVALUATION_PROTOCOL.md` | Licenses/availability verified before use | Done |
| P13-T2 | Freeze train/dev/test splits with fixed seed & file hashes | P13-T1 | Test split frozen and never tuned on | Done |
| P13-T3 | Propose & assemble public prompt set sized from verified quotas | P13-T2 | Size derived from real quotas & approved by owner; no user prompts | Pending (awaiting `smoke_hosted` + quota sizing approval) |
| P13-T4 | Resumable, rate-limit-aware, cache-keyed collector | P13-T3 | Exact model IDs & dates recorded (live provider discovery, never `prices.json`) | Done (mock + local Ollama verified; hosted runs blocked on `.env` keys) |
| P13-T5 | Deterministic verifiers (+ adversarial tests) | P13-T1 | Unit tests per task family | Done |
| P13-T6 | Score store (`results/scores.parquet` or SQLite) + summary | P13-T4, P13-T5 | Generated per-model/task accuracy, latency, simulated cost | Pending |

### Phase 14 — The learned router (core)

| ID | Task | Depends | Acceptance | Status |
|---|---|---|---|---|
| P14-T1 | Baselines (always-small, always-large, random, oracle, simple rules) | Phase 13 | Measured and saved first | Pending |
| P14-T2 | Configurable label definition (cheapest model meeting quality bar) | P14-T1 | Documented in `ROUTER_DESIGN.md` | Pending |
| P14-T3 | Features & v1 classifier/regressor + calibrated probabilities | P14-T2 | CPU millisecond inference; overhead measured | Pending |
| P14-T4 | Decision policy + confidence fallback + static kill switch | P14-T3 | Kill switch forces static profile | Pending |
| P14-T5 | Integrate into `RoutingEngine` (`model: "auto"`) + dashboard decision view | P14-T4 | Decisions logged without prompt text | Pending |
| P14-T6 | Shadow mode logging without affecting live traffic | P14-T5 | Safe promotion prerequisite | Pending |
| P14-T7 | Optional v2 fine-tuned router (only after v1 measured) | P14-T6 | Evaluated strictly against v1 | Pending |

### Phase 15 — Evaluation report

| ID | Task | Depends | Acceptance | Status |
|---|---|---|---|---|
| P15-T1 | Reproducible report command (`eval.report`) writing `docs/RESULTS/` | Phase 14 | Frozen test split only | Pending |
| P15-T2 | Cost vs. quality curve + threshold sweep across all strategies | P15-T1 | Generated artifacts only | Pending |
| P15-T3 | Per-task breakdown, calibration, p50/p95 latency, >=30 hand-read failures | P15-T1 | Failure notes included | Pending |
| P15-T4 | Bootstrap confidence intervals on headline numbers | P15-T1 | Honest noise reporting | Pending |
| P15-T5 | Offline CI regression eval with documented tolerance | P15-T1 | Zero network or real providers | Pending |
| P15-T6 | Honest summary (what worked, failed, and next steps) | P15-T2–T5 | Recorded in `docs/RESULTS/` & `INTERVIEW_NOTES.md` | Pending |

### Phase 16 — Guardrails and context budgeting

| ID | Task | Depends | Acceptance | Status |
|---|---|---|---|---|
| P16-T1 | Input guardrails (injection rules/classifier, PII masking, abuse limits) | `GUARDRAILS.md` | Clear block-or-warn policy | Pending |
| P16-T2 | Output guardrails (secret/PII leak checks, JSON-schema validation + bounded retry) | P16-T1 | Tested with mocks | Pending |
| P16-T3 | Context budgeting (per-model windows, token counting, trimming policy) | P16-T1 | Unknown window stays unknown | Pending |
| P16-T4 | Versioned attack test suite (block rate + benign false-positive rate) | P16-T1–T3 | Measured rates reported honestly | Pending |
| P16-T5 | Dashboard blocked-requests view (events only, no prompt text) | P16-T4 | Uses `impeccable` | Pending |

### Phase 17 — Feedback loop and monitoring

| ID | Task | Depends | Acceptance | Status |
|---|---|---|---|---|
| P17-T1 | Opt-in sampling of live requests (default off) with retention & deletion | `FEEDBACK_LOOP.md` | Disclosed and deletable | Pending |
| P17-T2 | Sample scoring (verifiers or labeled judge + spot checks) | P17-T1 | Agreement reported | Pending |
| P17-T3 | Drift monitoring dashboard view (input, confidence, quality shift) | P17-T2 | Uses `impeccable` | Pending |
| P17-T4 | Scripted retrain pipeline + frozen-test & shadow-mode promotion rule | P17-T2 | Previous version kept for rollback | Pending |
| P17-T5 | Router model-version registry (version, data hash, metrics, date, status) | P17-T4 | Auditable promotion history | Pending |

### Phase 18 — Multi-user deployment (requires written approval of ADR-0002)

| ID | Task | Depends | Acceptance | Status |
|---|---|---|---|---|
| P18-T1 | Users, hashed API keys, per-user rate limits, encrypted provider keys | Owner approves `ADR-0002` | Zero plaintext keys | Pending (blocked on `ADR-0002`) |
| P18-T2 | Data protection (retention, deletion endpoint, privacy notice, no prompt storage) | P18-T1 | Deletion verified by tests | Pending |
| P18-T3 | Production config (env settings, auth-gated non-loopback bind, headers, CORS, probes) | P18-T1 | Redacted structured logs | Pending |
| P18-T4 | Free-tier host deployment + repeatable command + DB backup + rollback note | Owner chooses host | Repeatable deploy documented | Pending |
| P18-T5 | Abuse & cost controls (spending cap = 0 default, size limits, incident runbook) | P18-T3 | Documented & tested | Pending |
| P18-T6 | Public README, architecture diagram, <3 min demo script, real-data screenshots | P18-T4 | Portfolio release ready | Pending |

---

## Milestone view (no false precision)

| Milestone | Estimate from start of that phase | Evidence required |
|---|---|---|
| Docs approved | Owner calendar | Session-log approval |
| Local health API | 1–2 days | Passing tests |
| Local inference path | 2–4 days | Mock + optional Ollama smoke |
| Hosted adapters | 3–6 days | Mocks; no secrets in repo |
| Catalog + routing | 5–9 days | Deterministic failover tests |
| Compatible chat API | 2–4 days | Contract tests |
| Dashboard MVP | 4–7 days | UI tests + empty/error states |
| Hardening + release | 4–8 days | Security notes + CI |

Phases may overlap slightly (for example dashboard skeleton after health exists) only if it does not skip tests or docs.

---

## Current phase and next task

- **Now:** Offline Phase 13 complete and approved; pre-scaling safeguards implemented (Docker sandboxed code verifier, Qwen3.5 thinking-mode parity policy, contamination note, 20-item extraction manual review sample, `Settings` `.env` compatibility fix).
- **Next task:** Wait for owner to confirm `uv run python -m scripts.smoke_hosted` passes and review the 20 extraction items, then read real quotas, propose prompt-set size for approval, and proceed to `P13-T3` / hosted collection.
