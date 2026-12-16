# Extraction quality-check review sample (20 items)

**Last updated:** 2026-12-16T19:45:25+05:30  
**Source:** Generated deterministically via `uv run python -m eval.extraction_gen --count 20 --seed 42`  
**Purpose:** Owner manual quality-check gate before scaling `freeflow-extraction-v1`.

Please verify that prompts, schemas, and expected JSON outputs below are realistic, unambiguous, and free of private data.

## 1. `ext-0001`

**Prompt:**
```text
Extract JSON only with exact keys `ticket` (str), `severity` (str), `retries` (int), and `resolved` (bool) from:
[Alert] ticket=TKT-1042 | severity=low | retries=1 | resolved=true
```

**Expected JSON:**
```json
{
  "ticket": "TKT-1042",
  "severity": "low",
  "retries": 1,
  "resolved": true
}
```

## 2. `ext-0002`

**Prompt:**
```text
Extract JSON only with exact keys `customer` (str), `item` (str), `quantity` (int), and `unit_price_usd` (float) from:
Procurement note: Aarav Studio purchased 6 unit(s) of USB-C dock at 49.5 USD per unit.
```

**Expected JSON:**
```json
{
  "customer": "Aarav Studio",
  "item": "USB-C dock",
  "quantity": 6,
  "unit_price_usd": 49.5
}
```

## 3. `ext-0003`

**Prompt:**
```text
Extract JSON only with exact keys `title` (str), `date` (str, YYYY-MM-DD), `duration_minutes` (int), and `online` (bool) from:
Calendar invite 'Router Design Sync' on 2026-11-18 for 45 minutes (format: online; online=true).
```

**Expected JSON:**
```json
{
  "title": "Router Design Sync",
  "date": "2026-11-18",
  "duration_minutes": 45,
  "online": true
}
```

## 4. `ext-0004`

**Prompt:**
```text
Extract JSON only with exact keys `service` (str), `host` (str), `port` (int), and `tls_enabled` (bool) from:
Startup banner: listening for auth-proxy at 127.0.0.1:8443 (tls_enabled is true).
```

**Expected JSON:**
```json
{
  "service": "auth-proxy",
  "host": "127.0.0.1",
  "port": 8443,
  "tls_enabled": true
}
```

## 5. `ext-0005`

**Prompt:**
```text
Extract JSON only with exact keys `tracking_id` (str), `destination` (str), `packages` (int), and `fragile` (bool) from:
Courier manifest: tracking PKG-901, destination Bengaluru, package count 2, fragile item: false.
```

**Expected JSON:**
```json
{
  "tracking_id": "PKG-901",
  "destination": "Bengaluru",
  "packages": 2,
  "fragile": false
}
```

## 6. `ext-0006`

**Prompt:**
```text
Extract JSON only with exact keys `ticket` (str), `severity` (str), `retries` (int), and `resolved` (bool) from:
Support log: TKT-2089 flagged severity medium after 3 retry attempts; resolved is false.
```

**Expected JSON:**
```json
{
  "ticket": "TKT-2089",
  "severity": "medium",
  "retries": 3,
  "resolved": false
}
```

## 7. `ext-0007`

**Prompt:**
```text
Extract JSON only with exact keys `customer` (str), `item` (str), `quantity` (int), and `unit_price_usd` (float) from:
Procurement note: Northwind Lab purchased 3 unit(s) of NVMe enclosure at 24.0 USD per unit.
```

**Expected JSON:**
```json
{
  "customer": "Northwind Lab",
  "item": "NVMe enclosure",
  "quantity": 3,
  "unit_price_usd": 24.0
}
```

## 8. `ext-0008`

**Prompt:**
```text
Extract JSON only with exact keys `title` (str), `date` (str, YYYY-MM-DD), `duration_minutes` (int), and `online` (bool) from:
Calendar invite 'Sprint Triage' on 2026-11-19 for 30 minutes (format: online; online=true).
```

**Expected JSON:**
```json
{
  "title": "Sprint Triage",
  "date": "2026-11-19",
  "duration_minutes": 30,
  "online": true
}
```

## 9. `ext-0009`

**Prompt:**
```text
Extract JSON only with exact keys `service` (str), `host` (str), `port` (int), and `tls_enabled` (bool) from:
Startup banner: listening for metrics-ingest at 127.0.0.1:9090 (tls_enabled is false).
```

**Expected JSON:**
```json
{
  "service": "metrics-ingest",
  "host": "127.0.0.1",
  "port": 9090,
  "tls_enabled": false
}
```

## 10. `ext-0010`

**Prompt:**
```text
Extract JSON only with exact keys `tracking_id` (str), `destination` (str), `packages` (int), and `fragile` (bool) from:
Dispatch notice PKG-904 bound for Pune containing 4 package(s), fragile=true.
```

