# Data model

**Last updated:** 2026-12-16T19:23:00+05:30  
**Status:** SQLite schema v2 (`request_events`) and versioned simulated pricing (`config/prices.json`, `backend/db/pricing.py`) implemented and verified. Phase 13+ tables remain planned.  
**Storage engine:** Standard-library SQLite (`sqlite3`) in WAL mode (`PRAGMA journal_mode = WAL`).

Do not store raw API keys in ordinary tables as plaintext. If a secure store is not implemented, keep credential writes disabled.

Do not persist prompt or response bodies by default.

---

## Implemented Schema (v1–v2)

FreeFlow AI uses SQLite with `PRAGMA user_version` migrations managed by `backend/db/schema.py` and `backend/db/connection.py`.

### Performance and Safety Pragmas
- `PRAGMA journal_mode = WAL;` (Write-Ahead Logging for concurrent read/write throughput).
- `PRAGMA synchronous = NORMAL;`
- `PRAGMA foreign_keys = ON;`
- `PRAGMA busy_timeout = 5000;` (5-second lock wait timeout).
- Thread synchronization via `threading.Lock` across worker thread dispatches (`asyncio.to_thread`).

### Tables in Migration v1

#### 1. `providers`
Stores non-secret provider configuration. API keys and bearer tokens are never persisted here.
```sql
CREATE TABLE IF NOT EXISTS providers (
    id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    base_url TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    credential_ref TEXT,
    extra_config_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
```

#### 2. `catalog_models`
Stores normalized discovered models per provider. Discovered models start with `is_stale = 0`. Upon restart, all restored models start with `is_stale = 1` until fresh discovery runs.
```sql
CREATE TABLE IF NOT EXISTS catalog_models (
    composite_id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL REFERENCES providers(id) ON DELETE CASCADE,
    model_id TEXT NOT NULL,
    display_name TEXT NOT NULL,
    is_local INTEGER NOT NULL DEFAULT 0,
    supports_streaming INTEGER NOT NULL DEFAULT 0,
    supports_tools INTEGER NOT NULL DEFAULT 0,
    supports_vision INTEGER NOT NULL DEFAULT 0,
    context_window INTEGER,
    is_stale INTEGER NOT NULL DEFAULT 0,
    last_seen_at REAL,
    last_checked_at REAL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_catalog_models_provider ON catalog_models(provider_id);
CREATE INDEX IF NOT EXISTS idx_catalog_models_model_id ON catalog_models(model_id);
CREATE INDEX IF NOT EXISTS idx_catalog_models_stale ON catalog_models(is_stale);
```

#### 3. `routing_profiles`
Persists user-customized routing profiles so customized candidate lists, retries, and timeouts survive server restarts.
```sql
CREATE TABLE IF NOT EXISTS routing_profiles (
    name TEXT PRIMARY KEY,
    description TEXT,
    candidates_json TEXT NOT NULL,
    max_retries INTEGER NOT NULL DEFAULT 2,
    timeout_seconds REAL,
    required_capabilities_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
```

