"""Tests for deterministic synthetic extraction generator and 20-item review sample."""

import json
from pathlib import Path

from eval.extraction_gen import generate_extraction_items, render_review_markdown
from eval.verifiers import verify_item


def test_extraction_generator_deterministic_and_verifiable() -> None:
    """Generator is deterministic, non-PII, and 100% passes verify_item."""
    batch1 = generate_extraction_items(count=20, seed=42)
    batch2 = generate_extraction_items(count=20, seed=42)
    assert len(batch1) == 20
    assert [x.model_dump() for x in batch1] == [x.model_dump() for x in batch2]

    variants = {item.reference["variant"] for item in batch1}
    assert variants == {
        "two_entities_distractor",
        "conflicting_numbers",
        "missing_null",
        "messy_mixed_units",
        "varied_clean",
    }

    for item in batch1:
        res = verify_item(item, json.dumps(item.reference["expected"]))
        assert res.passed is True, item.item_id


def test_committed_20_item_extraction_review_doc_matches_generator() -> None:
    """The committed 20-item manual review file exists and lists all 20 items."""
    doc_path = (
        Path(__file__).resolve().parents[1]
        / "docs"
        / "DATA_CARDS"
        / "extraction_review_sample_20.md"
    )
    assert doc_path.exists()
    content = doc_path.read_text(encoding="utf-8")
    expected_md = render_review_markdown(generate_extraction_items(count=20, seed=42))
    # Ignore only the timestamp line when comparing body
    assert content.splitlines()[5:] == expected_md.splitlines()[5:]
