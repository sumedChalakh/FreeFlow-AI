# ADR-0002 — Public multi-user deployment

**Status:** Draft (awaiting owner review and written approval before Phase 18)  
**Date:** 2026-12-16  
**Last updated:** 2026-12-16T18:20:54+05:30  
**Deciders:** Project owner (Sumed); drafted in `P11-T0`  
**Related:** [`ADR-0001-local-first-architecture.md`](ADR-0001-local-first-architecture.md), [`../SECURITY_AND_PRIVACY.md`](../SECURITY_AND_PRIVACY.md)

---

## Context

FreeFlow AI was built under [`ADR-0001`](ADR-0001-local-first-architecture.md) as a single-operator, loopback-bound local gateway (`127.0.0.1`). To let real users access the gateway and learned router publicly in Phase 18 without paid cloud infrastructure, the threat model must expand from a single trusted workstation user to untrusted internet clients and multi-tenant isolation.

Per owner direction (`2026-12-16`), hosting selection is deferred until Phase 18, and **no public service, user account system, telemetry, or recurring-cost infrastructure may be enabled until this ADR is approved in writing**.

---

## Proposed Decision (Phase 18 Target)

When Phase 18 is approved, public multi-user deployment will enforce the following controls:

### 1. Authentication & Hashed Per-User API Keys
- Users authenticate with per-user FreeFlow API keys (Bearer tokens).
- User API keys are generated with cryptographically secure randomness, displayed **once** at creation, and stored **hashed at rest** (e.g., `SHA-256` / HMAC or Argon2id with non-secret lookup prefix for O(1) indexed lookup + constant-time digest comparison).
- Raw user API keys are never logged, persisted in plaintext, or retrievable after creation.

### 2. Per-User Provider Keys (Encrypted at Rest)
- Unlike local single-user mode (where `keyring` on Windows is approved as off-by-default and env-only is used today, per `OQ-005`), a multi-user host cannot rely on OS desktop keychains or global env keys for tenant traffic.
- Users supply their own upstream provider keys (`BYOK`). FreeFlow AI never shares one user's provider keys with another user and never rotates accounts to bypass quotas.
- Per-user provider keys are encrypted at rest using authenticated encryption (`AEAD`, e.g. `AES-256-GCM` / `Fernet`) with a server-side key-encryption key (`KEK`) injected via host environment secrets, with key versioning to support rotation.
- `GET` endpoints return redacted status (`has_credential`, optional masked suffix) only—never plaintext keys.

### 3. Per-User Rate Limits & Abuse Controls
- Per-user sliding-window / token-bucket rate limits on `/v1/chat/completions` and management routes.
- Strict request payload size limits, message count bounds, and context-window budgets (Phase 16).
- Global spending cap set to `0` by default (owner uses local models and free-tier user-supplied keys).
- Non-loopback binding (`0.0.0.0`) allowed **only** when authentication is enabled, alongside TLS termination at the host/proxy, strict CORS allowlists, and security headers.

### 4. Data Retention, Prompt Privacy & Deletion on Request
- **No prompt or completion storage by default:** request bodies and model outputs are processed in memory and discarded after response/streaming finishes.
- Operational telemetry (`request_events`) stores metadata only (timestamps, user ID, chosen model, routing strategy, confidence, token counts when known, latency, outcome category, simulated cost)—never prompt or response text.
- Any future feedback-loop sampling (Phase 17) must be explicitly **opt-in**, disclosed in the privacy notice, and stored separately with bounded retention.
- **Deletion on request:** authenticated deletion endpoints allow any user to permanently delete their stored provider keys, opt-in samples (if any), metadata events, and account record on demand, plus documented retention caps for automated pruning.

### 5. Hosting Target (Deferred)
- Target host: free-tier host only (no paid infrastructure). Exact provider selection is deferred until Phase 18 (`P18-T4`), with SQLite backup/restore and rollback procedures documented before go-live.

---

## Alternatives Considered

| Alternative | Reason not chosen |
|---|---|
| Single shared `FREEFLOW_API_TOKEN` in public deployment | No tenant isolation, no per-user key isolation or revocation |
| Storing user provider keys in plaintext SQLite | Unacceptable blast radius if database or backups leak |
| Storing prompts by default for analytics | Violates privacy-first principle and increases breach liability |
| Immediate public deployment before Phase 16–17 | Missing guardrails, rate limits, and metadata accounting |

---

## Consequences

- **Security:** Clear separation between local single-user credential storage (`OQ-005`: env-only / optional `keyring`) and multi-user server storage (AEAD-encrypted DB rows + hashed user API keys).
- **Operational:** Requires secret key management (`KEK`) on the free-tier host and documented database backup/restore.
- **Gate:** Phase 18 (`P18-T1`–`P18-T6`) remains blocked until the owner reviews and approves this ADR in writing and selects a free-tier host.
