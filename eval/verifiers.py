"""Deterministic programmatic verifiers for all 5 evaluation task families (P13-T5).

No model-as-judge calls are used here. Code execution runs inside an isolated
temporary subprocess with stripped environment variables and a hard timeout.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from .schema import EvalItem

_NUM_RE = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?(?:/\d+)?")
_FENCE_RE = re.compile(r"```(?:[a-zA-Z0-9_+-]+)?\s*\n(.*?)\n```", re.DOTALL)
DOCKER_CODE_IMAGE = "python:3.12-slim"


def build_docker_exec_command(image: str = DOCKER_CODE_IMAGE) -> list[str]:
    """Return hardened Docker command (no network, read-only FS, CPU/RAM/PID caps)."""
    return [
        "docker",
        "run",
        "--rm",
        "--network",
        "none",
        "--read-only",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,size=16m",
        "--cpus",
        "0.5",
        "--memory",
        "128m",
        "--pids-limit",
        "64",
        "--security-opt",
        "no-new-privileges",
        "-i",
        image,
        "python",
        "-I",
        "-",
    ]


class VerificationResult(BaseModel):
    """Deterministic outcome from evaluating a single model response."""

    model_config = ConfigDict(extra="forbid")

    passed: bool
    score: float
    reason: str
    extracted: Any = None


def _parse_decimal(raw: str) -> Decimal | None:
    cleaned = raw.strip().replace(",", "").lstrip("$€£₹").rstrip(".")
    if not cleaned:
        return None
    if "/" in cleaned:
        parts = cleaned.split("/")
        if len(parts) != 2:
            return None
        try:
            num = Decimal(parts[0].strip())
            den = Decimal(parts[1].strip())
            if den == 0:
                return None
            return num / den
        except InvalidOperation:
            return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def _extract_math_candidate(text: str) -> str | None:
    if not text.strip():
        return None
    if "####" in text:
        after = text.split("####")[-1]
        m = _NUM_RE.search(after)
        if m:
            return m.group(0)
    boxed = re.findall(r"\\boxed\{([^{}]+)\}", text)
    if boxed:
        m = _NUM_RE.search(boxed[-1])
        if m:
            return m.group(0)
    matches = _NUM_RE.findall(text)
    return matches[-1] if matches else None


def verify_math(answer_text: str, reference: dict[str, Any]) -> VerificationResult:
    """Verify final numeric match against reference['answer']."""
    expected_raw = str(reference.get("answer", "")).strip()
    expected = _parse_decimal(expected_raw)
    if expected is None:
        return VerificationResult(passed=False, score=0.0, reason="invalid_reference_answer")

    candidate_raw = _extract_math_candidate(answer_text)
    if candidate_raw is None:
        return VerificationResult(passed=False, score=0.0, reason="no_numeric_answer_found")

    actual = _parse_decimal(candidate_raw)
    if actual is None:
        return VerificationResult(
            passed=False,
            score=0.0,
            reason="unparseable_numeric_answer",
            extracted=candidate_raw,
        )

    if abs(actual - expected) <= Decimal("1e-6"):
        return VerificationResult(
            passed=True,
            score=1.0,
            reason="exact_numeric_match",
            extracted=str(actual.normalize()),
        )
    return VerificationResult(
        passed=False,
        score=0.0,
        reason=f"numeric_mismatch: expected {expected_raw}, got {candidate_raw}",
        extracted=str(actual.normalize()),
    )


def _extract_code_block(text: str) -> str:
    stripped = text.strip()
    match = _FENCE_RE.search(stripped)
    if match:
        return match.group(1).strip()
    return stripped


def verify_code(
    answer_text: str,
    reference: dict[str, Any],
    *,
    sandbox_mode: Literal["docker", "subprocess"] = "docker",
) -> VerificationResult:
    """Execute generated Python code against test_list in Docker (or tiny-seed python -I)."""
    code = _extract_code_block(answer_text)
    if not code:
        return VerificationResult(passed=False, score=0.0, reason="empty_code")

    tests = reference.get("test_list", [])
    if not isinstance(tests, list) or not tests:
        return VerificationResult(passed=False, score=0.0, reason="missing_test_list")

    timeout = float(reference.get("timeout_seconds", 3.0))
    timeout = min(max(timeout, 0.2), 10.0)

    script_parts = [code, "", *tests]
    script_source = "\n".join(script_parts) + "\n"

    if sandbox_mode == "docker":
        cmd = build_docker_exec_command(str(reference.get("docker_image", DOCKER_CODE_IMAGE)))
        try:
            proc = subprocess.run(  # noqa: S603
                cmd,
                input=script_source,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except FileNotFoundError:
            return VerificationResult(
                passed=False,
                score=0.0,
                reason="docker_sandbox_unavailable: docker executable not found",
            )
        except subprocess.TimeoutExpired:
            return VerificationResult(
                passed=False,
                score=0.0,
                reason=f"execution_timeout_after_{timeout}s",
            )

        if proc.returncode == 0:
            return VerificationResult(passed=True, score=1.0, reason="all_assertions_passed")
        err_lines = (proc.stderr or proc.stdout or "").strip().splitlines()
        summary = err_lines[-1] if err_lines else f"exit_code_{proc.returncode}"
        if proc.returncode == 125:
            return VerificationResult(
                passed=False,
                score=0.0,
                reason=f"docker_sandbox_unavailable: {summary}",
            )
        return VerificationResult(passed=False, score=0.0, reason=f"test_failed: {summary}")

    safe_env = {"PATH": os.environ.get("PATH", ""), "PYTHONIOENCODING": "utf-8"}

    with tempfile.TemporaryDirectory() as tmpdir:
        script_path = Path(tmpdir) / "submission.py"
        script_path.write_text(script_source, encoding="utf-8")
        try:
            proc = subprocess.run(  # noqa: S603
                [sys.executable, "-I", str(script_path)],
                cwd=tmpdir,
                env=safe_env,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return VerificationResult(
                passed=False,
                score=0.0,
                reason=f"execution_timeout_after_{timeout}s",
            )

    if proc.returncode == 0:
        return VerificationResult(passed=True, score=1.0, reason="all_assertions_passed")
    err_tail = (proc.stderr or proc.stdout or "").strip().splitlines()
    summary = err_tail[-1] if err_tail else f"exit_code_{proc.returncode}"
    return VerificationResult(passed=False, score=0.0, reason=f"test_failed: {summary}")


def _extract_json_object(text: str) -> dict[str, Any] | None:
    stripped = text.strip()
    if stripped.startswith("```"):
        match = _FENCE_RE.fullmatch(stripped)
        if not match:
            return None
        stripped = match.group(1).strip()
    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, dict):
        return None
    return parsed


def _values_equal_strict_types(actual: Any, expected: Any) -> bool:
    if expected is None:
        return actual is None
    if isinstance(expected, bool):
        return isinstance(actual, bool) and actual is expected
    if isinstance(expected, int):
        return isinstance(actual, int) and not isinstance(actual, bool) and actual == expected
    if isinstance(expected, float):
        return (
            isinstance(actual, (int, float))
            and not isinstance(actual, bool)
            and abs(float(actual) - expected) <= 1e-6
        )
    if isinstance(expected, str):
        return isinstance(actual, str) and actual.strip() == expected.strip()
    if isinstance(expected, list):
        return (
            isinstance(actual, list)
            and len(actual) == len(expected)
            and all(_values_equal_strict_types(a, e) for a, e in zip(actual, expected, strict=True))
        )
    if isinstance(expected, dict):
        return (
            isinstance(actual, dict)
            and set(actual.keys()) == set(expected.keys())
            and all(_values_equal_strict_types(actual[k], expected[k]) for k in expected)
        )
    return bool(actual == expected)


def verify_extraction(answer_text: str, reference: dict[str, Any]) -> VerificationResult:
    """Validate JSON structure and exact typed field equality against reference['expected']."""
    expected = reference.get("expected")
    if not isinstance(expected, dict):
        return VerificationResult(passed=False, score=0.0, reason="invalid_reference_schema")

    parsed = _extract_json_object(answer_text)
    if parsed is None:
        return VerificationResult(passed=False, score=0.0, reason="invalid_or_non_object_json")

    missing = [k for k in expected if k not in parsed]
    if missing:
        return VerificationResult(
            passed=False,
            score=0.0,
            reason=f"missing_keys: {missing}",
            extracted=parsed,
        )

    extra = [k for k in parsed if k not in expected]
    if extra:
        return VerificationResult(
            passed=False,
            score=0.0,
            reason=f"unexpected_keys: {extra}",
            extracted=parsed,
        )

    mismatched = [k for k in expected if not _values_equal_strict_types(parsed[k], expected[k])]
    if mismatched:
        return VerificationResult(
            passed=False,
            score=0.0,
            reason=f"field_mismatch: {mismatched}",
            extracted=parsed,
        )

    return VerificationResult(
        passed=True,
        score=1.0,
        reason="exact_schema_match",
        extracted=parsed,
    )


def _normalize_label(text: str) -> str:
    cleaned = text.strip().strip("\"'`.,:;!?").lower()
    return re.sub(r"[\s-]+", "_", cleaned)


def verify_classification(answer_text: str, reference: dict[str, Any]) -> VerificationResult:
    """Verify discrete label match while rejecting hedging/multi-label outputs."""
    expected_raw = str(reference.get("label", "")).strip()
    expected = _normalize_label(expected_raw)
    if not expected:
        return VerificationResult(passed=False, score=0.0, reason="missing_reference_label")

    raw = answer_text.strip()
    if not raw:
        return VerificationResult(passed=False, score=0.0, reason="empty_response")

    # Strip an explicit 'Label:' or 'Answer:' prefix if present on single-line answer
    prefix_stripped = re.sub(r"^(?:label|category|answer)\s*:\s*", "", raw, flags=re.IGNORECASE)
    normalized = _normalize_label(prefix_stripped)

    allowed = reference.get("allowed_labels")
    if isinstance(allowed, list) and allowed:
        norm_allowed = {_normalize_label(str(lbl)): str(lbl) for lbl in allowed}
        if normalized in norm_allowed:
            return VerificationResult(
                passed=normalized == expected,
                score=1.0 if normalized == expected else 0.0,
                reason="exact_label_match" if normalized == expected else "wrong_label",
                extracted=normalized,
            )
        # Search prose text while keeping word boundaries separated from spaces/punctuation
        prose_norm = re.sub(r"[^a-z0-9]+", "_", prefix_stripped.lower()).strip("_")
        # Split into token-boundary-preserving form by keeping spaces around punctuation
        spaced_norm = re.sub(r"[^a-z0-9_]+", " ", prefix_stripped.lower())
        found = []
        for lbl in norm_allowed:
            lbl_spaced = lbl.replace("_", " ")
            pattern = rf"(?<![a-z0-9_])(?:{re.escape(lbl)}|{re.escape(lbl_spaced)})(?![a-z0-9_])"
            if re.search(pattern, spaced_norm):
                found.append(lbl)
        if not found and prose_norm in norm_allowed:
            found = [prose_norm]
        if len(found) > 1:
            return VerificationResult(
                passed=False,
                score=0.0,
                reason=f"ambiguous_multiple_labels: {sorted(found)}",
                extracted=found,
            )
        if len(found) == 1:
            chosen = found[0]
            return VerificationResult(
                passed=chosen == expected,
                score=1.0 if chosen == expected else 0.0,
                reason="extracted_label_match" if chosen == expected else "wrong_label",
                extracted=chosen,
            )
        return VerificationResult(
            passed=False,
            score=0.0,
            reason="no_allowed_label_found",
            extracted=normalized,
        )

    matched = normalized == expected
    return VerificationResult(
        passed=matched,
        score=1.0 if matched else 0.0,
        reason="exact_label_match" if matched else "wrong_label",
        extracted=normalized,
    )


def verify_instruction_following(answer_text: str, reference: dict[str, Any]) -> VerificationResult:
    """Verify programmatic constraints specified in reference['constraints']."""
    constraints = reference.get("constraints", {})
    if not isinstance(constraints, dict) or not constraints:
        return VerificationResult(passed=False, score=0.0, reason="missing_constraints")

    text = answer_text.strip()
    if not text:
        return VerificationResult(passed=False, score=0.0, reason="empty_response")

    failures: list[str] = []
    words = text.split()

    if "min_words" in constraints and len(words) < int(constraints["min_words"]):
        failures.append(f"min_words({len(words)}<{constraints['min_words']})")
    if "max_words" in constraints and len(words) > int(constraints["max_words"]):
        failures.append(f"max_words({len(words)}>{constraints['max_words']})")

    if "exact_lines" in constraints:
        non_empty_lines = [ln for ln in text.splitlines() if ln.strip()]
        if len(non_empty_lines) != int(constraints["exact_lines"]):
            failures.append(f"exact_lines({len(non_empty_lines)}!={constraints['exact_lines']})")

    if "exact_bullets" in constraints:
        bullets = [ln for ln in text.splitlines() if re.match(r"^\s*[-*]\s+\S+", ln)]
        if len(bullets) != int(constraints["exact_bullets"]):
            failures.append(f"exact_bullets({len(bullets)}!={constraints['exact_bullets']})")

    if constraints.get("json_only"):
        try:
            json.loads(text)
        except json.JSONDecodeError:
            failures.append("json_only_invalid")

    if constraints.get("uppercase_only"):
        has_alpha = any(ch.isalpha() for ch in text)
        if not has_alpha or text != text.upper():
            failures.append("uppercase_only_failed")

    for req in constraints.get("required_substrings", []):
        if str(req) not in text:
            failures.append(f"missing_required:{req}")

    lower_text = text.lower()
    for forb in constraints.get("forbidden_substrings", []):
        if str(forb).lower() in lower_text:
            failures.append(f"forbidden_present:{forb}")

    if "regex_match" in constraints and not re.search(str(constraints["regex_match"]), text):
        failures.append("regex_match_failed")

    if failures:
        return VerificationResult(
            passed=False,
            score=0.0,
            reason="; ".join(failures),
        )
    return VerificationResult(passed=True, score=1.0, reason="all_constraints_passed")


def verify_item(item: EvalItem, answer_text: str) -> VerificationResult:
    """Dispatch deterministic verification for any EvalItem task_family."""
    if item.task_family == "math":
        return verify_math(answer_text, item.reference)
    if item.task_family == "code":
        # Keep host python -I strictly restricted to the tiny MIT offline seed
        mode: Literal["docker", "subprocess"] = (
            "subprocess"
            if (
                item.source_dataset == "freeflow-offline-seed"
                and item.reference.get("sandbox") == "subprocess"
            )
            else "docker"
        )
        return verify_code(answer_text, item.reference, sandbox_mode=mode)
    if item.task_family == "extraction":
        return verify_extraction(answer_text, item.reference)
    if item.task_family == "classification":
        return verify_classification(answer_text, item.reference)
    return verify_instruction_following(answer_text, item.reference)
