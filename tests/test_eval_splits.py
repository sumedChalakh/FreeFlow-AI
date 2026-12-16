"""Tests for deterministic frozen dataset splitting and SHA-256 verification (P13-T2)."""

from pathlib import Path

import pytest

from eval.offline_seed import (
    DEFAULT_OFFLINE_SEED_DIR,
    build_offline_seed_items,
    materialize_offline_seed,
)
from eval.schema import EvalItem
from eval.splits import assign_splits, freeze_splits, load_and_verify_split, verify_manifest


def test_splits_are_deterministic_stratified_and_group_isolated() -> None:
    """Same seed reproduces identical splits; group_ids never leak across splits."""
    base_items = build_offline_seed_items()
    # Add a duplicate group variation to confirm group isolation
    dup = EvalItem(
        item_id="seed-m1-paraphrase",
        source_dataset="freeflow-offline-seed",
        source_id="m1-p",
        group_id="seed-math:m1",
        task_family="math",
        prompt="Paraphrase of m1",
        reference={"answer": "8"},
        license="MIT",
    )
    items = [*base_items, dup]

    s1 = assign_splits(items, seed=42)
    s2 = assign_splits(items, seed=42)
    assert [x.item_id for x in s1["train"]] == [x.item_id for x in s2["train"]]
    assert [x.item_id for x in s1["dev"]] == [x.item_id for x in s2["dev"]]
    assert [x.item_id for x in s1["test"]] == [x.item_id for x in s2["test"]]

    # Verify group_id disjointness across all splits
    groups_by_split = {name: {item.group_id for item in lst} for name, lst in s1.items()}
    assert groups_by_split["train"].isdisjoint(groups_by_split["dev"])
    assert groups_by_split["train"].isdisjoint(groups_by_split["test"])
    assert groups_by_split["dev"].isdisjoint(groups_by_split["test"])


def test_freeze_splits_and_tamper_detection(tmp_path: Path) -> None:
    """Modifying a frozen split file must fail SHA-256 manifest verification."""
    items = build_offline_seed_items()
    manifest = freeze_splits(items, tmp_path, seed=42)
    assert manifest.total_items == 25
    assert sum(manifest.split_counts.values()) == 25
    assert all(len(h) == 64 for h in manifest.sha256.values())

    verified = verify_manifest(tmp_path)
    assert verified.sha256 == manifest.sha256
    test_items = load_and_verify_split(tmp_path, "test")
    assert len(test_items) == manifest.split_counts["test"]

    # Tamper with test.jsonl -> must raise ValueError
    test_path = tmp_path / "test.jsonl"
    test_path.write_text(test_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="integrity check failed"):
        load_and_verify_split(tmp_path, "test")


def test_committed_offline_seed_manifest_is_valid() -> None:
    """Committed data/eval_offline_seed splits must pass SHA-256 manifest check."""
    manifest = verify_manifest(DEFAULT_OFFLINE_SEED_DIR)
    assert manifest.seed == 42
    assert manifest.total_items == 25
    assert set(manifest.split_counts.keys()) == {"train", "dev", "test"}


def test_materialize_offline_seed_writes_reproducibly(tmp_path: Path) -> None:
    """Materializing offline seed twice produces identical SHA-256 digests."""
    d1 = tmp_path / "run1"
    d2 = tmp_path / "run2"
    m1 = materialize_offline_seed(d1, seed=42)
    m2 = materialize_offline_seed(d2, seed=42)
    assert m1.sha256 == m2.sha256
