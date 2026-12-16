# Data card — MBPP Sanitized (`google-research-datasets/mbpp`)

**Last updated:** 2026-12-16T19:26:00+05:30  
**Accessed:** 2026-12-16  
**Task family:** `code`

## Source and license
- **Source URL:** https://huggingface.co/datasets/google-research-datasets/mbpp
- **License:** CC-BY-4.0 (Creative Commons Attribution 4.0 International)
- **Upstream splits (`sanitized` config):** 427 hand-verified Python tasks (`120` train, `257` test, `43` validation, `7` prompt; `full` config contains ~974 tasks).

## Use in FreeFlow AI
- Short Python function synthesis problems checked via deterministic `assert` test cases.
- Only the `sanitized` subset (or explicitly vetted tasks) is used to avoid ambiguous function signatures present in the unsanitized `full` split.

## Verification rule
- Extract Python code block (or raw code), execute inside an isolated temporary subprocess with a strict timeout (default `3.0s`), stripped environment variables, and zero network access, running the problem's `test_list` assertions.

## Known issues & caveats
- Generated code runs untrusted model output: execution MUST stay isolated in a short-timeout subprocess over a temporary directory, never `exec()` in the main router process.
- Small models occasionally rename the required function unless the prompt specifies the exact entry-point signature extracted from the test assertions.
