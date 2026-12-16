# Architecture

**Last updated:** 2026-12-16T18:20:54+05:30  
**Status:** Local-first MVP implemented and verified (`backend/`); Router Track extensions (Phases 11–18) planned.  
**Related ADRs:** [`decisions/ADR-0001-local-first-architecture.md`](decisions/ADR-0001-local-first-architecture.md), [`decisions/ADR-0002-public-multi-user-deployment.md`](decisions/ADR-0002-public-multi-user-deployment.md) (draft)

---

## System context

```mermaid
flowchart LR
  user[User]
  ide[Compatible IDE or HTTP client]
  dash[Web dashboard]
  gw[FreeFlow AI gateway]
  sqlite[(SQLite metadata)]
  creds[OS or encrypted credential store]
  ollama[Local inference e.g. Ollama]
  hosted[Hosted provider APIs]

  user --> dash
  user --> ide
  dash --> gw
  ide --> gw
  gw --> sqlite
  gw --> creds
  gw --> ollama
  gw --> hosted
```

The gateway and dashboard run on the user's computer for the MVP. There is no FreeFlow cloud account.

---

## Component diagram (implemented + planned)

```mermaid
flowchart TB
  subgraph process [Gateway process]
    api[HTTP API /v1 & /api]
    auth[Local Bearer auth]
    catalog[Model catalog]
    routing[Routing engine]
    adapters[Provider adapters & factory]
    dash[Web dashboard /dashboard]
    log[Structured redacted logs]
  end
  api --> auth
  auth --> catalog
  auth --> routing
  routing --> adapters
  catalog --> adapters
  adapters --> log
  catalog --> sqlite[(SQLite WAL)]
  routing -.->|Planned Phase 12| events[(request_events)]
```

---

## Component responsibilities

| Component | Responsibility | Non-responsibility |
|---|---|---|
| HTTP API | OpenAI-compatible subset + management APIs | Provider-specific HTTP details |
| Local auth | Validate local API token | User accounts / OAuth IdP |
| Model catalog | Persist discovered metadata, freshness, capabilities | Declaring eligibility without config/health |
| Routing engine | Select deployment, failover, record decisions | Talking to vendor SDKs directly |
| Provider adapters | Auth headers, request mapping, streaming quirks, error mapping | Routing policy |
| Usage/events | Operational metadata | Storing prompts/responses |
| Dashboard | Configuration and observability UI | Direct provider calls |
| SQLite | Settings, catalog cache, events | API keys as plaintext |
| Credential store | Secrets | Catalog rows |

---

## Request lifecycle (chat completion, planned)

1. Client sends `POST /v1/chat/completions` to loopback with local token.
2. Auth middleware validates the token.
3. Request shape is validated (schema, size limits once implemented).
4. Router resolves explicit `model` or `auto` + routing profile.
5. Capability filters remove incompatible deployments (vision, tools, context).
6. Configured, enabled, healthy, eligible deployments remain.
7. User priority and constraints pick a candidate.
8. Adapter sends the provider request. Secrets stay in the credential store.
9. Response and usage are normalized. Missing usage is **unknown**, not zero.
10. On retryable failure, check budget and maybe fail over **only if no response body has been streamed**.
11. Event row is written (no prompt text). Client receives normalized success or error.

---

## Provider adapter boundary

Core routing depends on a small protocol (names pending implementation):

- `id` / `display_name`
- `list_models()` / `refresh_catalog()` where officially supported
- `test_connection()`
- `complete_chat(request)` (non-streaming first)
- `capabilities` and error normalization helpers

Adding a provider should mean a new adapter module plus registration, not edits to routing conditionals for each vendor. See [`PROVIDER_INTEGRATIONS.md`](PROVIDER_INTEGRATIONS.md).

---

## Catalog and routing relationship

