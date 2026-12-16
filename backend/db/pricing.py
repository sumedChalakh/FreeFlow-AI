"""Versioned published pricing table and simulated cost calculation (P12-T2).

Computes ``simulated_cost_usd`` strictly from published token rates recorded
with official source URLs and access dates. Unknown model prices or unknown
token counts always return ``None`` (never ``0.0``).
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

DEFAULT_PRICES_PATH = Path(__file__).resolve().parents[2] / "config" / "prices.json"


class ModelPriceEntry(BaseModel):
    """Published token price entry for a single deployment."""

    model_config = ConfigDict(extra="forbid")

    provider: str
    model_id: str
    input_per_1m_usd: float | None = Field(default=None, ge=0.0)
    output_per_1m_usd: float | None = Field(default=None, ge=0.0)
    source_url: str = Field(min_length=1)
    accessed_at: str = Field(min_length=1)
    tier_note: str | None = None


class LocalProviderCostRule(BaseModel):
    """Explicit zero-API-cost policy for verified local inference runtimes."""

    model_config = ConfigDict(extra="forbid")

    source_url: str = Field(min_length=1)
    accessed_at: str = Field(min_length=1)
    rule: str = Field(min_length=1)


class PriceTable(BaseModel):
    """Versioned pricing table loaded from JSON."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(min_length=1)
    currency: str = "USD"
    unit: str = "per_1m_tokens"
    note: str | None = None
    local_zero_api_cost_providers: dict[str, LocalProviderCostRule] = Field(default_factory=dict)
    models: dict[str, ModelPriceEntry] = Field(default_factory=dict)


def load_price_table(path: Path | None = None) -> PriceTable:
    """Load and validate a versioned price table from JSON."""
    target = path or DEFAULT_PRICES_PATH
    raw = json.loads(target.read_text(encoding="utf-8"))
    return PriceTable.model_validate(raw)


def lookup_price(
    table: PriceTable,
    *,
    chosen_model: str | None,
    chosen_provider: str | None = None,
) -> ModelPriceEntry | None:
    """Look up a published price entry by composite ID or provider+model ID."""
    if not chosen_model:
        return None
    if chosen_model in table.models:
        return table.models[chosen_model]
    if chosen_provider:
        composite = f"{chosen_provider}:{chosen_model}"
        if composite in table.models:
            return table.models[composite]
    return None


def compute_simulated_cost_usd(
    table: PriceTable | None,
    *,
    chosen_model: str | None,
    chosen_provider: str | None = None,
    input_tokens: int | None,
    output_tokens: int | None,
) -> float | None:
    """Compute simulated cost at published prices, or None when any input is unknown."""
    if table is None or input_tokens is None or output_tokens is None:
        return None
    if input_tokens < 0 or output_tokens < 0:
        return None
    entry = lookup_price(table, chosen_model=chosen_model, chosen_provider=chosen_provider)
    if entry is not None:
        if entry.input_per_1m_usd is None or entry.output_per_1m_usd is None:
            return None
        cost = (
            input_tokens * entry.input_per_1m_usd + output_tokens * entry.output_per_1m_usd
        ) / 1_000_000.0
        return round(cost, 10)
    provider = chosen_provider
    if provider is None and chosen_model and ":" in chosen_model:
        provider = chosen_model.split(":", 1)[0]
    if provider and provider in table.local_zero_api_cost_providers:
        return 0.0
    return None
