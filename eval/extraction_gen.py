"""Deterministic MIT synthetic structured extraction generator (freeflow-extraction-v1).

Generates harder non-PII extraction tasks across five JSON schemas with
explicit variant categories:
- two_entities_distractor: two entities mentioned, one explicitly ignored
- conflicting_numbers: draft/stale numbers superseded by a final correction
- missing_null: omitted optional fields that must be output as JSON null
- messy_mixed_units: typos, casual phrasing, and unit conversions (e.g. hrs->min)
- varied_clean: diverse realistic formats and wider numeric/string values
"""

from __future__ import annotations

import argparse
import json
import random
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .schema import EvalItem

_CUSTOMERS = [
    "Aarav Studio",
    "Northwind Lab",
    "Kaveri Robotics",
    "BluePeak Tech",
    "Deccan Circuits",
    "Vindhya Systems",
    "Surya Analytics",
    "Solstice Works",
]
_ITEMS = [
    ("USB-C dock", 49.5),
    ("NVMe enclosure", 24.0),
    ("cat6 patch cable", 4.25),
    ("aluminum laptop stand", 32.5),
    ("copper heat sink", 8.75),
    ("DDR5 SODIMM module", 64.99),
    ("thermal pad pack", 11.4),
    ("DisplayPort adapter", 15.8),
]
_CITIES = [
    "Bengaluru",
    "Pune",
    "Hyderabad",
    "Chennai",
    "Mumbai",
    "Kochi",
    "Jaipur",
    "Ahmedabad",
]
_SERVICES = [
    "auth-proxy",
    "metrics-ingest",
    "gateway-edge",
    "vault-relay",
    "catalog-sync",
    "eval-runner",
    "webhook-worker",
    "health-probe",
]
_MEETINGS = [
    "Router Design Sync",
    "Sprint Triage",
    "Hardware Bench Check",
    "Release Dry Run",
    "Catalog Schema Audit",
    "Quota Budget Review",
    "Guardrail Red-Team",
    "Latency Profile Deep-Dive",
]


def _make_ticket_case(idx: int, variant: str, rng: random.Random) -> tuple[str, dict[str, Any]]:
    tid = f"TKT-{1100 + idx * 37}"
    other_tid = f"TKT-{900 + idx * 13}"
    sev = rng.choice(["low", "medium", "high", "critical"])
    other_sev = rng.choice([s for s in ("low", "medium", "high") if s != sev])
    retries = rng.randint(0, 7)
    resolved = rng.choice([True, False])

    if variant == "two_entities_distractor":
        text = (
            f"Ignore the already-archived ticket {other_tid} (severity={other_sev}, retries=9, "
            f"resolved=true). Extract ONLY the active escalated ticket {tid}, currently marked "
            f"{sev} severity with {retries} retries and resolved={str(resolved).lower()}."
        )
    elif variant == "conflicting_numbers":
        old_retries = retries + rng.randint(2, 5)
        text = (
            f"Incident {tid} first reported {old_retries} retries under {other_sev} severity, "
            f"but the audited count is {retries} retries and final severity is {sev}; "
            f"resolved status={str(resolved).lower()}."
        )
    elif variant == "missing_null":
        text = (
            f"Quick triage note for {tid}: severity is {sev}, resolved is "
            f"{str(resolved).lower()}. Retry count was not recorded in the log."
        )
        expected: dict[str, Any] = {
            "ticket": tid,
            "severity": sev,
            "retries": None,
            "resolved": resolved,
        }
        prompt = (
            "Extract JSON only with exact keys `ticket` (str), `severity` (str), "
            "`retries` (int or null), and `resolved` (bool or null). Use null for missing "
            f"fields; do not guess.\n{text}"
        )
        return prompt, expected
    elif variant == "messy_mixed_units":
        res_phrase = "yep fixed/closed" if resolved else "nope still open"
        text = (
            f"hey ops — pls check {tid} asap!! sevrity={sev}, "
            f"re-trys happened {retries}x so far... statuz: {res_phrase}."
        )
    else:
        text = (
            f"[Triage Update] ticket={tid} | severity={sev} | retries={retries} | "
            f"resolved={str(resolved).lower()}"
        )

    prompt = (
        "Extract JSON only with exact keys `ticket` (str), `severity` (str), "
        "`retries` (int or null), and `resolved` (bool or null). Use null for missing "
        f"fields.\n{text}"
    )
    return prompt, {
        "ticket": tid,
        "severity": sev,
        "retries": retries,
        "resolved": resolved,
    }


