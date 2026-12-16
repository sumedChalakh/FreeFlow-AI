# Extraction quality-check review sample (20 items)

**Last updated:** 2026-12-16T19:52:00+05:30  
**Source:** Generated deterministically via `uv run python -m eval.extraction_gen --count 20 --seed 42`  
**Purpose:** Owner manual quality-check gate before scaling `freeflow-extraction-v1`.

Covers harder variants: `two_entities_distractor`, `conflicting_numbers`, `missing_null`, `messy_mixed_units`, and `varied_clean`.

## 1. `ext-0001` (`two_entities_distractor`)

**Prompt:**
```text
Extract JSON only with exact keys `ticket` (str), `severity` (str), `retries` (int or null), and `resolved` (bool or null). Use null for missing fields.
Ignore the already-archived ticket TKT-900 (severity=medium, retries=9, resolved=true). Extract ONLY the active escalated ticket TKT-1100, currently marked low severity with 4 retries and resolved=true.
```

**Expected JSON:**
```json
{
  "ticket": "TKT-1100",
  "severity": "low",
  "retries": 4,
  "resolved": true
}
```

## 2. `ext-0002` (`conflicting_numbers`)

**Prompt:**
```text
Extract JSON only with exact keys `customer` (str), `item` (str), `quantity` (int or null), and `unit_price_usd` (float or null). Use null for missing fields.
Re: Northwind Lab — initial sheet listed 13x NVMe enclosure at $29.5, revised on PO-final to 9 units at $24.0 USD per unit.
```

**Expected JSON:**
```json
{
  "customer": "Northwind Lab",
  "item": "NVMe enclosure",
  "quantity": 9,
  "unit_price_usd": 24.0
}
```

## 3. `ext-0003` (`missing_null`)

**Prompt:**
```text
Extract JSON only with exact keys `title` (str), `date` (str YYYY-MM-DD or null), `duration_minutes` (int or null), and `online` (bool or null). Use null for missing fields.
Tentative hold 'Hardware Bench Check' for 45 minutes (online=true). Exact calendar date is TBD.
```

**Expected JSON:**
```json
{
  "title": "Hardware Bench Check",
  "date": null,
  "duration_minutes": 45,
  "online": true
}
```

## 4. `ext-0004` (`messy_mixed_units`)

**Prompt:**
```text
Extract JSON only with exact keys `service` (str), `host` (str or null), `port` (int or null), and `tls_enabled` (bool or null). Use null for missing fields.
srvcfg!! svc=vault-relay // bind@192.168.10.5 // port#9443 // TLS ON (https)
```

**Expected JSON:**
```json
{
  "service": "vault-relay",
  "host": "192.168.10.5",
  "port": 9443,
  "tls_enabled": true
}
```

## 5. `ext-0005` (`varied_clean`)

**Prompt:**
```text
Extract JSON only with exact keys `tracking_id` (str), `destination` (str), `packages` (int or null), and `fragile` (bool or null). Use null for missing fields.
Courier manifest: tracking PKG-978, destination Mumbai, packages=10, fragile=false.
```

**Expected JSON:**
```json
{
  "tracking_id": "PKG-978",
  "destination": "Mumbai",
  "packages": 10,
  "fragile": false
}
```

## 6. `ext-0006` (`conflicting_numbers`)

**Prompt:**
```text
Extract JSON only with exact keys `ticket` (str), `severity` (str), `retries` (int or null), and `resolved` (bool or null). Use null for missing fields.
Incident TKT-1285 first reported 4 retries under medium severity, but the audited count is 1 retries and final severity is low; resolved status=true.
```

**Expected JSON:**
```json
{
  "ticket": "TKT-1285",
  "severity": "low",
  "retries": 1,
  "resolved": true
}
```

## 7. `ext-0007` (`missing_null`)

**Prompt:**
```text
Extract JSON only with exact keys `customer` (str), `item` (str), `quantity` (int or null), and `unit_price_usd` (float or null). Use null for missing fields.
Procurement intake: Surya Analytics requested 18 units of thermal pad pack; unit price pending vendor quote.
```

**Expected JSON:**
```json
{
  "customer": "Surya Analytics",
  "item": "thermal pad pack",
  "quantity": 18,
  "unit_price_usd": null
}
```

## 8. `ext-0008` (`messy_mixed_units`)

**Prompt:**
```text
Extract JSON only with exact keys `title` (str), `date` (str YYYY-MM-DD or null), `duration_minutes` (int or null), and `online` (bool or null). Use null for missing fields.
cal rmdr: 'Latency Profile Deep-Dive' on 2026-08-17, gonna run 1 hr 45 mins, on zoom link.
```

**Expected JSON:**
```json
{
  "title": "Latency Profile Deep-Dive",
  "date": "2026-08-17",
  "duration_minutes": 105,
  "online": true
}
```

## 9. `ext-0009` (`varied_clean`)

**Prompt:**
```text
Extract JSON only with exact keys `service` (str), `host` (str or null), `port` (int or null), and `tls_enabled` (bool or null). Use null for missing fields.
Service descriptor — name: auth-proxy, host: 192.168.10.5, port: 9443, tls_enabled: false.
```

**Expected JSON:**
```json
{
  "service": "auth-proxy",
  "host": "192.168.10.5",
  "port": 9443,
  "tls_enabled": false
}
```

## 10. `ext-0010` (`two_entities_distractor`)

**Prompt:**
```text
Extract JSON only with exact keys `tracking_id` (str), `destination` (str), `packages` (int or null), and `fragile` (bool or null). Use null for missing fields.
Split manifest: batch PKG-599 heading to Mumbai (8 boxes, fragile=true) is already delivered. Extract ONLY in-transit PKG-1063 to Pune carrying 4 packages (fragile=false).
```

