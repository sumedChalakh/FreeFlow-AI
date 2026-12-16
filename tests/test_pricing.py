"""Unit tests for versioned pricing table and simulated cost calculation (P12-T2)."""

import json
from pathlib import Path

import pytest

from backend.db.pricing import (
    DEFAULT_PRICES_PATH,
    PriceTable,
    compute_simulated_cost_usd,
    load_price_table,
    lookup_price,
)


def test_default_price_table_has_version_sources_and_dates() -> None:
    """Default config/prices.json must load cleanly with source URLs and access dates."""
    table = load_price_table(DEFAULT_PRICES_PATH)
    assert table.schema_version
    assert table.currency == "USD"
    assert len(table.models) >= 5
    for key, entry in table.models.items():
        assert entry.source_url.startswith("https://"), key
        assert len(entry.accessed_at) == 10, key  # YYYY-MM-DD


def test_compute_simulated_cost_known_model_and_tokens() -> None:
    """Simulated cost uses prompt*in + completion*out per 1M tokens."""
    table = load_price_table(DEFAULT_PRICES_PATH)
    # gemini-2.5-flash-lite: $0.10/1M in, $0.40/1M out
    cost = compute_simulated_cost_usd(
        table,
        chosen_model="gemini:gemini-2.5-flash-lite",
        chosen_provider="gemini",
        input_tokens=1_000,
        output_tokens=500,
    )
    assert cost == pytest.approx(0.0003)

    # Provider + bare model lookup also resolves cleanly
    cost_bare = compute_simulated_cost_usd(
        table,
        chosen_model="llama-3.1-8b-instant",
        chosen_provider="groq",
        input_tokens=2_000_000,
        output_tokens=1_000_000,
    )
    # 2 * 0.05 + 1 * 0.08 = 0.18
    assert cost_bare == pytest.approx(0.18)


def test_unknown_price_or_unknown_tokens_returns_none_never_zero(tmp_path: Path) -> None:
    """Unknown model, null price, or null token counts must return None, never 0.0."""
    table = load_price_table(DEFAULT_PRICES_PATH)

    # Unlisted/mock model -> None
    assert (
        compute_simulated_cost_usd(
            table,
            chosen_model="mock:mock-chat-v1",
            chosen_provider="mock",
            input_tokens=100,
            output_tokens=50,
        )
        is None
    )

    # Known model but unknown input_tokens -> None
    assert (
        compute_simulated_cost_usd(
            table,
            chosen_model="gemini:gemini-2.5-flash",
            chosen_provider="gemini",
            input_tokens=None,
            output_tokens=50,
        )
        is None
    )

    # Known model but unknown output_tokens -> None
    assert (
        compute_simulated_cost_usd(
            table,
            chosen_model="gemini:gemini-2.5-flash",
            chosen_provider="gemini",
            input_tokens=100,
            output_tokens=None,
        )
        is None
    )

    # Explicitly null price entry in JSON -> None
    custom_file = tmp_path / "prices.json"
    custom_file.write_text(
        json.dumps(
            {
                "schema_version": "test.1",
                "models": {
                    "custom:unknown-rate": {
                        "provider": "custom",
                        "model_id": "unknown-rate",
                        "input_per_1m_usd": None,
                        "output_per_1m_usd": None,
                        "source_url": "https://example.com/pricing",
                        "accessed_at": "2026-12-16",
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    custom_table: PriceTable = load_price_table(custom_file)
    entry = lookup_price(custom_table, chosen_model="custom:unknown-rate")
    assert entry is not None
    assert (
        compute_simulated_cost_usd(
            custom_table,
            chosen_model="custom:unknown-rate",
            input_tokens=500,
            output_tokens=200,
        )
        is None
    )


def test_local_ollama_zero_api_cost_rule_requires_known_tokens() -> None:
    """Local Ollama deployments incur $0.00 API cost only when token counts are known."""
    table = load_price_table(DEFAULT_PRICES_PATH)
    assert (
        compute_simulated_cost_usd(
            table,
            chosen_model="ollama:qwen3:8b",
            chosen_provider="ollama",
            input_tokens=120,
            output_tokens=45,
        )
        == 0.0
    )
    assert (
        compute_simulated_cost_usd(
            table,
            chosen_model="ollama:qwen3:8b",
            chosen_provider="ollama",
            input_tokens=None,
            output_tokens=45,
        )
        is None
    )