#### 4. `request_events` (Migration v2, `P12-T1`)
Operational request metadata and simulated cost only. **Never stores prompt, message, or response text.**
```sql
CREATE TABLE IF NOT EXISTS request_events (
    id TEXT PRIMARY KEY,
    timestamp TEXT NOT NULL,
    request_id TEXT,
    chosen_model TEXT,
    chosen_provider TEXT,
    candidate_list_json TEXT NOT NULL,
    routing_strategy TEXT NOT NULL,
    latency_ms REAL NOT NULL,
    input_tokens INTEGER,
    output_tokens INTEGER,
    outcome_category TEXT NOT NULL,
    retry_count INTEGER NOT NULL DEFAULT 0,
    simulated_cost_usd REAL
);
CREATE INDEX IF NOT EXISTS idx_request_events_timestamp ON request_events(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_request_events_outcome ON request_events(outcome_category);
CREATE INDEX IF NOT EXISTS idx_request_events_model ON request_events(chosen_model);
```
Notes:
- `input_tokens`, `output_tokens`, and `simulated_cost_usd` store SQL `NULL` (`None` in Python) when unknown, never `0`.
- `simulated_cost_usd` is populated via `backend/db/pricing.py` from `config/prices.json` (`P12-T2`): simulated cost at published prices (`(input_tokens * input_per_1m_usd + output_tokens * output_per_1m_usd) / 1_000_000`), keeping official `source_url` and `accessed_at` metadata per model. Unlisted hosted models or unknown token counts stay `NULL`.
- **Local-model cost rule:** Verified local inference runtimes listed under `local_zero_api_cost_providers` in `config/prices.json` (currently `ollama`) incur **$0.00 hosted API token cost** (`simulated_cost_usd = 0.0`) whenever `input_tokens` and `output_tokens` are both known, and remain `NULL` if token counts are unknown. Local hardware and electricity are excluded. In all cost comparisons and dashboard/evaluation summaries, local calls (`$0.00` API cost) **must** be reported separately from hosted simulated API token cost rather than conflating free local compute with paid/unknown API tiers.

---

## Entity relationship (logical)

```mermaid
erDiagram
  providers ||--o{ provider_models : lists
  models ||--o{ provider_models : deployed_as
  providers ||--o{ routing_rules : may_target
  routing_profiles ||--o{ routing_rules : contains
  providers ||--o{ provider_health_events : health
  providers ||--o{ request_events : selected
  app_settings ||--|| app_settings : singleton
```

Credential material lives in a **credential store**, referenced by `credential_ref`, not in `providers.api_key`.

---

## Planned Tables (Phase 13+ and earlier logical design)

The tables below are **not yet implemented** in `backend/db/schema.py` (schema v2). `request_events` is implemented in `backend/db/schema.py` (v2) and `backend/db/repositories.py` (`RequestEventRepository`).

### `provider_credentials` (logical / `P11-T4`)

**Not a plaintext table.** Implemented in `backend/providers/credentials.py` (`EnvOnlyCredentialStore` active by default when `FREEFLOW_ENABLE_CREDENTIAL_STORE=false`; `KeyringCredentialStore` via OS Credential Manager when explicitly flagged on). Credential write HTTP APIs stay disabled. For future public multi-user deployment, per-user AEAD-encrypted keys are governed by `ADR-0002`.

Never log `credential_ref` resolution output.

### `models`

Canonical model identity independent of a vendor deployment.

| Column | Type | Constraints | Notes |
|---|---|---|---|
| id | TEXT | PK | UUID or stable slug |
| canonical_name | TEXT | NOT NULL | Display/catalog name |
| family | TEXT | | Optional grouping |
| notes | TEXT | | |

Index: unique `canonical_name` if we treat names as unique; if not, no unique constraint — TBD during catalog implementation.

### `provider_models`

A deployable target: this provider’s ID for a model.

| Column | Type | Constraints | Notes |
|---|---|---|---|
| id | TEXT | PK | |
| provider_id | TEXT | FK providers NOT NULL | |
| model_id | TEXT | FK models | Nullable if unknown canonical |
| provider_model_id | TEXT | NOT NULL | Vendor model string |
| source | TEXT | NOT NULL | `discovered`, `local_inventory`, `manual` |
| is_local | INTEGER | NOT NULL DEFAULT 0 | Local inventory vs hosted |
| supports_text | INTEGER | | NULL = unknown |
| supports_vision | INTEGER | | NULL = unknown |
| supports_tools | INTEGER | | NULL = unknown |
| supports_streaming | INTEGER | | NULL = unknown |
| context_tokens | INTEGER | | NULL = unknown |
| max_output_tokens | INTEGER | | NULL = unknown |
| pricing_json | TEXT | | Verified metadata only |
| free_tier_label | TEXT | | Never “unlimited” unless verified |
| free_tier_verified_at | TEXT | | |
| last_seen_at | TEXT | | |
| last_checked_at | TEXT | | |
| stale | INTEGER | NOT NULL DEFAULT 0 | |
| enabled | INTEGER | NOT NULL DEFAULT 1 | |
| extra_json | TEXT | | |