**Expected JSON:**
```json
{
  "tracking_id": "PKG-904",
  "destination": "Pune",
  "packages": 4,
  "fragile": true
}
```

## 11. `ext-0011`

**Prompt:**
```text
Extract JSON only with exact keys `ticket` (str), `severity` (str), `retries` (int), and `resolved` (bool) from:
[Alert] ticket=TKT-3174 | severity=high | retries=2 | resolved=false
```

**Expected JSON:**
```json
{
  "ticket": "TKT-3174",
  "severity": "high",
  "retries": 2,
  "resolved": false
}
```

## 12. `ext-0012`

**Prompt:**
```text
Extract JSON only with exact keys `customer` (str), `item` (str), `quantity` (int), and `unit_price_usd` (float) from:
Order summary: customer 'Kaveri Robotics' booked 12x patch cable billed at 4.25 USD each.
```

**Expected JSON:**
```json
{
  "customer": "Kaveri Robotics",
  "item": "patch cable",
  "quantity": 12,
  "unit_price_usd": 4.25
}
```

## 13. `ext-0013`

**Prompt:**
```text
Extract JSON only with exact keys `title` (str), `date` (str, YYYY-MM-DD), `duration_minutes` (int), and `online` (bool) from:
Schedule entry -> title: Hardware Bench Check; date: 2026-11-20; length: 60 minutes; online=false.
```

**Expected JSON:**
```json
{
  "title": "Hardware Bench Check",
  "date": "2026-11-20",
  "duration_minutes": 60,
  "online": false
}
```

## 14. `ext-0014`

**Prompt:**
```text
Extract JSON only with exact keys `service` (str), `host` (str), `port` (int), and `tls_enabled` (bool) from:
Runtime config: service gateway-edge binds host 127.0.0.1 on port 8000 with tls_enabled=false.
```

**Expected JSON:**
```json
{
  "service": "gateway-edge",
  "host": "127.0.0.1",
  "port": 8000,
  "tls_enabled": false
}
```

## 15. `ext-0015`

**Prompt:**
```text
Extract JSON only with exact keys `tracking_id` (str), `destination` (str), `packages` (int), and `fragile` (bool) from:
Shipment PKG-912 to Hyderabad: 1 packages (fragile status: true).
```

**Expected JSON:**
```json
{
  "tracking_id": "PKG-912",
  "destination": "Hyderabad",
  "packages": 1,
  "fragile": true
}
```

## 16. `ext-0016`

**Prompt:**
```text
Extract JSON only with exact keys `ticket` (str), `severity` (str), `retries` (int), and `resolved` (bool) from:
Please triage incident TKT-4501. Current severity: critical. Retries recorded: 5. Resolved status: false.
```

**Expected JSON:**
```json
{
  "ticket": "TKT-4501",
  "severity": "critical",
  "retries": 5,
  "resolved": false
}
```

## 17. `ext-0017`

**Prompt:**
```text
Extract JSON only with exact keys `customer` (str), `item` (str), `quantity` (int), and `unit_price_usd` (float) from:
Procurement note: BluePeak Tech purchased 4 unit(s) of laptop stand at 32.5 USD per unit.
```

**Expected JSON:**
```json
{
  "customer": "BluePeak Tech",
  "item": "laptop stand",
  "quantity": 4,
  "unit_price_usd": 32.5
}
```

## 18. `ext-0018`

**Prompt:**
```text
Extract JSON only with exact keys `title` (str), `date` (str, YYYY-MM-DD), `duration_minutes` (int), and `online` (bool) from:
Calendar invite 'Release Dry Run' on 2026-11-21 for 25 minutes (format: online; online=true).
```

**Expected JSON:**
```json
{
  "title": "Release Dry Run",
  "date": "2026-11-21",
  "duration_minutes": 25,
  "online": true
}
```

## 19. `ext-0019`

**Prompt:**
```text
Extract JSON only with exact keys `service` (str), `host` (str), `port` (int), and `tls_enabled` (bool) from:
Runtime config: service vault-relay binds host 127.0.0.1 on port 8200 with tls_enabled=true.
```

**Expected JSON:**
```json
{
  "service": "vault-relay",
  "host": "127.0.0.1",
  "port": 8200,
  "tls_enabled": true
}
```

## 20. `ext-0020`

**Prompt:**
```text
Extract JSON only with exact keys `tracking_id` (str), `destination` (str), `packages` (int), and `fragile` (bool) from:
Dispatch notice PKG-918 bound for Chennai containing 3 package(s), fragile=false.
```

**Expected JSON:**
```json
{
  "tracking_id": "PKG-918",
  "destination": "Chennai",
  "packages": 3,
  "fragile": false
}
```
