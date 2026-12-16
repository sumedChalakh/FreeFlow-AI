# Resume facts — FreeFlow AI

**Last updated:** 2026-12-16T19:46:52+05:30  
**Rule:** Leave every metric blank (`—`) until a script produces it and saves the output in `results/` or `docs/RESULTS/`. Never pre-fill a placeholder as if it were a measured result.

| Claim | Measured Value | Evidence File | Repro Command | Commit / Date |
|---|---|---|---|---|
| Hermetic gateway & eval unit/integration suite | 434 passed (`0` failures) | `tests/` (latest run in [`SESSION_LOG.md`](SESSION_LOG.md)) | `uv run pytest` | Pre-scaling safeguards / `2026-12-16` |
| Supported provider adapters (mock-tested) | 1 local (`ollama`) + 9 hosted + generic `openai_compat` + `mock` | [`PROVIDER_INTEGRATIONS.md`](PROVIDER_INTEGRATIONS.md) | `uv run pytest` | `P11-T4` / `2026-12-16` |
| Held-out prompts evaluated (`N`) | — | — | — | — |
| Models routed across (`M`) | — | — | — | — |
| Simulated cost reduction vs. always-large (`X%`) | — | — | — | — |
| Quality delta vs. always-large (`Y%`, 95% CI) | — | — | — | — |
| Learned router p50 / p95 inference overhead (ms) | — | — | — | — |
| Guardrail attack block rate / benign false-positive rate | — | — | — | — |
