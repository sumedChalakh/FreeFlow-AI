"""Canonical data schemas for FreeFlow AI evaluation datasets and artifacts (P13-T1)."""

from __future__ import annotations

import hashlib
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

TaskFamily = Literal[
    "math",
    "code",
    "extraction",
    "classification",
    "instruction_following",
]

SplitName = Literal["train", "dev", "test"]


class EvalItem(BaseModel):
    """Single verifiable evaluation prompt item with deterministic ground truth."""

    model_config = ConfigDict(extra="forbid")

    item_id: str = Field(min_length=1)
    source_dataset: str = Field(min_length=1)
    source_id: str = Field(min_length=1)
    group_id: str = Field(min_length=1)
    task_family: TaskFamily
    prompt: str = Field(min_length=1)
    system_prompt: str | None = None
    reference: dict[str, Any]
    license: str = Field(min_length=1)
    split: SplitName | None = None

    def prompt_sha256(self) -> str:
        """Compute deterministic SHA-256 over system_prompt and prompt text."""
        combined = f"{self.system_prompt or ''}\n---\n{self.prompt}"
        return hashlib.sha256(combined.encode("utf-8")).hexdigest()