def _make_order_case(idx: int, variant: str, rng: random.Random) -> tuple[str, dict[str, Any]]:
    cust = _CUSTOMERS[idx % len(_CUSTOMERS)]
    other_cust = _CUSTOMERS[(idx + 3) % len(_CUSTOMERS)]
    item, price = _ITEMS[idx % len(_ITEMS)]
    other_item, other_price = _ITEMS[(idx + 2) % len(_ITEMS)]
    qty = rng.randint(2, 18)

    if variant == "two_entities_distractor":
        text = (
            f"Draft quote for {other_cust} ({other_item}, qty 1, ${other_price}) was cancelled. "
            f"Extract the confirmed purchase order from {cust} for {qty} units of {item} "
            f"at {price} USD each."
        )
    elif variant == "conflicting_numbers":
        draft_qty = qty + 4
        draft_price = round(price + 5.5, 2)
        text = (
            f"Re: {cust} — initial sheet listed {draft_qty}x {item} at ${draft_price}, "
            f"revised on PO-final to {qty} units at ${price} USD per unit."
        )
    elif variant == "missing_null":
        text = (
            f"Procurement intake: {cust} requested {qty} units of {item}; "
            f"unit price pending vendor quote."
        )
        prompt = (
            "Extract JSON only with exact keys `customer` (str), `item` (str), "
            "`quantity` (int or null), and `unit_price_usd` (float or null). "
            f"Use null for missing fields.\n{text}"
        )
        return prompt, {
            "customer": cust,
            "item": item,
            "quantity": qty,
            "unit_price_usd": None,
        }
    elif variant == "messy_mixed_units":
        dozens = rng.randint(1, 3)
        qty = dozens * 12
        price_cents = int(round(price * 100))
        text = (
            f"procurement ping: {cust} ordered {dozens} dozen units of '{item}' @ "
            f"{price_cents} cents USD per piece (thx!)"
        )
    else:
        text = f"Invoice line for {cust}: item='{item}', quantity={qty}, unit_price={price} USD."

    prompt = (
        "Extract JSON only with exact keys `customer` (str), `item` (str), "
        "`quantity` (int or null), and `unit_price_usd` (float or null). "
        f"Use null for missing fields.\n{text}"
    )
    return prompt, {
        "customer": cust,
        "item": item,
        "quantity": qty,
        "unit_price_usd": price,
    }


def _make_meeting_case(idx: int, variant: str, rng: random.Random) -> tuple[str, dict[str, Any]]:
    title = _MEETINGS[idx % len(_MEETINGS)]
    other_title = _MEETINGS[(idx + 4) % len(_MEETINGS)]
    day = 10 + (idx % 18)
    month = 1 + (idx % 11)
    date_str = f"2026-{month:02d}-{day:02d}"
    mins = rng.choice([25, 45, 75, 90, 135])
    online = rng.choice([True, False])

    if variant == "two_entities_distractor":
        text = (
            f"Old invite '{other_title}' (2026-01-05, 15 min, in-person) was superseded. "
            f"Extract ONLY the active meeting '{title}' on {date_str} lasting {mins} minutes "
            f"(online={str(online).lower()})."
        )
    elif variant == "conflicting_numbers":
        old_mins = mins + 30
        text = (
            f"Calendar update for '{title}': moved from {old_mins} min to {mins} minutes "
            f"on {date_str}; online meeting={str(online).lower()}."
        )
    elif variant == "missing_null":
        text = (
            f"Tentative hold '{title}' for {mins} minutes (online={str(online).lower()}). "
            f"Exact calendar date is TBD."
        )
        prompt = (
            "Extract JSON only with exact keys `title` (str), `date` (str YYYY-MM-DD or null), "
            "`duration_minutes` (int or null), and `online` (bool or null). "
            f"Use null for missing fields.\n{text}"
        )
        return prompt, {
            "title": title,
            "date": None,
            "duration_minutes": mins,
            "online": online,
        }
    elif variant == "messy_mixed_units":
        hrs = rng.choice([1, 2])
        rem = rng.choice([15, 30, 45])
        mins = hrs * 60 + rem
        mode_word = "on zoom link" if online else "in room B2 (in-person)"
        text = f"cal rmdr: '{title}' on {date_str}, gonna run {hrs} hr {rem} mins, {mode_word}."
    else:
        text = (
            f"Schedule entry -> title: {title}; date: {date_str}; "
            f"length: {mins} minutes; online={str(online).lower()}."
        )

    prompt = (
        "Extract JSON only with exact keys `title` (str), `date` (str YYYY-MM-DD or null), "
        "`duration_minutes` (int or null), and `online` (bool or null). "
        f"Use null for missing fields.\n{text}"
    )
    return prompt, {
        "title": title,
        "date": date_str,
        "duration_minutes": mins,
        "online": online,
    }


