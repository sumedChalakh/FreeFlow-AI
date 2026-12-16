"""Deterministic MIT synthetic structured extraction generator (freeflow-extraction-v1).

Generates varied, non-PII extraction tasks across five JSON schemas so
scaled evaluation includes an uncontaminated synthetic slice and supports
the 20-item owner manual quality-check gate before full scaling.
"""

from __future__ import annotations

import argparse
import json
import random
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .schema import EvalItem

_TICKET_SUBJECTS = [
    ("TKT-1042", "low", 1, True),
    ("TKT-2089", "medium", 3, False),
    ("TKT-3174", "high", 2, False),
    ("TKT-4501", "critical", 5, False),
    ("TKT-5190", "low", 0, True),
]
_ORDER_ITEMS = [
    ("Aarav Studio", "USB-C dock", 6, 49.5),
    ("Northwind Lab", "NVMe enclosure", 3, 24.0),
    ("Kaveri Robotics", "patch cable", 12, 4.25),
    ("BluePeak Tech", "laptop stand", 4, 32.5),
    ("Deccan Circuits", "heat sink", 10, 8.75),
]
_MEETING_ROWS = [
    ("Router Design Sync", "2026-11-18", 45, True),
    ("Sprint Triage", "2026-11-19", 30, True),
    ("Hardware Bench Check", "2026-11-20", 60, False),
    ("Release Dry Run", "2026-11-21", 25, True),
    ("Catalog Schema Audit", "2026-11-24", 40, False),
]
_SERVICE_ROWS = [
    ("auth-proxy", "127.0.0.1", 8443, True),
    ("metrics-ingest", "127.0.0.1", 9090, False),
    ("gateway-edge", "127.0.0.1", 8000, False),
    ("vault-relay", "127.0.0.1", 8200, True),
    ("catalog-sync", "127.0.0.1", 7070, False),
]
_SHIPMENT_ROWS = [
    ("PKG-901", "Bengaluru", 2, False),
    ("PKG-904", "Pune", 4, True),
    ("PKG-912", "Hyderabad", 1, True),
    ("PKG-918", "Chennai", 3, False),
    ("PKG-925", "Mumbai", 5, True),
]


def _format_ticket(
    rng: random.Random, vals: tuple[str, str, int, bool]
) -> tuple[str, dict[str, Any]]:
    ticket, severity, retries, resolved = vals
    res_str = str(resolved).lower()
    styles = [
        f"Support log: {ticket} flagged severity {severity} after {retries} retry attempts; "
        f"resolved is {res_str}.",
        f"Please triage incident {ticket}. Current severity: {severity}. "
        f"Retries recorded: {retries}. Resolved status: {res_str}.",
        f"[Alert] ticket={ticket} | severity={severity} | retries={retries} | resolved={res_str}",
    ]
    text = rng.choice(styles)
    prompt = (
        "Extract JSON only with exact keys `ticket` (str), `severity` (str), "
        f"`retries` (int), and `resolved` (bool) from:\n{text}"
    )
    return prompt, {
        "ticket": ticket,
        "severity": severity,
        "retries": retries,
        "resolved": resolved,
    }


def _format_order(
    rng: random.Random, vals: tuple[str, str, int, float]
) -> tuple[str, dict[str, Any]]:
    customer, item, qty, price = vals
    styles = [
        f"Procurement note: {customer} purchased {qty} unit(s) of {item} at {price} USD per unit.",
        f"Invoice line for {customer} — item: {item}, quantity: {qty}, unit price: ${price}.",
        f"Order summary: customer '{customer}' booked {qty}x {item} billed at {price} USD each.",
    ]
    text = rng.choice(styles)
    prompt = (
        "Extract JSON only with exact keys `customer` (str), `item` (str), "
        f"`quantity` (int), and `unit_price_usd` (float) from:\n{text}"
    )
    return prompt, {
        "customer": customer,
        "item": item,
        "quantity": qty,
        "unit_price_usd": price,
    }


def _format_meeting(
    rng: random.Random, vals: tuple[str, str, int, bool]
) -> tuple[str, dict[str, Any]]:
    title, date_str, mins, online = vals
    mode = "online" if online else "in-person"
    onl_str = str(online).lower()
    styles = [
        f"Calendar invite '{title}' on {date_str} for {mins} minutes "
        f"(format: {mode}; online={onl_str}).",
        f"Meeting reminder: {title} starts {date_str}, duration {mins} min. "
        f"Online meeting: {onl_str}.",
        f"Schedule entry -> title: {title}; date: {date_str}; length: {mins} minutes; "
        f"online={onl_str}.",
    ]
    text = rng.choice(styles)
    prompt = (
        "Extract JSON only with exact keys `title` (str), `date` (str, YYYY-MM-DD), "
        f"`duration_minutes` (int), and `online` (bool) from:\n{text}"
    )
    return prompt, {
        "title": title,
        "date": date_str,
        "duration_minutes": mins,
        "online": online,
    }


