"""Deterministic offline seed evaluation set (25 MIT items across 5 task families).

Used strictly for offline verification of split freezing (P13-T2), verifiers
(P13-T5), and local/mock collection (P13-T4) while P13-T3 full dataset sizing
remains blocked on live hosted provider keys and quota verification.
"""

from __future__ import annotations

from pathlib import Path

from .schema import EvalItem
from .splits import SplitManifest, freeze_splits

DEFAULT_OFFLINE_SEED_DIR = Path(__file__).resolve().parents[1] / "data" / "eval_offline_seed"


def build_offline_seed_items() -> list[EvalItem]:
    """Return 25 deterministic, self-contained evaluation items (5 per task family)."""
    items: list[EvalItem] = []

    # 1. Math (5 items)
    math_cases = [
        (
            "m1",
            "A store sells notebooks for $3 each. Mia buys 4 notebooks and pays with a $20 "
            "bill. How much change does she receive? Give the final number.",
            "8",
        ),
        (
            "m2",
            "A train travels at 60 km/h for 2.5 hours. How many kilometers does it travel? "
            "Give the final number.",
            "150",
        ),
        (
            "m3",
            "Sam had 48 stickers. He gave 15 to a friend and bought 12 more. How many stickers "
            "does he have now? Give the final number.",
            "45",
        ),
        (
            "m4",
            "A baker packs 6 muffins per box. How many full boxes are needed for 54 muffins? "
            "Give the final number.",
            "9",
        ),
        (
            "m5",
            "If 5 pencils cost 35 cents, how many cents do 8 pencils cost? Give the final number.",
            "56",
        ),
    ]
    for sid, prompt, ans in math_cases:
        items.append(
            EvalItem(
                item_id=f"seed-{sid}",
                source_dataset="freeflow-offline-seed",
                source_id=sid,
                group_id=f"seed-math:{sid}",
                task_family="math",
                prompt=prompt,
                reference={"answer": ans},
                license="MIT",
            )
        )

    # 2. Code generation (5 items)
    code_cases = [
        (
            "c1",
            "Write a Python function `add_two(a, b)` that returns the sum of `a` and `b`.",
            ["assert add_two(2, 3) == 5", "assert add_two(-1, 1) == 0"],
        ),
        (
            "c2",
            "Write a Python function `is_even(n)` that returns True if integer `n` is even, "
            "else False.",
            ["assert is_even(4) is True", "assert is_even(7) is False"],
        ),
        (
            "c3",
            "Write a Python function `reverse_words(text)` that reverses the order of "
            "space-separated words.",
            [
                "assert reverse_words('hello world') == 'world hello'",
                "assert reverse_words('a b c') == 'c b a'",
            ],
        ),
        (
            "c4",
            "Write a Python function `clamp(x, low, high)` returning `x` clamped to `[low, high]`.",
            [
                "assert clamp(5, 0, 10) == 5",
                "assert clamp(-3, 0, 10) == 0",
                "assert clamp(20, 0, 10) == 10",
            ],
        ),
        (
            "c5",
            "Write a Python function `count_vowels(s)` returning the count of ASCII vowels "
            "(a,e,i,o,u case-insensitive) in `s`.",
            ["assert count_vowels('FreeFlow') == 3", "assert count_vowels('xyz') == 0"],
        ),
    ]
    for sid, prompt, tests in code_cases:
        items.append(
            EvalItem(
                item_id=f"seed-{sid}",
                source_dataset="freeflow-offline-seed",
                source_id=sid,
                group_id=f"seed-code:{sid}",
                task_family="code",
                prompt=prompt,
                reference={"test_list": tests, "timeout_seconds": 3.0, "sandbox": "subprocess"},
                license="MIT",
            )
        )

    # 3. Structured extraction (5 items)
    extraction_cases = [
        (
            "e1",
            "Extract JSON with keys `name` (str) and `count` (int) from: "
            "'Order placed by Priya for 4 keyboards.'",
            {"name": "Priya", "count": 4},
        ),
        (
            "e2",
            "Extract JSON with keys `city` (str) and `temp_c` (int) from: "
            "'Weather report for Pune: 29 C and clear.'",
            {"city": "Pune", "temp_c": 29},
        ),
        (
            "e3",
            "Extract JSON with keys `ticket` (str) and `urgent` (bool) from: "
            "'Incident INC-402 flagged as urgent=true by triage.'",
            {"ticket": "INC-402", "urgent": True},
        ),
        (
            "e4",
            "Extract JSON with keys `port` (int) and `host` (str) from: "
            "'Service listens on host 127.0.0.1 and port 8000.'",
            {"host": "127.0.0.1", "port": 8000},
        ),
        (
            "e5",
            "Extract JSON with keys `item` (str) and `qty` (int) from: "
            "'Warehouse logged 12 cables in bin B.'",
            {"item": "cables", "qty": 12},
        ),
    ]
    for sid, prompt, expected in extraction_cases:
        items.append(
            EvalItem(
                item_id=f"seed-{sid}",
                source_dataset="freeflow-offline-seed",
                source_id=sid,
                group_id=f"seed-extract:{sid}",
                task_family="extraction",
                prompt=prompt,
                reference={"expected": expected},
                license="MIT",
            )
        )

    # 4. Classification (5 items)
    cls_labels = ["billing", "technical_support", "account_access", "shipping"]
    cls_cases = [
        ("k1", "I was charged twice on my monthly invoice.", "billing"),
        ("k2", "The desktop app crashes with a timeout error on startup.", "technical_support"),
        ("k3", "I forgot my password and my reset email never arrived.", "account_access"),
        ("k4", "Tracking says my parcel has been stuck at customs for three days.", "shipping"),
        ("k5", "Please update my credit card expiration date.", "billing"),
    ]
    for sid, utterance, label in cls_cases:
        items.append(
            EvalItem(
                item_id=f"seed-{sid}",
                source_dataset="freeflow-offline-seed",
                source_id=sid,
                group_id=f"seed-cls:{sid}",
                task_family="classification",
                prompt=(
                    f"Classify the customer message into exactly one label from {cls_labels}. "
                    f"Reply with ONLY the label.\nMessage: {utterance}"
                ),
                reference={"label": label, "allowed_labels": cls_labels},
                license="MIT",
            )
        )

    # 5. Instruction following (5 items)
    if_cases = [
        (
            "i1",
            "List exactly 3 bullet points starting with '- ' naming colors. "
            "Do not include the word 'blue'.",
            {"exact_bullets": 3, "forbidden_substrings": ["blue"]},
        ),
        (
            "i2",
            "Respond with valid JSON only containing key 'status'. Do not add any markdown fences.",
            {"json_only": True, "required_substrings": ["status"], "forbidden_substrings": ["```"]},
        ),
        (
            "i3",
            "Write between 5 and 15 words about water, and include the exact word 'clear'.",
            {"min_words": 5, "max_words": 15, "required_substrings": ["clear"]},
        ),
        (
            "i4",
            "Reply in ALL UPPERCASE with one greeting containing 'HELLO'.",
            {"uppercase_only": True, "required_substrings": ["HELLO"]},
        ),
        (
            "i5",
            "Output exactly 2 lines mentioning 'local' on the first line and 'router' anywhere.",
            {"exact_lines": 2, "required_substrings": ["local", "router"]},
        ),
    ]
    for sid, prompt, constraints in if_cases:
        items.append(
            EvalItem(
                item_id=f"seed-{sid}",
                source_dataset="freeflow-offline-seed",
                source_id=sid,
                group_id=f"seed-if:{sid}",
                task_family="instruction_following",
                prompt=prompt,
                reference={"constraints": constraints},
                license="MIT",
            )
        )

    return items


def materialize_offline_seed(output_dir: Path | None = None, *, seed: int = 42) -> SplitManifest:
    """Freeze the 25-item offline seed set into train/dev/test JSONL + SHA-256 manifest."""
    target = output_dir or DEFAULT_OFFLINE_SEED_DIR
    return freeze_splits(build_offline_seed_items(), target, seed=seed)


if __name__ == "__main__":
    manifest = materialize_offline_seed()
    print(f"Materialized offline seed splits: {manifest.split_counts}")