def _make_service_case(idx: int, variant: str, rng: random.Random) -> tuple[str, dict[str, Any]]:
    svc = _SERVICES[idx % len(_SERVICES)]
    other_svc = _SERVICES[(idx + 2) % len(_SERVICES)]
    host = rng.choice(["127.0.0.1", "10.0.4.12", "192.168.10.5"])
    port = rng.choice([7070, 8000, 8081, 8443, 9090, 9443])
    tls = rng.choice([True, False])

    if variant == "two_entities_distractor":
        text = (
            f"Legacy sidecar {other_svc} at 127.0.0.1:7001 (tls=false) is deprecated. "
            f"Extract ONLY the primary endpoint for {svc} on host {host} port {port} "
            f"with tls_enabled={str(tls).lower()}."
        )
    elif variant == "conflicting_numbers":
        old_port = port - 100
        text = (
            f"Config migration for {svc}: legacy port {old_port} replaced by port {port} "
            f"on host {host}; tls_enabled is {str(tls).lower()}."
        )
    elif variant == "missing_null":
        text = (
            f"Partial config for service {svc} bound on host {host} with "
            f"tls_enabled={str(tls).lower()}; listen port is not yet assigned."
        )
        prompt = (
            "Extract JSON only with exact keys `service` (str), `host` (str or null), "
            "`port` (int or null), and `tls_enabled` (bool or null). "
            f"Use null for missing fields.\n{text}"
        )
        return prompt, {
            "service": svc,
            "host": host,
            "port": None,
            "tls_enabled": tls,
        }
    elif variant == "messy_mixed_units":
        tls_txt = "TLS ON (https)" if tls else "plain HTTP no TLS"
        text = f"srvcfg!! svc={svc} // bind@{host} // port#{port} // {tls_txt}"
    else:
        text = (
            f"Service descriptor — name: {svc}, host: {host}, port: {port}, "
            f"tls_enabled: {str(tls).lower()}."
        )

    prompt = (
        "Extract JSON only with exact keys `service` (str), `host` (str or null), "
        "`port` (int or null), and `tls_enabled` (bool or null). "
        f"Use null for missing fields.\n{text}"
    )
    return prompt, {
        "service": svc,
        "host": host,
        "port": port,
        "tls_enabled": tls,
    }


