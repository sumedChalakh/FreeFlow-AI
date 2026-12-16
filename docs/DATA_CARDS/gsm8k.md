# Data card — GSM8K (`openai/gsm8k`)

**Last updated:** 2026-12-16T19:26:00+05:30  
**Accessed:** 2026-12-16  
**Task family:** `math`

## Source and license
- **Source URL:** https://huggingface.co/datasets/openai/gsm8k
- **License:** MIT License
- **Upstream splits:** `train` (7,473 examples), `test` (1,319 examples) across `main` and `socratic` configs.

## Use in FreeFlow AI
- Multi-step grade-school arithmetic word problems testing whether small local models (`0.8B`) vs. larger hosted models solve word problems accurately.
- **Split policy:** Do **not** assume upstream `train`/`test` names directly if mixing sources; all sampled items receive a deterministic `group_id = "gsm8k:" + source_id` and enter the unified frozen `70 / 15 / 15` split (`eval/splits.py`).

## Verification rule
- Exact numeric match against the final canonical number following `####` in the reference answer (normalizing commas, trailing `.0`, currency symbols, and common LaTeX `\boxed{...}` formatting).

## Known issues & caveats
- Models may output intermediate numbers in scratchpads; the verifier must isolate the final marked answer (or final numeric token) rather than matching numbers anywhere in reasoning text.
- Publicly distributed since 2021, so pretraining contamination is likely on newer foundation models; therefore relative accuracy between small vs. large models is measured empirically rather than claiming unseen math generalization.
