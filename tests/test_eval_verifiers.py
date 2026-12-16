"""Unit and adversarial tests for all 5 deterministic task verifiers (P13-T5)."""

import subprocess
from unittest.mock import patch

from eval.offline_seed import build_offline_seed_items
from eval.schema import EvalItem
from eval.verifiers import (
    build_docker_exec_command,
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
    assert verify_code(good, ref, sandbox_mode="subprocess").passed is True

    # Adversarial: hardcoded wrong implementation
    bad = "def add_two(a, b):\n    return 5"
    assert verify_code(bad, ref, sandbox_mode="subprocess").passed is False

    # Adversarial: infinite loop must be killed by timeout without hanging pytest
    infinite = "def add_two(a, b):\n    while True:\n        pass"
    res_timeout = verify_code(infinite, ref, sandbox_mode="subprocess")
    assert res_timeout.passed is False
    assert "timeout" in res_timeout.reason


def test_code_verifier_defaults_to_hardened_docker_for_non_seed_items() -> None:
    """Non-seed code tasks enforce hardened Docker flags and never fall back to python -I."""
    mbpp_item = EvalItem(
        item_id="mbpp-1",
        source_dataset="google-research-datasets/mbpp",
        source_id="1",
        group_id="mbpp:1",
        task_family="code",
        prompt="Write fn",
        reference={"test_list": ["assert fn() == 1"], "timeout_seconds": 3.0},
        license="CC-BY-4.0",
    )

    seen_cmd: list[str] = []

    def _fake_ok(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        seen_cmd.extend(cmd)
        return subprocess.CompletedProcess(cmd, returncode=0, stdout="", stderr="")

    with patch("eval.verifiers.subprocess.run", side_effect=_fake_ok):
        res = verify_item(mbpp_item, "def fn():\n    return 1")

    assert res.passed is True
    expected = build_docker_exec_command()
    assert seen_cmd == expected
    assert "--network" in seen_cmd and "none" in seen_cmd
    assert "--read-only" in seen_cmd
    assert "--cpus" in seen_cmd
    assert "--memory" in seen_cmd
    assert "--pids-limit" in seen_cmd
    assert "--security-opt" in seen_cmd and "no-new-privileges" in seen_cmd

    # Docker daemon unavailable (exit 125) or missing executable -> fails honestly, no host fallback
    with patch(
        "eval.verifiers.subprocess.run",
        return_value=subprocess.CompletedProcess(expected, 125, "", "docker daemon not running"),
    ):
        err_res = verify_item(mbpp_item, "def fn():\n    return 1")
    assert err_res.passed is False
    assert "docker_sandbox_unavailable" in err_res.reason

    with patch("eval.verifiers.subprocess.run", side_effect=FileNotFoundError):
        miss_res = verify_item(mbpp_item, "def fn():\n    return 1")
    assert miss_res.passed is False
    assert "docker_sandbox_unavailable" in miss_res.reason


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
    # Adversarial: missing key, unexpected extra key, or wrapped prose
    assert verify_extraction('{"name": "Priya", "count": 4}', ref).passed is False
    assert (
        verify_extraction('{"name": "Priya", "count": 4, "urgent": true, "extra": 1}', ref).passed
        is False
    )
    assert (
        verify_extraction('Sure! {"name": "Priya", "count": 4, "urgent": true}', ref).passed
        is False
    )


def test_extraction_verifier_harder_variants() -> None:
    """Verify null fields, distractor rejection, conflicting updates, and mixed-unit checks."""
    # 1. Missing field must be JSON null (None), never "", 0, or "null" string
    null_ref = {
        "expected": {"ticket": "TKT-1102", "severity": "high", "retries": None, "resolved": False}
    }
    assert (
        verify_extraction(
            '{"ticket": "TKT-1102", "severity": "high", "retries": null, "resolved": false}',
            null_ref,
        ).passed
        is True
    )
    assert (
        verify_extraction(
            '{"ticket": "TKT-1102", "severity": "high", "retries": 0, "resolved": false}',
            null_ref,
        ).passed
        is False
    )
    assert (
        verify_extraction(
            '{"ticket": "TKT-1102", "severity": "high", "retries": "null", "resolved": false}',
            null_ref,
        ).passed
        is False
    )

    # 2. Two entities distractor: choosing ignored entity fails
    distractor_ref = {
        "expected": {"ticket": "TKT-2089", "severity": "high", "retries": 2, "resolved": False}
    }
    assert (
        verify_extraction(
            '{"ticket": "TKT-1001", "severity": "low", "retries": 9, "resolved": true}',
            distractor_ref,
        ).passed
        is False
    )

    # 3. Conflicting numbers: choosing draft/old number instead of revised number fails
    conflict_ref = {
        "expected": {
            "customer": "Aarav Studio",
            "item": "USB-C dock",
            "quantity": 6,
            "unit_price_usd": 49.5,
        }
    }
    assert (
        verify_extraction(
            '{"customer": "Aarav Studio", "item": "USB-C dock", '
            '"quantity": 10, "unit_price_usd": 55.0}',
            conflict_ref,
        ).passed
        is False
    )

    # 4. Messy phrasing / mixed units (e.g. "2 hr 15 mins" -> 135 minutes)
    mixed_ref = {
        "expected": {
            "title": "Sprint Triage",
            "date": "2026-03-11",
            "duration_minutes": 135,
            "online": True,
        }
    }
    assert (
        verify_extraction(
            '{"title": "Sprint Triage", "date": "2026-03-11", '
            '"duration_minutes": 135, "online": true}',
            mixed_ref,
        ).passed
        is True
    )
    assert (
        verify_extraction(
            '{"title": "Sprint Triage", "date": "2026-03-11", '
            '"duration_minutes": 2.25, "online": true}',
            mixed_ref,
        ).passed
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
