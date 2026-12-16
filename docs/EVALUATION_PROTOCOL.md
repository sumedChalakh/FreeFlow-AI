# Evaluation protocol

**Last updated:** 2026-12-16T19:42:00+05:30  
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

- **Rule:** Do **not** assume a fixed `3,000–5,000` count in advance. Once the owner confirms `uv run python -m scripts.smoke_hosted` passes with real `.env` keys, inspect the verified free-tier daily and per-minute quotas, propose a concrete prompt-set size derived from those quotas, and wait for written owner approval before running any hosted collection.
- **Current status:** `P13-T3` sizing and hosted collection remain **blocked** pending owner `.env` keys and quota inspection. Offline infrastructure (`P13-T1`, `P13-T2`, `P13-T4`, `P13-T5`) uses verified benchmark metadata and deterministic offline seed/synthetic fixtures without consuming hosted quotas.

---

## 6. Collector protocol (`P13-T4`), thinking-mode policy, and code sandbox

1. **Live model discovery:** The collector queries each active provider adapter's `list_models()` (via `ProviderRegistry` / `ModelCatalog`) to discover available model IDs at runtime. It **never** reads model IDs from `config/prices.json`. Optional `--models` allowlists validate requested deployments against live discovery and fail explicitly if unavailable.
2. **Equal settings & thinking-mode policy (`Qwen3.5-0.8B` and model comparisons):**
   - Every model compared on a split **must** share identical `GenerationParams` (`temperature=0.0`, same `max_tokens`, same `disable_thinking` policy), enforced by [`eval/collector.py`](../eval/collector.py) and included verbatim in the cache key.
   - **Thinking-mode rule & per-model recording:** Disable thinking where supported (`disable_thinking=True`, which sends `"think": false` in [`OllamaAdapter`](../backend/providers/ollama.py) — verified on `ollama 0.40.22` with `qwen3.5:0.8b`). When a compared model/provider cannot disable thinking, enforce **`max_tokens >= 512`** (`GenerationParams` rejects `< 512`), count all reasoning/thinking tokens inside `output_tokens` for latency and simulated cost, and persist `thinking_mode_setting` on every collected record:
     - `ollama:qwen3.5:0.8b`, `ollama:qwen3:8b`: `"disabled"` when `disable_thinking=True` (`"think": false` sent); `"enabled"` when `--allow-thinking`.
     - `gemini:gemini-2.5-flash` / `gemini:gemini-2.5-pro`: `"cannot_disable_adapter_omits_toggle"` (`GeminiAdapter` does not currently send `thinkingConfig`, and `gemini-2.5-pro` cannot disable thinking upstream; `thoughtsTokenCount` is summed into `output_tokens`).
     - Reasoning-only architectures (e.g., `deepseek-reasoner`, `deepseek-r1`, `o1`, `o3` variants): `"cannot_disable_model_architecture"` (thinking cannot be disabled by architecture).
     - Non-thinking chat models (e.g., `groq:llama-3.1-8b-instant`, `groq:llama-3.3-70b-versatile`): `"not_applicable"`.
3. **Hardened code-verifier sandbox:**
   - Generated code for MBPP and all scaled evaluations runs inside a hardened Docker container (`--network none`, `--read-only`, `--tmpfs /tmp:rw,noexec,nosuid,size=16m`, `--cpus 0.5`, `--memory 128m`, `--pids-limit 64`, `--security-opt no-new-privileges`, `python -I -`, hard timeout) without falling back silently to the host interpreter. Host `python -I` subprocess execution is restricted strictly to the tiny 5-item MIT offline seed (`freeflow-offline-seed`).
4. **Manual quality-check gate for synthetic extraction (`freeflow-extraction-v1`):**
   - Before scaling synthetic extraction, generate and inspect a 20-item review sample ([`DATA_CARDS/extraction_review_sample_20.md`](DATA_CARDS/extraction_review_sample_20.md)) and obtain owner confirmation that schemas, phrasing diversity, and labels are realistic and unambiguous.
5. **Resumability & failure honesty:** Results persist incrementally (JSONL) keyed by `SHA-256(prompt_hash, composite_id, generation_params_json)`. Rate-limit (`429`), timeout, auth, or malformed responses record `raw_answer = null`, `error_category`, sanitized `error_message`, `latency_ms`, and `null` tokens rather than dropping rows.

---

## 7. Contamination & benchmark validity note

Public benchmarks selected for Phase 13 (`openai/gsm8k`, `google-research-datasets/mbpp`, `PolyAI/banking77`, `google/IFEval`) were published well before 2025/2026 foundation-model training cutoffs and may exist in model pretraining corpora. Accordingly:

- Measured accuracy on these public splits reflects **relative small-vs.-large performance under identical gateway conditions**, not proof of unseen generalization.
- The synthetic extraction family (`freeflow-extraction-v1`) uses freshly generated, non-public templates as an uncontaminated control slice alongside the public benchmarks.
- Any headline claim must describe the evaluated splits and models accurately without overclaiming zero-contamination generalization.

---

## 7. Baselines, metrics, and statistical rigor (`P14`–`P15`)

- **Mandatory baselines:** `always-small`, `always-large`, `random` (matched small/large ratio), `rules` (length/keyword/task heuristics), and `oracle` (hindsight upper bound).
- **Headline claim format:**  
  *"Routed N held-out prompts across M models, cutting simulated hosted cost by X% (with local share L% at \$0 API cost) and Y% quality delta versus always using the large model."*
- **Uncertainty:** All accuracy deltas and simulated-cost reductions report **95% bootstrap confidence intervals** (`B >= 1,000` resamples over the frozen test set). Differences overlapping `0` are reported honestly as statistically indistinguishable.