Indexes: unique `(provider_id, provider_model_id)`; `idx_provider_models_local` on `is_local`; `idx_provider_models_stale` on `stale`.

### `routing_profiles`

| Column | Type | Constraints | Notes |
|---|---|---|---|
| id | TEXT | PK | |
| name | TEXT | NOT NULL UNIQUE | e.g. `coding`, `general_chat`, `reasoning` |
| task_kind | TEXT | NOT NULL | Enum string |
| allow_fallback | INTEGER | NOT NULL DEFAULT 1 | |
| max_attempts | INTEGER | NOT NULL | Bounded, e.g. 1–5 |
| created_at | TEXT | NOT NULL | |
| updated_at | TEXT | NOT NULL | |

### `routing_rules`

Ordered candidates inside a profile.

| Column | Type | Constraints | Notes |
|---|---|---|---|
| id | TEXT | PK | |
| profile_id | TEXT | FK NOT NULL | |
| priority | INTEGER | NOT NULL | Lower = higher priority |
| provider_id | TEXT | FK | Optional constraint |
| provider_model_id | TEXT | | Optional exact model |
| constraints_json | TEXT | | Capability/cost hints |

Unique `(profile_id, priority)`.

### `request_events` (earlier logical draft — superseded by Implemented Schema v2 above)

Operational metadata only (`request_events` is implemented in SQLite v2 as defined above; `failover_occurred` and `decision_json` columns remain reserved for Phase 14 router decision metadata).

| Column | Type | Constraints | Notes |
|---|---|---|---|
| id | TEXT | PK | Request ID |
| created_at | TEXT | NOT NULL | |
| requested_model | TEXT | | |
| profile_id | TEXT | | |
| selected_provider_id | TEXT | | |
| selected_provider_model_id | TEXT | | |
| attempt_count | INTEGER | NOT NULL | |
| status | TEXT | NOT NULL | `success`, `client_error`, `provider_error`, `cancelled` |
| error_category | TEXT | | Normalized |
| failover_occurred | INTEGER | NOT NULL DEFAULT 0 | |
| failover_reason | TEXT | | |
| latency_ms | INTEGER | | |
| input_tokens | INTEGER | | NULL if provider omitted |
| output_tokens | INTEGER | | NULL if omitted |
| usage_unknown | INTEGER | NOT NULL DEFAULT 0 | 1 if tokens not supplied |
| decision_json | TEXT | | Rejection reasons; **no prompt content** |

Indexes: `idx_request_events_created` on `created_at`; `idx_request_events_status` on `status`.

**Retention (proposed):** keep 30 days or 10,000 rows, whichever policy is implemented first; document the chosen policy in settings. Deletion is a settings/diagnostics action.

### `provider_health_events`

| Column | Type | Constraints | Notes |
|---|---|---|---|
| id | TEXT | PK | |
| provider_id | TEXT | FK NOT NULL | |
| created_at | TEXT | NOT NULL | |
| ok | INTEGER | NOT NULL | |
| error_category | TEXT | | |
| latency_ms | INTEGER | | |
| cooldown_until | TEXT | | |

Index: `(provider_id, created_at)`.

### `app_settings`

| Column | Type | Constraints | Notes |
|---|---|---|---|
| key | TEXT | PK | |
| value_json | TEXT | NOT NULL | |
| updated_at | TEXT | NOT NULL | |

Examples: bind host/port, log level, retention days, default profile id. No secrets.

---

## Migration policy

- Schema changes go through versioned migrations (tool chosen in Phase 1).
- Never destructive-reset the DB in a default command.
- Backup guidance in `DEPLOYMENT.md` before reset tools exist.
- Tests use isolated temporary database files.

---

## Retention and privacy

| Data | Default |
|---|---|
| Prompts / completions | Not stored |
| API keys | Secure store only |
| Request events | Metadata; proposed time/count cap |
| Catalog cache | Until refresh replaces it; mark stale on failure |

Future prompt capture (FR-030) requires privacy review, opt-in, off by default, and deletion UI.