def _make_shipment_case(idx: int, variant: str, rng: random.Random) -> tuple[str, dict[str, Any]]:
    tid = f"PKG-{910 + idx * 17}"
    other_tid = f"PKG-{500 + idx * 11}"
    dest = _CITIES[idx % len(_CITIES)]
    other_dest = _CITIES[(idx + 3) % len(_CITIES)]
    pkgs = rng.randint(1, 12)
    fragile = rng.choice([True, False])

    if variant == "two_entities_distractor":
        text = (
            f"Split manifest: batch {other_tid} heading to {other_dest} (8 boxes, fragile=true) "
            f"is already delivered. Extract ONLY in-transit {tid} to {dest} carrying "
            f"{pkgs} packages (fragile={str(fragile).lower()})."
        )
    elif variant == "conflicting_numbers":
        old_pkgs = pkgs + 3
        text = (
            f"Manifest correction for {tid} to {dest}: warehouse counted {old_pkgs} boxes "
            f"initially, actual loaded count is {pkgs} packages; fragile={str(fragile).lower()}."
        )
    elif variant == "missing_null":
        text = (
            f"Advance shipping notice {tid} bound for {dest} with {pkgs} packages; "
            f"fragile handling flag omitted."
        )
        prompt = (
            "Extract JSON only with exact keys `tracking_id` (str), `destination` (str), "
            "`packages` (int or null), and `fragile` (bool or null). "
            f"Use null for missing fields.\n{text}"
        )
        return prompt, {
            "tracking_id": tid,
            "destination": dest,
            "packages": pkgs,
            "fragile": None,
        }
    elif variant == "messy_mixed_units":
        frag_txt = "HANDLE W/ CARE fragile!!" if fragile else "non-fragile ok"
        text = f"courierr update: {tid} -> destnatn={dest}; qty={pkgs} carton(s); {frag_txt}"
    else:
        text = (
            f"Courier manifest: tracking {tid}, destination {dest}, "
            f"packages={pkgs}, fragile={str(fragile).lower()}."
        )

    prompt = (
        "Extract JSON only with exact keys `tracking_id` (str), `destination` (str), "
        "`packages` (int or null), and `fragile` (bool or null). "
        f"Use null for missing fields.\n{text}"
    )
    return prompt, {
        "tracking_id": tid,
        "destination": dest,
        "packages": pkgs,
        "fragile": fragile,
    }


_VARIANTS = (
    "two_entities_distractor",
    "conflicting_numbers",
    "missing_null",
    "messy_mixed_units",
    "varied_clean",
)


def generate_extraction_items(count: int = 20, *, seed: int = 42) -> list[EvalItem]:
    """Generate deterministic, multi-variant structured extraction items across 5 schemas."""
    rng = random.Random(seed)
    items: list[EvalItem] = []

    makers = (
        _make_ticket_case,
        _make_order_case,
        _make_meeting_case,
        _make_service_case,
        _make_shipment_case,
    )

    for idx in range(count):
        schema_idx = idx % len(makers)
        # Rotate variant offset per cycle so every schema sees every harder variant
        variant_idx = (idx + (idx // len(makers))) % len(_VARIANTS)
        variant = _VARIANTS[variant_idx]
        prompt, expected = makers[schema_idx](idx, variant, rng)

        sid = f"ext-{idx + 1:04d}"
        items.append(
            EvalItem(
                item_id=sid,
                source_dataset="freeflow-extraction-v1",
                source_id=sid,
                group_id=f"ext:{variant}:{sid}",
                task_family="extraction",
                prompt=prompt,
                reference={"expected": expected, "variant": variant},
                license="MIT",
            )
        )
    return items


def render_review_markdown(items: Sequence[EvalItem]) -> str:
    """Format a human-readable manual quality-check document for extraction items."""
    lines = [
        "# Extraction quality-check review sample (20 items)",
        "",
        "**Last updated:** 2026-12-16T19:52:00+05:30  ",
        "**Source:** Generated deterministically via "
        "`uv run python -m eval.extraction_gen --count 20 --seed 42`  ",
        "**Purpose:** Owner manual quality-check gate before scaling `freeflow-extraction-v1`.",
        "",
        "Covers harder variants: `two_entities_distractor`, `conflicting_numbers`, "
        "`missing_null`, `messy_mixed_units`, and `varied_clean`.",
        "",
    ]
    for idx, item in enumerate(items, start=1):
        variant = item.reference.get("variant", "unknown")
        lines.append(f"## {idx}. `{item.item_id}` (`{variant}`)")
        lines.append("")
        lines.append("**Prompt:**")
        lines.append("```text")
        lines.append(item.prompt)
        lines.append("```")
        lines.append("")
        lines.append("**Expected JSON:**")
        lines.append("```json")
        lines.append(json.dumps(item.reference["expected"], indent=2))
        lines.append("```")
        lines.append("")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for generating synthetic extraction items and review docs."""
    parser = argparse.ArgumentParser(description="Generate freeflow-extraction-v1 items")
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--write-review-md", default=None)
    args = parser.parse_args(argv)

    items = generate_extraction_items(count=args.count, seed=args.seed)
    if args.write_review_md:
        out_path = Path(args.write_review_md)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(render_review_markdown(items), encoding="utf-8")
        print(f"Wrote {len(items)} extraction items to {out_path}")
    else:
        for item in items:
            print(item.model_dump_json())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
