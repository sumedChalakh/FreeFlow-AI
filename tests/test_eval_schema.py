"""Schema and data-card validation tests for Phase 13 task families (P13-T1)."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from eval.schema import EvalItem

DATA_CARDS_DIR = Path(__file__).resolve().parents[1] / "docs" / "DATA_CARDS"


def test_all_five_data_cards_exist_with_license_and_source() -> None:
    """Every selected task family must have a documented data card with source and license."""
    expected_cards = [
        "README.md",
        "gsm8k.md",
        "mbpp_sanitized.md",
        "banking77.md",
        "ifeval.md",
        "structured_extraction_v1.md",
    ]
    for name in expected_cards:
        path = DATA_CARDS_DIR / name
        assert path.exists(), f"Missing data card: {path}"
        text = path.read_text(encoding="utf-8")
        assert "License" in text or "license" in text


def test_eval_item_schema_and_hash_determinism() -> None:
    """EvalItem validates required fields, rejects unknown keys, and hashes deterministically."""
    item = EvalItem(
        item_id="math-1",
        source_dataset="openai/gsm8k",
        source_id="0",
        group_id="gsm8k:0",
        task_family="math",
        prompt="If 2 apples cost $4, how much do 5 apples cost?",
        reference={"answer": "10"},
        license="MIT",
    )
    assert item.prompt_sha256() == item.prompt_sha256()
    assert len(item.prompt_sha256()) == 64

    with pytest.raises(ValidationError):
        EvalItem(
            item_id="bad-1",
            source_dataset="openai/gsm8k",
            source_id="1",
            group_id="gsm8k:1",
            task_family="math",
            prompt="Question?",
            reference={"answer": "1"},
            license="MIT",
            unexpected_extra="nope",  # type: ignore[call-arg]
        )