- **Catalog presence:** metadata we have seen.
- **User configuration:** credentials and enablement.
- **Capability:** what the deployment can do, if known.
- **Eligibility:** configured + enabled + capable + currently healthy enough for policy.

Routing uses eligibility, not catalog presence alone.

---

## Persistence approach

MVP: **SQLite** file on disk for:

- providers (non-secret config)
- models / provider_models
- routing profiles and rules
- request_events and provider_health_events
- app_settings

Secrets: **not** in ordinary plaintext columns. Proposed Windows approach is OS credential storage or authenticated encryption with a key held by the OS. Until that is implemented, credential write APIs stay disabled. See [`DATA_MODEL.md`](DATA_MODEL.md) and OQ-005.

Default: do not persist prompts or completions.

---

## Security boundaries

| Boundary | Rule |
|---|---|
| Network | Bind `127.0.0.1` by default |
| Browser dashboard | Same-origin local UI; CORS/CSRF reviewed in Phase 8 |
| Providers | Egress only to user-configured endpoints |
| Logs | Redact tokens, keys, Authorization headers, prompt bodies |
| Multi-user OS accounts | MVP assumes a single trusted local user |

Details: [`SECURITY_AND_PRIVACY.md`](SECURITY_AND_PRIVACY.md).

---

## Failure behavior

- Invalid client request: 4xx, no provider fan-out.
- Auth/permission from provider: do not retry endlessly; do not fail over as if it were an outage unless policy explicitly allows another credentialed provider.
- Rate limit: honor `Retry-After` when reasonable; else fail over if eligible.
- Timeout / 5xx: bounded retry with backoff and jitter.
- Context overflow: compatibility error, not generic retry.
- All candidates fail: normalized error plus attempt records.
- Catalog refresh fail: keep last cache, mark stale.
- Streaming disconnect after tokens: do not blindly switch providers (duplicates).

---

## Local versus hosted deployment

| Mode | What runs where |
|---|---|
| Local-only | Gateway + Ollama (or similar) on the machine; no hosted keys required |
| Hybrid (default intended) | Gateway local; some adapters call hosted APIs with user keys |
| Hosted FreeFlow service | **Out of MVP.** Requires separate security/cost review |

---

## Implemented technology

| Layer | Implemented stack | Notes |
|---|---|---|
| Backend | Python 3.12+, FastAPI, Uvicorn | OpenAI-compatible JSON API and async HTTP |
| Validation | Pydantic v2 + `pydantic-settings` | Shared schemas, `FREEFLOW_` env settings |
| DB | Standard-library `sqlite3` (WAL mode, `PRAGMA user_version`) | Local-first, transactional refresh, degraded in-memory fallback |
| HTTP client | `httpx` (`AsyncClient`) | Timeouts and hermetic `MockTransport` tests |
| Frontend | Zero-CDN HTML/CSS/JS served from `backend/dashboard/` | Volatile in-memory token auth |
| Tests & Quality | `pytest`, `ruff`, `mypy`, `uv` | 383 hermetic tests passing |
| Local inference | Ollama HTTP API (`/api/tags`, `/api/chat`) | Local-first baseline |
| Hosted inference | `OpenAICompatibleAdapter` + native Anthropic/Gemini | Mock-tested, not yet live-verified (`OQ-004`) |

Rejected for local MVP: Kubernetes, a hosted database, or a second backend language. Multi-user deployment (Phase 18) is tracked separately in draft `ADR-0002`.

---

## Tradeoffs and known limitations

- OpenAI-compatible surface will be a **subset**. Tool calling, vision, and streaming land only when adapters and tests exist.
- Cross-provider request mapping cannot be lossless; document differences per adapter.
- Catalog metadata from providers can be incomplete or stale.
- SQLite is not for multi-writer production SaaS.
- Loopback binding means other devices (including a future Android app) cannot reach the API until a later, reviewed remote-access design.
- Local model quality and latency depend on user hardware; the gateway cannot promise tokens per second.
