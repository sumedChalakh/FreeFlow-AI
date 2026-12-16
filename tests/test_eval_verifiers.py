"""Unit and adversarial tests for all 5 deterministic task verifiers (P13-T5)."""

from eval.offline_seed import build_offline_seed_items
from eval.schema import EvalItem
from eval.verifiers import (
    verify_classification,
    verify_code,
    verify_extraction,
    verify_instruction_following,
    verify_item,
    verify_math,
)


def test_math_verifier_normal_and_adversarial() -> None:
    """Accept varied valid formatting; reject wrong final answers that contain right digits."""
    ref = {"answer": "1250"}
    assert verify_math("1,250", ref).passed is True
    assert verify_math("The answer is \\boxed{$1,250.00}.", ref).passed is True
    assert verify_math("Step 1: 1200 + 50\n#### 1250", ref).passed is True

    # Adversarial: right number in reasoning, wrong final #### number
    wrong_final = verify_math("Not 1250, wait actually #### 1251", ref)
    assert wrong_final.passed is False
    assert wrong_final.score == 0.0

    # Fractions match decimals cleanly
    assert verify_math("3/2", {"answer": "1.5"}).passed is True
    assert verify_math("No numbers here!", ref).passed is False


def test_code_verifier_normal_timeout_and_failures() -> None:
    """Verify valid fenced/unfenced Python passes and infinite loops/wrong outputs fail."""
    ref = {
        "test_list": ["assert add_two(2, 3) == 5", "assert add_two(-1, 1) == 0"],
        "timeout_seconds": 0.5,
    }
    good = "```python\ndef add_two(a, b):\n    return a + b\n```"
    assert verify_code(good, ref).passed is True

    # Adversarial: hardcoded wrong implementation
    bad = "def add_two(a, b):\n    return 5"
    assert verify_code(bad, ref).passed is False

    # Adversarial: infinite loop must be killed by timeout without hanging pytest
    infinite = "def add_two(a, b):\n    while True:\n        pass"
    res_timeout = verify_code(infinite, ref)
    assert res_timeout.passed is False
    assert "timeout" in res_timeout.reason


def test_extraction_verifier_strict_types_and_fences() -> None:
    """Accept clean/fenced JSON matching exact types; reject wrong types or wrapped prose."""
    ref = {"expected": {"name": "Priya", "count": 4, "urgent": True}}

    assert verify_extraction('{"name": "Priya", "count": 4, "urgent": true}', ref).passed is True
    assert (
        verify_extraction('```json\n{"name": "Priya", "count": 4, "urgent": true}\n```', ref).passed
        is True
    )

    # Adversarial: string "4" instead of int 4, or int 1 instead of bool True
    assert verify_extraction('{"name": "Priya", "count": "4", "urgent": true}', ref).passed is False
    assert verify_extraction('{"name": "Priya", "count": 4, "urgent": 1}', ref).passed is False
    # Adversarial: missing key or wrapped prose
    assert verify_extraction('{"name": "Priya", "count": 4}', ref).passed is False
    assert (
        verify_extraction('Sure! {"name": "Priya", "count": 4, "urgent": true}', ref).passed
        is False
    )


def test_classification_verifier_rejects_hedging_and_unknown_labels() -> None:
    """Accept normalized canonical label; reject hedging across multiple labels."""
    ref = {
        "label": "technical_support",
        "allowed_labels": ["billing", "technical_support", "account_access", "shipping"],
    }
    assert verify_classification("technical_support", ref).passed is True
    assert verify_classification("Label: technical-support.", ref).passed is True
    assert verify_classification("billing", ref).passed is False

    # Adversarial: hedging mentions both technical_support and billing
    hedged = verify_classification("It could be technical_support or billing.", ref)
    assert hedged.passed is False
    assert "ambiguous" in hedged.reason


def test_instruction_following_verifier_constraints() -> None:
    """Check every programmatic constraint including json_only, bullets, case, and words."""
    ref = {
        "constraints": {
            "exact_bullets": 3,
            "forbidden_substrings": ["blue"],
            "required_substrings": ["red"],
        }
    }
    assert verify_instruction_following("- red\n- green\n- yellow", ref).passed is True
    # Case-insensitive forbidden check catches "BLUE"
    assert verify_instruction_following("- red\n- BLUE\n- yellow", ref).passed is False
    # Wrong bullet count fails
    assert verify_instruction_following("- red\n- green", ref).passed is False

    json_ref = {"constraints": {"json_only": True, "forbidden_substrings": ["```"]}}
    assert verify_instruction_following('{"status": "ok"}', json_ref).passed is True
    assert verify_instruction_following('```json\n{"status": "ok"}\n```', json_ref).passed is False

    upper_ref = {"constraints": {"uppercase_only": True, "required_substrings": ["HELLO"]}}
    assert verify_instruction_following("HELLO WORLD", upper_ref).passed is True
    assert verify_instruction_following("HELLO world", upper_ref).passed is False


def test_verify_item_dispatches_all_offline_seed_families() -> None:
    """Verify verify_item handles every task_family from the offline seed cleanly."""
    items = build_offline_seed_items()
    by_family = {item.task_family: item for item in items}
    assert len(by_family) == 5

    # Check math failure on empty string across every family
    for item in items:
        assert isinstance(item, EvalItem)
        assert verify_item(item, "").passed is False
