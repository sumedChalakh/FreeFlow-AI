# Data card — Banking77 (`PolyAI/banking77`)

**Last updated:** 2026-12-16T19:26:00+05:30  
**Accessed:** 2026-12-16  
**Task family:** `classification`

## Source and license
- **Source URL:** https://huggingface.co/datasets/PolyAI/banking77
- **License:** CC-BY-4.0 (Creative Commons Attribution 4.0 International)
- **Upstream size:** 13,083 customer banking intent utterances across 77 fine-grained intent classes.

## Use in FreeFlow AI
- Short-input, constrained-label intent classification testing whether small models handle multi-class taxonomy instructions cleanly or hallucinate out-of-set labels.

## Verification rule
- Exact normalized match against the canonical class label from the prompt's provided label list (case-insensitive whitespace/punctuation normalization; rejecting multi-label hedging or unlisted labels).

## Known issues & caveats
- Several pairs of banking intents are semantically close (e.g., `card_arrival` vs. `card_delivery_estimate`), creating genuine ambiguity where larger models may outperform tiny models.
- Notice we intentionally avoided `ag_news` because its upstream license metadata is flagged `unknown` / non-commercial academic use.
