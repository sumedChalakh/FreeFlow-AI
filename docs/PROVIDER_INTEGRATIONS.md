# Provider integrations

**Last updated:** 2026-12-16T18:49:51+05:30  
**Status:** Provider adapter interface (`backend/providers/base.py`), auth strategies (`backend/providers/auth.py`), generic `OpenAICompatibleAdapter` (`backend/providers/openai_compatible.py`, optional `openai_compat` registration), `ProviderFactory`, local `ollama`, `mock`, and 9 hosted adapters implemented with streaming (`stream_chat` on OpenAI-compat, Ollama, Gemini, Anthropic, Mock; explicitly unsupported on Perplexity) and verified with hermetic mocks / local fake HTTP server. Under `OQ-004`, **Gemini** and **Groq** are **mock-tested, awaiting live smoke test** (and **OpenRouter** is optional); all other hosted adapters remain **mock-tested, not live-verified**.

---

## Common adapter interface

Coded in `backend/providers/base.py` (`ProviderAdapter` ABC):

- `adapter_id: str`
- `async list_models(context: ProviderContext) -> list[ProviderModel]`
- `async test_connection(context: ProviderContext) -> ConnectionHealth`
- `async complete_chat(context: ProviderContext, request: ChatCompletionRequest) -> ChatCompletionResponse`

`context` supplies `base_url`, `timeout_seconds`, `api_key` (unredacted in-memory context only; never logged), and `extra_headers`.

Adapters must:

- Apply timeouts.
- Map usage when present; otherwise store `usage=None` (unknown), not fabricated zero.
- Never log Authorization headers or full keys.
- Avoid importing routing policy.

---

## Steps to add a provider

1. Confirm official API documentation, auth, model list, chat endpoint, rate limits, and terms.
2. Record the official links in this file and an ADR if it is a first-of-class vendor.
3. Implement adapter inheriting `ProviderAdapter`.
4. Register in `backend/providers/registry.py`.
5. Add mock tests: success, timeout, invalid JSON, auth failure, unsupported capability.
6. Optional manual smoke test documented as opt-in.
7. Update catalog mapping, this doc, changelog, session log, file map.

Do not modify core routing `if provider == ...` trees for each vendor.

---

## Registered adapters

