"""Deterministic dataset splitting and SHA-256 frozen manifest verification (P13-T2)."""

from __future__ import annotations

import hashlib
import json
import time
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .schema import EvalItem, SplitName


class SplitRatios(BaseModel):
    """Stratified train/dev/test split proportions."""

    model_config = ConfigDict(extra="forbid")

    train: float = Field(default=0.70, gt=0.0, lt=1.0)
    dev: float = Field(default=0.15, gt=0.0, lt=1.0)
    test: float = Field(default=0.15, gt=0.0, lt=1.0)

    @model_validator(mode="after")
    def _validate_sum(self) -> SplitRatios:
        total = self.train + self.dev + self.test
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"Split ratios must sum to 1.0, got {total:.6f}")
        return self


class SplitManifest(BaseModel):
    """Immutable hash-verified manifest for frozen train/dev/test JSONL files."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0"
    seed: int = 42
    ratios: SplitRatios = Field(default_factory=SplitRatios)
    total_items: int = Field(ge=0)
    split_counts: dict[SplitName, int]
    task_counts_by_split: dict[SplitName, dict[str, int]]
    sha256: dict[SplitName, str]
    created_at: str


def sha256_file(path: Path) -> str:
    """Return hex SHA-256 digest of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _group_order_key(seed: int, group_id: str) -> str:
    return hashlib.sha256(f"{seed}:{group_id}".encode()).hexdigest()


def assign_splits(
    items: Sequence[EvalItem],
    *,
    seed: int = 42,
    ratios: SplitRatios | None = None,
) -> dict[SplitName, list[EvalItem]]:
    """Assign items to train/dev/test deterministically, stratified by task_family and group_id."""
    active_ratios = ratios or SplitRatios()
    by_task: dict[str, dict[str, list[EvalItem]]] = defaultdict(lambda: defaultdict(list))
    for item in items:
        by_task[item.task_family][item.group_id].append(item)

    result: dict[SplitName, list[EvalItem]] = {"train": [], "dev": [], "test": []}

    for task_family in sorted(by_task):
        groups_map = by_task[task_family]
        ordered_groups = sorted(
            groups_map.keys(),
            key=lambda gid: _group_order_key(seed, gid),
        )
        n = len(ordered_groups)
        if n == 0:
            continue
        if n >= 3:
            n_train = max(1, round(n * active_ratios.train))
            n_dev = max(1, round(n * active_ratios.dev))
            if n_train + n_dev >= n:
                n_train = max(1, n - 2)
                n_dev = 1
        elif n == 2:
            n_train, n_dev = 1, 0
        else:
            n_train, n_dev = 1, 0

        split_groups: dict[SplitName, list[str]] = {
            "train": ordered_groups[:n_train],
            "dev": ordered_groups[n_train : n_train + n_dev],
            "test": ordered_groups[n_train + n_dev :],
        }
        for split_name, gids in split_groups.items():
            for gid in gids:
                for item in sorted(groups_map[gid], key=lambda x: x.item_id):
                    result[split_name].append(item.model_copy(update={"split": split_name}))

    for split_name in result:
        result[split_name].sort(key=lambda x: x.item_id)
    return result


def freeze_splits(
    items: Sequence[EvalItem],
    output_dir: Path,
    *,
    seed: int = 42,
    ratios: SplitRatios | None = None,
) -> SplitManifest:
    """Write frozen train/dev/test JSONL files and SHA-256 manifest to output_dir."""
    active_ratios = ratios or SplitRatios()
    assigned = assign_splits(items, seed=seed, ratios=active_ratios)
    output_dir.mkdir(parents=True, exist_ok=True)

    split_counts: dict[SplitName, int] = {}
    task_counts_by_split: dict[SplitName, dict[str, int]] = {}
    hashes: dict[SplitName, str] = {}

    for split_name in ("train", "dev", "test"):
        split_key: SplitName = split_name
        split_items = assigned[split_key]
        out_path = output_dir / f"{split_key}.jsonl"
        lines = [item.model_dump_json() for item in split_items]
        payload = ("\n".join(lines) + "\n") if lines else ""
        # Enforce LF newlines so frozen SHA-256 digests match identically across OSes
        out_path.write_bytes(payload.encode("utf-8"))

        hashes[split_key] = sha256_file(out_path)
        split_counts[split_key] = len(split_items)
        tcounts: dict[str, int] = defaultdict(int)
        for item in split_items:
            tcounts[item.task_family] += 1
        task_counts_by_split[split_key] = dict(sorted(tcounts.items()))

    manifest = SplitManifest(
        seed=seed,
        ratios=active_ratios,
        total_items=sum(split_counts.values()),
        split_counts=split_counts,
        task_counts_by_split=task_counts_by_split,
        sha256=hashes,
        created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    )
    (output_dir / "manifest.json").write_bytes(
        (manifest.model_dump_json(indent=2) + "\n").encode("utf-8")
    )
    return manifest


def verify_manifest(split_dir: Path) -> SplitManifest:
    """Verify train/dev/test files match the recorded SHA-256 digests in manifest.json."""
    manifest_path = split_dir / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"Missing split manifest: {manifest_path}")
    manifest = SplitManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    for split_name in ("train", "dev", "test"):
        split_key: SplitName = split_name
        split_path = split_dir / f"{split_key}.jsonl"
        if not split_path.exists():
            raise FileNotFoundError(f"Missing frozen split file: {split_path}")
        actual = sha256_file(split_path)
        expected = manifest.sha256[split_key]
        if actual != expected:
            raise ValueError(
                f"Frozen split integrity check failed for {split_key}: "
                f"expected sha256={expected}, got {actual}"
            )
    return manifest


def load_and_verify_split(split_dir: Path, split: SplitName) -> list[EvalItem]:
    """Verify frozen manifest integrity and return items for the requested split."""
    verify_manifest(split_dir)
    split_path = split_dir / f"{split}.jsonl"
    items: list[EvalItem] = []
    for line in split_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            items.append(EvalItem.model_validate(json.loads(line)))
    return items