def _format_service(
    rng: random.Random, vals: tuple[str, str, int, bool]
) -> tuple[str, dict[str, Any]]:
    service, host, port, tls = vals
    tls_str = str(tls).lower()
    styles = [
        f"Runtime config: service {service} binds host {host} on port {port} "
        f"with tls_enabled={tls_str}.",
        f"Service descriptor — name: {service}, host: {host}, port: {port}, "
        f"TLS enabled: {tls_str}.",
        f"Startup banner: listening for {service} at {host}:{port} (tls_enabled is {tls_str}).",
    ]
    text = rng.choice(styles)
    prompt = (
        "Extract JSON only with exact keys `service` (str), `host` (str), "
        f"`port` (int), and `tls_enabled` (bool) from:\n{text}"
    )
    return prompt, {
        "service": service,
        "host": host,
        "port": port,
        "tls_enabled": tls,
    }


def _format_shipment(
    rng: random.Random, vals: tuple[str, str, int, bool]
) -> tuple[str, dict[str, Any]]:
    tracking, dest, pkgs, fragile = vals
    frag_str = str(fragile).lower()
    styles = [
        f"Dispatch notice {tracking} bound for {dest} containing {pkgs} package(s), "
        f"fragile={frag_str}.",
        f"Courier manifest: tracking {tracking}, destination {dest}, "
        f"package count {pkgs}, fragile item: {frag_str}.",
        f"Shipment {tracking} to {dest}: {pkgs} packages (fragile status: {frag_str}).",
    ]
    text = rng.choice(styles)
    prompt = (
        "Extract JSON only with exact keys `tracking_id` (str), `destination` (str), "
        f"`packages` (int), and `fragile` (bool) from:\n{text}"
    )
    return prompt, {
        "tracking_id": tracking,
        "destination": dest,
        "packages": pkgs,
        "fragile": fragile,
    }


def generate_extraction_items(count: int = 20, *, seed: int = 42) -> list[EvalItem]:
    """Generate deterministic structured extraction items balanced across 5 schemas."""
    rng = random.Random(seed)
    items: list[EvalItem] = []

    for idx in range(count):
        template_idx = idx % 5
        variant_idx = idx // 5
        if template_idx == 0:
            base = _TICKET_SUBJECTS[variant_idx % len(_TICKET_SUBJECTS)]
            tag = f"{base[0]}-{variant_idx}" if variant_idx >= len(_TICKET_SUBJECTS) else base[0]
            prompt, expected = _format_ticket(
                rng, (tag, base[1], base[2] + (variant_idx // 5), base[3])
            )
            gid = f"ext-ticket:{tag}"
        elif template_idx == 1:
            base_o = _ORDER_ITEMS[variant_idx % len(_ORDER_ITEMS)]
            qty = base_o[2] + (variant_idx // len(_ORDER_ITEMS))
            prompt, expected = _format_order(rng, (base_o[0], base_o[1], qty, base_o[3]))
            gid = f"ext-order:{idx}"
        elif template_idx == 2:
            base_m = _MEETING_ROWS[variant_idx % len(_MEETING_ROWS)]
            mins = base_m[2] + 5 * (variant_idx // len(_MEETING_ROWS))
            prompt, expected = _format_meeting(rng, (base_m[0], base_m[1], mins, base_m[3]))
            gid = f"ext-meeting:{idx}"
        elif template_idx == 3:
            base_s = _SERVICE_ROWS[variant_idx % len(_SERVICE_ROWS)]
            port = base_s[2] + (variant_idx // len(_SERVICE_ROWS))
            prompt, expected = _format_service(rng, (base_s[0], base_s[1], port, base_s[3]))
            gid = f"ext-service:{idx}"
        else:
            base_sh = _SHIPMENT_ROWS[variant_idx % len(_SHIPMENT_ROWS)]
            tag = (
                f"{base_sh[0]}-{variant_idx}" if variant_idx >= len(_SHIPMENT_ROWS) else base_sh[0]
            )
            prompt, expected = _format_shipment(rng, (tag, base_sh[1], base_sh[2], base_sh[3]))
            gid = f"ext-shipment:{tag}"

        sid = f"ext-{idx + 1:04d}"
        items.append(
            EvalItem(
                item_id=sid,
                source_dataset="freeflow-extraction-v1",
                source_id=sid,
                group_id=gid,
                task_family="extraction",
                prompt=prompt,
                reference={"expected": expected},
                license="MIT",
            )
        )
    return items


def render_review_markdown(items: Sequence[EvalItem]) -> str:
    """Format a human-readable manual quality-check document for extraction items."""
    lines = [
        "# Extraction quality-check review sample (20 items)",
        "",
        "**Last updated:** 2026-12-16T19:45:25+05:30  ",
        "**Source:** Generated deterministically via "
        "`uv run python -m eval.extraction_gen --count 20 --seed 42`  ",
        "**Purpose:** Owner manual quality-check gate before scaling `freeflow-extraction-v1`.",
        "",
        "Please verify that prompts, schemas, and expected JSON outputs below are realistic, "
        "unambiguous, and free of private data.",
        "",
    ]
    for idx, item in enumerate(items, start=1):
        lines.append(f"## {idx}. `{item.item_id}`")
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
