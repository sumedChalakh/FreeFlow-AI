# Data card — IFEval (`google/IFEval`)

**Last updated:** 2026-12-16T19:26:00+05:30  
**Accessed:** 2026-12-16  
**Task family:** `instruction_following`

## Source and license
- **Source URL:** https://huggingface.co/datasets/google/IFEval
- **License:** Apache-2.0
- **Upstream size:** 541 instruction-following prompts with machine-checkable constraint specifications.

## Use in FreeFlow AI
- Evaluates strict instruction compliance (exact word/sentence bounds, forbidden/required substrings, strict JSON-only output, bullet count, uppercase/lowercase or regex constraints) without needing a subjective LLM judge.

## Verification rule
- Deterministic Python constraint evaluators checking every constraint spec attached to the item (`min_words`, `max_words`, `required_substrings`, `forbidden_substrings`, `exact_bullets`, `json_only`, `regex_match`). An item passes iff all attached constraints evaluate `True`.

## Known issues & caveats
- Upstream `IFEval` contains 541 prompts total, so it represents a focused slice alongside larger families (`gsm8k`, `banking77`).
- Small models frequently add conversational preambles ("Sure, here is...") that violate strict `json_only` or `forbidden_substrings` constraints — a real routing signal.
