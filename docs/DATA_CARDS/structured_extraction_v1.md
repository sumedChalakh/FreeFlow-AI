# Data card — Structured Extraction v1 (`freeflow-extraction-v1`)

**Last updated:** 2026-12-16T19:54:33+05:30  
**Accessed:** 2026-12-16  
**Task family:** `extraction`

## Source and license
- **Source:** Project-authored deterministic synthetic generator (`eval/extraction_gen.py`)
- **License:** MIT License (same as FreeFlow AI repository)
- **Size:** Configurable deterministic sample generation from fixed seed (`42`), zero user or private data.
- **Manual quality-check gate:** Before scaling this family, inspect the 20-item review sample in [`extraction_review_sample_20.md`](extraction_review_sample_20.md) (`uv run python -m eval.extraction_gen --count 20 --seed 42 --write-review-md docs/DATA_CARDS/extraction_review_sample_20.md`) and record owner approval.

## Use in FreeFlow AI
- Tests structured JSON extraction across five schemas using five explicit harder variants (`two_entities_distractor`, `conflicting_numbers`, `missing_null`, `messy_mixed_units`, and `varied_clean`) under an explicit required-key JSON schema where missing values must serialize as JSON `null`.

## Verification rule
- Strip optional Markdown code fences cleanly only if parseable as a single JSON object, validate exact required schema keys (rejecting both missing and unexpected keys) and strict types (`str`, `int`, `float`, `bool`, `null`, `list`), and assert normalized field-by-field exact equality against the known ground-truth object.

## Known issues & caveats
- Synthetic templates have bounded linguistic diversity compared to real enterprise documents; extraction errors typically arise from missed fields, type mismatches (string vs. integer), or prose wrapping around JSON.
- Attribution is strictly deterministic from synthetic non-PII templates (fake example names/domains only).