| Adapter | Scope / Base URL | Auth / Env vars | Verification status |
|---|---|---|---|
| `mock` | Hermetic test fixtures (`backend/providers/mock.py`) | `NoAuth` | **Implemented & mock-tested** (tests only) |
| `ollama` | Local runtime (`http://127.0.0.1:11434`, `/api/tags`, `/api/chat`) | `NoAuth` or optional Bearer (`FREEFLOW_OLLAMA_API_KEY`) | **Implemented & mock-tested** (local runtime supported) |
| `openai_compat` | Generic OpenAI-compatible (`backend/providers/openai_compatible.py`, opt-in via `FREEFLOW_OPENAI_COMPAT_BASE_URL`) | `NoAuth`, Bearer, or custom `FREEFLOW_OPENAI_COMPAT_AUTH_HEADER` (`FREEFLOW_OPENAI_COMPAT_API_KEY`) | **Implemented & fake-server verified** (`P11-T1`) |
| `openai` | `https://api.openai.com/v1` (`/models`, `/chat/completions`) | Bearer (`FREEFLOW_OPENAI_API_KEY`, `OPENAI_API_KEY`) | **Mock-tested, not live-verified** |
| `groq` | `https://api.groq.com/openai/v1` (`/models`, `/chat/completions`) | Bearer (`FREEFLOW_GROQ_API_KEY`, `GROQ_API_KEY`) | **Primary (`OQ-004`); docs verified `2026-12-16`, mock-tested, awaiting live smoke test** |
| `mistral` | `https://api.mistral.ai/v1` (`/models`, `/chat/completions`) | Bearer (`FREEFLOW_MISTRAL_API_KEY`, `MISTRAL_API_KEY`) | **Mock-tested, not live-verified** |
| `anthropic` | `https://api.anthropic.com/v1` (native Messages API `/messages`, `/models`) | Header `x-api-key` (`FREEFLOW_ANTHROPIC_API_KEY`, `ANTHROPIC_API_KEY`) | **Mock-tested, not live-verified** |
| `gemini` | `https://generativelanguage.googleapis.com/v1beta` (native `:generateContent` / `:streamGenerateContent?alt=sse`, `/models`) | Header `x-goog-api-key` (`FREEFLOW_GEMINI_API_KEY`, `FREEFLOW_GOOGLE_API_KEY`, `GEMINI_API_KEY`, `GOOGLE_API_KEY`) | **Primary (`OQ-004`); docs verified `2026-12-16`, mock-tested, awaiting live smoke test** |
| `deepseek` | `https://api.deepseek.com` (`/models`, `/chat/completions`) | Bearer (`FREEFLOW_DEEPSEEK_API_KEY`, `DEEPSEEK_API_KEY`) | **Mock-tested, not live-verified** |
| `openrouter` | `https://openrouter.ai/api/v1` (`/models`, `/chat/completions`) | Bearer (`FREEFLOW_OPENROUTER_API_KEY`, `OPENROUTER_API_KEY`) | **Optional 3rd (`OQ-004`); docs verified `2026-12-16`, mock-tested, awaiting live smoke test** |
| `together` | `https://api.together.ai/v1` (`/models`, `/chat/completions`) | Bearer (`FREEFLOW_TOGETHER_API_KEY`, `TOGETHER_API_KEY`) | **Mock-tested, not live-verified** |
| `perplexity` | `https://api.perplexity.ai` (`/v1/agent`, curated catalog) | Bearer (`FREEFLOW_PERPLEXITY_API_KEY`, `PERPLEXITY_API_KEY`) | **Mock-tested, not live-verified** |

---

## Primary & Optional Free-Tier Providers (`OQ-004`, Accessed `2026-12-16`)

Free-tier limits and available models change frequently. Limits are **not** hardcoded; live quotas must be checked in each provider's console, and automated tests never call real APIs.