**Expected JSON:**
```json
{
  "tracking_id": "PKG-1063",
  "destination": "Pune",
  "packages": 4,
  "fragile": false
}
```

## 11. `ext-0011` (`missing_null`)

**Prompt:**
```text
Extract JSON only with exact keys `ticket` (str), `severity` (str), `retries` (int or null), and `resolved` (bool or null). Use null for missing fields; do not guess.
Quick triage note for TKT-1470: severity is high, resolved is false. Retry count was not recorded in the log.
```

**Expected JSON:**
```json
{
  "ticket": "TKT-1470",
  "severity": "high",
  "retries": null,
  "resolved": false
}
```

## 12. `ext-0012` (`messy_mixed_units`)

**Prompt:**
```text
Extract JSON only with exact keys `customer` (str), `item` (str), `quantity` (int or null), and `unit_price_usd` (float or null). Use null for missing fields.
procurement ping: BluePeak Tech ordered 2 dozen units of 'aluminum laptop stand' @ 3250 cents USD per piece (thx!)
```

**Expected JSON:**
```json
{
  "customer": "BluePeak Tech",
  "item": "aluminum laptop stand",
  "quantity": 24,
  "unit_price_usd": 32.5
}
```

## 13. `ext-0013` (`varied_clean`)

**Prompt:**
```text
Extract JSON only with exact keys `title` (str), `date` (str YYYY-MM-DD or null), `duration_minutes` (int or null), and `online` (bool or null). Use null for missing fields.
Schedule entry -> title: Catalog Schema Audit; date: 2026-02-22; length: 45 minutes; online=true.
```

**Expected JSON:**
```json
{
  "title": "Catalog Schema Audit",
  "date": "2026-02-22",
  "duration_minutes": 45,
  "online": true
}
```

## 14. `ext-0014` (`two_entities_distractor`)

**Prompt:**
```text
Extract JSON only with exact keys `service` (str), `host` (str or null), `port` (int or null), and `tls_enabled` (bool or null). Use null for missing fields.
Legacy sidecar health-probe at 127.0.0.1:7001 (tls=false) is deprecated. Extract ONLY the primary endpoint for eval-runner on host 10.0.4.12 port 7070 with tls_enabled=true.
```

**Expected JSON:**
```json
{
  "service": "eval-runner",
  "host": "10.0.4.12",
  "port": 7070,
  "tls_enabled": true
}
```

## 15. `ext-0015` (`conflicting_numbers`)

**Prompt:**
```text
Extract JSON only with exact keys `tracking_id` (str), `destination` (str), `packages` (int or null), and `fragile` (bool or null). Use null for missing fields.
Manifest correction for PKG-1148 to Jaipur: warehouse counted 10 boxes initially, actual loaded count is 7 packages; fragile=true.
```

**Expected JSON:**
```json
{
  "tracking_id": "PKG-1148",
  "destination": "Jaipur",
  "packages": 7,
  "fragile": true
}
```

## 16. `ext-0016` (`messy_mixed_units`)

**Prompt:**
```text
Extract JSON only with exact keys `ticket` (str), `severity` (str), `retries` (int or null), and `resolved` (bool or null). Use null for missing fields.
hey ops — pls check TKT-1655 asap!! sevrity=high, re-trys happened 4x so far... statuz: yep fixed/closed.
```

**Expected JSON:**
```json
{
  "ticket": "TKT-1655",
  "severity": "high",
  "retries": 4,
  "resolved": true
}
```

## 17. `ext-0017` (`varied_clean`)

**Prompt:**
```text
Extract JSON only with exact keys `customer` (str), `item` (str), `quantity` (int or null), and `unit_price_usd` (float or null). Use null for missing fields.
Invoice line for Aarav Studio: item='USB-C dock', quantity=16, unit_price=49.5 USD.
```

**Expected JSON:**
```json
{
  "customer": "Aarav Studio",
  "item": "USB-C dock",
  "quantity": 16,
  "unit_price_usd": 49.5
}
```

## 18. `ext-0018` (`two_entities_distractor`)

**Prompt:**
```text
Extract JSON only with exact keys `title` (str), `date` (str YYYY-MM-DD or null), `duration_minutes` (int or null), and `online` (bool or null). Use null for missing fields.
Old invite 'Quota Budget Review' (2026-01-05, 15 min, in-person) was superseded. Extract ONLY the active meeting 'Sprint Triage' on 2026-07-27 lasting 135 minutes (online=true).
```

**Expected JSON:**
```json
{
  "title": "Sprint Triage",
  "date": "2026-07-27",
  "duration_minutes": 135,
  "online": true
}
```

## 19. `ext-0019` (`conflicting_numbers`)

**Prompt:**
```text
Extract JSON only with exact keys `service` (str), `host` (str or null), `port` (int or null), and `tls_enabled` (bool or null). Use null for missing fields.
Config migration for gateway-edge: legacy port 6970 replaced by port 7070 on host 10.0.4.12; tls_enabled is false.
```

**Expected JSON:**
```json
{
  "service": "gateway-edge",
  "host": "10.0.4.12",
  "port": 7070,
  "tls_enabled": false
}
```

## 20. `ext-0020` (`missing_null`)

**Prompt:**
```text
Extract JSON only with exact keys `tracking_id` (str), `destination` (str), `packages` (int or null), and `fragile` (bool or null). Use null for missing fields.
Advance shipping notice PKG-1233 bound for Chennai with 11 packages; fragile handling flag omitted.
```

**Expected JSON:**
```json
{
  "tracking_id": "PKG-1233",
  "destination": "Chennai",
  "packages": 11,
  "fragile": null
}
```
