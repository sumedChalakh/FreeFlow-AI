# Risks and open questions

**Last updated:** 2026-12-16T18:20:54+05:30  
**Status:** Active tracker. Updated with `2026-12-16` owner decisions (`OQ-005`, `OQ-009`, deployment ADR-0002) and verified repository state (`OQ-002`, `OQ-003`, `OQ-006`, `OQ-008`, `OQ-010`).

Probability/impact: L/M/H.

---

## Open questions (need owner input)

| ID | Question | Why it matters | Suggested default | Status |
|---|---|---|---|---|
| OQ-001 | What license, if any, should the project use? | Publishing, portfolio, contribution | Owner (`2026-12-16`): **MIT License** (`LICENSE`, copyright `Sumed Chalakh`) | **Decided** |
| OQ-002 | Initialize Git now, and which remote (GitHub, other, none)? | History, CI, backup | Git initialized on `main`, remote `origin` configured | **Resolved** |
| OQ-003 | Confirm frontend stack and backend (Python 3.12 + FastAPI)? | Phase 1/7 | Python 3.12 + FastAPI + zero-CDN HTML/CSS/JS dashboard (`backend/dashboard/`) | **Resolved** |
| OQ-004 | Which two hosted providers first, given current official docs and the owner's credentials? | `P11-T2` live verification & smoke test | Owner (`2026-12-16`): **Gemini** and **Groq** as primary two; **OpenRouter** optional third (~50 free req/day). Other 7 hosted adapters marked `mock-tested, not live-verified` | **Decided** (smoke test in `P11-T2`) |
| OQ-005 | Windows credential storage: `keyring` / Credential Manager vs DPAPI-encrypted SQLite vs delay credential persistence? | `P11-T4` security | Owner (`2026-12-16`): approve `keyring` on Windows, **off by default**; env-only for now; multi-user keys in `ADR-0002` | **Decided** |
| OQ-006 | Is `GET /health` unauthenticated? | Local scanners vs information leak | Unauthenticated minimal JSON only | **Resolved** |
| OQ-007 | Idempotency keys for `POST /v1/chat/completions`? | Duplicate provider cost | No idempotency in current slice | **Open** (low priority) |
| OQ-008 | Python installer: `pip`+`venv` vs `uv`? | Setup docs | `uv` + `pyproject.toml` + `uv.lock` | **Resolved** |
| OQ-009 | Keep the product identifier `FreeFlow AI` / `freeflow-ai`? | Naming | Owner (`2026-12-16`): approved **FreeFlow AI**; keep package identifiers unchanged | **Decided** |
| OQ-010 | Allow GitHub Actions on a public repo in Phase 1? | Secrets in CI, cost | `.github/workflows/ci.yml` active (hermetic mocks only, no secrets) | **Resolved** |
| OQ-011 | Public multi-user deployment design and free-tier host? | Phase 18 (`ADR-0002`) | `ADR-0002` drafted (`2026-12-16`); host deferred until Phase 18; no public hosting until approved in writing | **Drafted / Deferred** |

Agents must stop and ask rather than silently deciding `ADR-0002` approval or any paid-cloud question.

---

## Risks

| ID | Description | P | I | Mitigation | Owner | Status |
|---|---|---|---|---|---|---|
| R-001 | Provider free tiers and model IDs change | H | M | Verify official docs at implementation; date-stamp labels; never promise unlimited tokens | Engineering | Open |
| R-002 | Catalog metadata incomplete or wrong | H | M | Unknown/stale flags; eligibility ≠ catalog | Engineering | Open |
| R-003 | Credential storage weaker than assumed on Windows | M | H | Feature-flag save; security review before enable | Owner + engineering | Open |
| R-004 | Cross-provider chat API incompatibility | H | M | Subset contract; per-adapter limitation docs; tests | Engineering | Open |
| R-005 | Local hardware too slow/small for local models | M | M | Honest diagnostics; hybrid hosted path | User | Open |
| R-006 | Future Android access conflicts with loopback-only bind | M | M | Explicit later pairing design; do not open 0.0.0.0 casually | Owner | Later |
| R-007 | Scope creep (agents, image gen, cloud) | M | M | MVP non-goals; approval for expansions | Owner | Open |
| R-008 | No Git history yet; easy to lose work | M | M | Git initialized on `main` with remote `origin` | Owner | Resolved |
| R-009 | Accidental secret commit once Git exists | M | H | `.gitignore`; never put keys in docs; hook later optional | Engineering | Open |
| R-010 | Official Ollama/provider URLs in docs go stale | M | L | Re-verify at coding time | Engineering | Open |

---

## Assumptions (explicit)

- A-001: MVP stays local-first (ADR-0001).
- A-002: First UI is the web dashboard, not Android.
- A-003: User supplies all hosted credentials.
- A-004: Text chat is the first capability slice.
- A-005: Mock provider is the source of truth for routine tests.