### 1. Google Gemini (Primary #1 — Native `GeminiAdapter`)
- **Adapter:** `backend/providers/gemini.py` (`GeminiAdapter`, native `ProviderAdapter` because Gemini's REST API uses `systemInstruction`, `contents`, and `usageMetadata`).
- **Base URL & Endpoints:** `https://generativelanguage.googleapis.com/v1beta` (`GET /models`, `POST /models/{model}:generateContent`).
- **Auth:** `x-goog-api-key` header (`FREEFLOW_GEMINI_API_KEY` > `FREEFLOW_GOOGLE_API_KEY` > `GEMINI_API_KEY` > `GOOGLE_API_KEY`).
- **Official Docs (accessed `2026-12-16`):**
  - Rate limits: `https://ai.google.dev/gemini-api/docs/rate-limits`
  - Project quota dashboard: `https://aistudio.google.com/rate-limit`
- **Documented Free-Tier Notes:** Enforced per project across RPM, TPM, and RPD (resets midnight PT; `429 RESOURCE_EXHAUSTED` on limit). On Google AI Studio's free tier, prompts/outputs may be reviewed and used by Google to improve products; paid billing removes that data review.

### 2. Groq (Primary #2 — `GroqAdapter` on `OpenAICompatibleAdapter`)
- **Adapter:** `backend/providers/groq.py` (`GroqAdapter` subclassing `OpenAICompatibleAdapter`).
- **Base URL & Endpoints:** `https://api.groq.com/openai/v1` (`GET /models`, `POST /chat/completions`).
- **Auth:** `Authorization: Bearer <key>` (`FREEFLOW_GROQ_API_KEY` > `GROQ_API_KEY`).
- **Official Docs (accessed `2026-12-16`):**
  - OpenAI compatibility: `https://console.groq.com/docs/openai`
  - Rate limits: `https://console.groq.com/docs/rate-limits`
  - Organization limits console: `https://console.groq.com/settings/limits`
- **Documented Free-Tier Notes:** Enforced per organization across RPM, RPD, TPM, and TPD (with tight per-minute token ceilings on free models). Adapter parses `Retry-After` and Groq's `x-ratelimit-reset-requests` header on HTTP 429.

### 3. OpenRouter (Optional #3 — `OpenRouterAdapter` on `OpenAICompatibleAdapter`)
- **Adapter:** `backend/providers/openrouter.py` (`OpenRouterAdapter` subclassing `OpenAICompatibleAdapter`).
- **Base URL & Endpoints:** `https://openrouter.ai/api/v1` (`GET /models`, `POST /chat/completions`).
- **Auth:** `Authorization: Bearer <key>` (`FREEFLOW_OPENROUTER_API_KEY` > `OPENROUTER_API_KEY`); optional `HTTP-Referer` and `X-Title` headers.
- **Official Docs (accessed `2026-12-16`):**
  - Rate limits & `:free` tier: `https://openrouter.ai/docs/api-reference/limits`
- **Documented Free-Tier Notes:** Free models (`:free` suffix / `openrouter/free`) are capped at **20 RPM** and **50 requests/day** for standard accounts (1,000 RPD with >= \$10 lifetime credit purchase), resetting at `00:00 UTC`. Failed requests still count toward the daily cap, so OpenRouter is excluded by default in the smoke script unless `--include-openrouter` is passed.

---

## Manual Smoke Test (Owner-Run Only)

Run locally using keys from your `.env` (never prints keys, headers, or payloads—outputs only `provider: OK` or `provider: failed (<ErrorType>)`):

```powershell
# Primary providers (Gemini + Groq, model discovery check):
uv run python -m scripts.smoke_hosted

# Include optional OpenRouter (~50 free req/day) and minimal completion check:
uv run python -m scripts.smoke_hosted --include-openrouter --chat
```

---

## Authentication and secrets

- User-supplied keys only.
- Default mode is environment-only (`FREEFLOW_ENABLE_CREDENTIAL_STORE=false`). Optional OS `keyring` persistence (`backend/providers/credentials.py`, `P11-T4`) stays flagged off unless explicitly enabled (`SECURITY_AND_PRIVACY.md` / `DATA_MODEL.md`).
- Test-connection errors: “authentication failed,” not the raw upstream body if it might echo the key.

---

## Streaming and tools

- **Streaming (`P11-T3`):**
  - `OpenAICompatibleAdapter` (OpenAI, Groq, Mistral, DeepSeek, OpenRouter, Together, `openai_compat`): SSE `POST /chat/completions` (`stream=true`).
  - `OllamaAdapter`: NDJSON `POST /api/chat` (`stream=true`).
  - `GeminiAdapter`: SSE `POST /models/{model}:streamGenerateContent?alt=sse`.
  - `AnthropicAdapter`: SSE `POST /messages` (`stream=true`).
  - `PerplexityAdapter`: `supports_streaming=False` (explicitly raises `UnsupportedCapabilityError`).
- **Tools / Vision:** Documented per model capability metadata; unknown capabilities stay `False`/`None`.

---

## Error normalization

Map vendor status codes and JSON error types into the categories in `ROUTING_AND_FAILOVER.md`. Keep the original vendor code in a redacted debug field only if it cannot contain secrets.

---

## Rate limits and terms

- Respect documented rate limits.
- Surface `Retry-After` when provided.
- Do not implement key rotation pools or multi-account evasion.

---

## Test fixtures

Each adapter ships recorded **synthetic** JSON fixtures (not production transcripts). No live keys in CI.

Optional smoke: documented command that the owner may run locally; results go to the session log with redaction.
