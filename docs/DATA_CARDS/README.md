# Evaluation data cards

**Last updated:** 2026-12-16T19:26:00+05:30  
**Governance:** [`../EVALUATION_PROTOCOL.md`](../EVALUATION_PROTOCOL.md)

Every dataset used in FreeFlow AI evaluation must have a verified data card here before use.

| Task family | Dataset / ID | License | Upstream size | Card |
|---|---|---|---|---|
| `math` | `openai/gsm8k` | MIT | 7,473 train / 1,319 test | [`gsm8k.md`](gsm8k.md) |
| `code` | `google-research-datasets/mbpp` (`sanitized`) | CC-BY-4.0 | 427 rows (`120` train / `257` test / `43` val / `7` prompt) | [`mbpp_sanitized.md`](mbpp_sanitized.md) |
| `classification` | `PolyAI/banking77` | CC-BY-4.0 | 13,083 rows (77 classes) | [`banking77.md`](banking77.md) |
| `instruction_following` | `google/IFEval` | Apache-2.0 | 541 prompts | [`ifeval.md`](ifeval.md) |
| `extraction` | `freeflow-extraction-v1` (project-authored synthetic generator) | MIT | Configurable deterministic seed | [`structured_extraction_v1.md`](structured_extraction_v1.md) |

> **Note (`P13-T3` blocker):** Target collection sizing (`3,000–5,000` items) remains blocked until owner `.env` API keys (`GEMINI_API_KEY`, `GROQ_API_KEY`) are configured and live free-tier quotas are verified.
