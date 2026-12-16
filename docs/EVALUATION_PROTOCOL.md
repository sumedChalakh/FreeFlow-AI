# Evaluation protocol

**Last updated:** 2026-12-16T19:23:00+05:30  
**Status:** Active governance protocol for Phases 13–15. Must be read before preparing datasets, running collectors, or computing router evaluation metrics.

---

## 1. Core principles

1. **No test-set tuning:** The frozen `test` split is evaluated **only** when producing final Phase 15 reports or running a registered candidate promotion check (`P17-T4`). Feature selection, thresholds, prompt formatting, and hyperparameters are tuned exclusively on `train` and `dev`.
2. **Generated numbers only:** Every metric, accuracy rate, latency percentile, confidence interval, and simulated cost reported in [`RESUME_FACTS.md`](RESUME_FACTS.md) or `docs/RESULTS/` must be produced by a saved script from saved artifacts, recording git commit hash, seed, timestamp, and command.
3. **No private or user data:** Evaluation datasets use public, license-verified benchmarks or curated synthetic/public items documented in `docs/DATA_CARDS/`. Live user prompts are never placed into Phase 13 splits.
4. **Unknown stays unknown:** Missing token counts or unpriced hosted models remain `null` (`None`), never coerced to `0.0`.

---

## 2. Local-model vs. hosted-model simulated-cost rule

To prevent ambiguity between local laptop inference and hosted cloud APIs:

1. **Local models (`is_local=True`, e.g., `ollama:*`):**
   - Local inference incurs **$0.00 hosted API token cost** (`simulated_cost_usd = 0.0`) whenever `input_tokens` and `output_tokens` are known (and `None` / `unknown` if token counts are missing).
   - Hardware depreciation and electricity are excluded and never estimated as token dollars.
2. **Hosted models (e.g., `gemini:*`, `groq:*`, `openrouter:*`):**
   - Tracked as **simulated cost at published prices**: `(input_tokens * input_per_1m_usd + output_tokens * output_per_1m_usd) / 1_000_000.0` using official pricing URLs and access dates stored in [`config/prices.json`](../config/prices.json).
   - Free-tier quotas cost `$0` out-of-pocket during collection, so reports always label API dollar figures **"simulated cost at published prices"**.
   - Any hosted model absent from `config/prices.json` (or missing token usage) has `simulated_cost_usd = None` (excluded from summed known cost and counted explicitly under `unknown_cost_count`).
3. **Mandatory separate reporting in comparisons:**
   - Every comparison report (Phase 14 baselines, Phase 15 cost-vs.-quality curves, and `docs/RESULTS/`) **must** break out:
     - **Hosted simulated API cost (USD)** (from priced hosted calls only, with count of unknown-cost calls shown if `> 0`)
     - **Local inference share** (number and `%` of prompts routed to local models at `$0.00` API cost, plus local tokens and local latency)
   - Never collapse local and unknown-price hosted models into an undifferentiated `$0.00` bucket.

---

## 3. Verifiable task families (`P13-T1`)

Task families are restricted to automatically checkable domains with deterministic verifiers (`eval/verifiers.py`, `P13-T5`):

| Task family | Verifier rule | Source data requirement |
|---|---|---|
| `math` | Exact numeric / reduced numeric match (extracting final numeric answer cleanly) | Public math word-problem benchmark with verified license (e.g., GSM8K, MIT) |
| `code` | Deterministic Python unit-test execution in an isolated temporary subprocess with timeout and zero network | Public Python coding benchmark with verified license (e.g., MBPP, CC-BY-4.0) |
| `extraction` | JSON parsing + schema validation + normalized field-by-field exact match | Public or deterministic curated schema-extraction prompts with ground-truth dicts |
| `classification` | Normalized exact discrete label match against canonical label set | Public text-classification benchmark with verified license (e.g., AG News / SST-2 / Banking77) |
| `instruction_following` | Programmatic constraint checkers (word/sentence bounds, required/forbidden substrings, JSON-only, bullet count, regex) | Deterministic rule-checked constraint prompts (zero subjective judge required) |

**Model-as-judge policy:** All five primary task families use deterministic programmatic verifiers (`0` judge calls required). If any future slice introduces an LLM judge, it is restricted to `< 10%` of items and requires `>= 50` owner-verified spot-checks reporting raw agreement and Cohen's kappa.

---

## 4. Dataset splits and freeze policy (`P13-T2`)

- **Ratio:** Stratified **70% `train` / 15% `dev` / 15% `test`** across task families.
- **Seed:** Fixed `seed = 42` recorded in `data/eval/manifest.json`.
- **Leakage prevention:** Split assignment hashes canonical source group IDs (`source_dataset + source_id`) so variations never cross split boundaries.
- **Immutability:** `data/eval/manifest.json` records SHA-256 checksums for `train.jsonl`, `dev.jsonl`, and `test.jsonl`. Any verification command checks SHA-256 equality before running evaluation. Changing `test.jsonl` requires a documented rationale and invalidates previous `docs/RESULTS/` artifacts.

---

## 5. Prompt-set sizing (`P13-T3`)

- **Target:** `3,000–5,000` prompts across the five task families, sized strictly within verified free-tier daily and per-minute quotas of the owner's configured hosted providers (`gemini` and `groq`, plus optional `openrouter`).
- **Current status:** `P13-T3` full sizing is **blocked** on local `.env` API keys and live quota verification (`scripts/smoke_hosted.py`). Offline infrastructure (`P13-T1`, `P13-T2`, `P13-T4`, `P13-T5`) uses verified benchmark metadata/sample fixtures without consuming hosted quotas.

---

## 6. Collector protocol (`P13-T4`)

1. **Live model discovery:** The collector queries each active provider adapter's `list_models()` (via `ProviderRegistry` / `ModelCatalog`) to discover available model IDs at runtime. It **never** reads model IDs from `config/prices.json`. Optional `--models` allowlists validate requested deployments against live discovery and fail explicitly if unavailable.
2. **Resumability & cache key:** Results persist incrementally (JSONL/SQLite) keyed by `SHA-256(prompt_id, prompt_hash, composite_model_id, generation_params_json)`. Restarting an interrupted run skips already-completed successful keys.
3. **Failure honesty:** Rate-limit (`429`), timeout, auth, or malformed responses record `raw_answer = null`, exact `error_category`, sanitized `error_message`, `latency_ms`, and `null` tokens rather than dropping rows.
4. **Provenance:** Each collected record stores `provider_id`, exact discovered `model_id`, `composite_id`, `collected_at` (ISO 8601), `request_params`, and `git_commit`.

---

## 7. Baselines, metrics, and statistical rigor (`P14`–`P15`)

- **Mandatory baselines:** `always-small`, `always-large`, `random` (matched small/large ratio), `rules` (length/keyword/task heuristics), and `oracle` (hindsight upper bound).
- **Headline claim format:**  
  *"Routed N held-out prompts across M models, cutting simulated hosted cost by X% (with local share L% at \$0 API cost) and Y% quality delta versus always using the large model."*
- **Uncertainty:** All accuracy deltas and simulated-cost reductions report **95% bootstrap confidence intervals** (`B >= 1,000` resamples over the frozen test set). Differences overlapping `0` are reported honestly as statistically indistinguishable.
