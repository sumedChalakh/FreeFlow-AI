# Provider integrations

**Last updated:** 2026-12-16T18:33:42+05:30  
**Status:** Provider adapter interface (`backend/providers/base.py`), auth strategies (`backend/providers/auth.py`), generic `OpenAICompatibleAdapter` (`backend/providers/openai_compatible.py`, optional `openai_compat` registration via `FREEFLOW_OPENAI_COMPAT_BASE_URL`), `ProviderFactory`, local `ollama`, `mock`, and 9 hosted adapters implemented and verified with hermetic mocks / local fake HTTP server. Hosted adapters remain **mock-tested, not live-verified** until `P11-T2` manual smoke tests.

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
| `groq` | `https://api.groq.com/openai/v1` (`/models`, `/chat/completions`) | Bearer (`FREEFLOW_GROQ_API_KEY`, `GROQ_API_KEY`) | **Mock-tested, not live-verified** |
| `mistral` | `https://api.mistral.ai/v1` (`/models`, `/chat/completions`) | Bearer (`FREEFLOW_MISTRAL_API_KEY`, `MISTRAL_API_KEY`) | **Mock-tested, not live-verified** |
| `anthropic` | `https://api.anthropic.com/v1` (native Messages API `/messages`, `/models`) | Header `x-api-key` (`FREEFLOW_ANTHROPIC_API_KEY`, `ANTHROPIC_API_KEY`) | **Mock-tested, not live-verified** |
| `gemini` | `https://generativelanguage.googleapis.com/v1beta` (native `:generateContent`, `/models`) | Header `x-goog-api-key` (`FREEFLOW_GEMINI_API_KEY`, `FREEFLOW_GOOGLE_API_KEY`, `GEMINI_API_KEY`, `GOOGLE_API_KEY`) | **Mock-tested, not live-verified** |
| `deepseek` | `https://api.deepseek.com` (`/models`, `/chat/completions`) | Bearer (`FREEFLOW_DEEPSEEK_API_KEY`, `DEEPSEEK_API_KEY`) | **Mock-tested, not live-verified** |
| `openrouter` | `https://openrouter.ai/api/v1` (`/models`, `/chat/completions`) | Bearer (`FREEFLOW_OPENROUTER_API_KEY`, `OPENROUTER_API_KEY`) | **Mock-tested, not live-verified** |
| `together` | `https://api.together.ai/v1` (`/models`, `/chat/completions`) | Bearer (`FREEFLOW_TOGETHER_API_KEY`, `TOGETHER_API_KEY`) | **Mock-tested, not live-verified** |
| `perplexity` | `https://api.perplexity.ai` (`/v1/agent`, curated catalog) | Bearer (`FREEFLOW_PERPLEXITY_API_KEY`, `PERPLEXITY_API_KEY`) | **Mock-tested, not live-verified** |

> **OQ-004 pending:** Selection of the two primary free-tier hosted providers (`[provider A]` and `[provider B]`) for official-docs limit verification and manual smoke testing (`P11-T2`) awaits owner input. Until smoke-tested, all hosted adapters remain **mock-tested, not live-verified**. Do not freeze model lists or free-tier limits here; record official doc URLs and access dates when verified in `P11-T2`.

---

## Authentication and secrets

- User-supplied keys only.
- Stored via the secure strategy in `DATA_MODEL.md` / `SECURITY_AND_PRIVACY.md`.
- Test-connection errors: “authentication failed,” not the raw upstream body if it might echo the key.

---

## Streaming and tools

Document per adapter after reading official docs:

- Streaming encoding.
- Tool-call JSON shape.
- Vision part encoding.

Until verified, the gateway reports unsupported.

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
