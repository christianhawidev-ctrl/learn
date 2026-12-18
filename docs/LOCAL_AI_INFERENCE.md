# Local AI inference report

Date: 2026-12-18
Branch: `arena/b4b57f4e-learn`

## Feature status

| Feature | Status | Evidence / limitation |
| --- | --- | --- |
| Authenticated school-scoped chat and authorized retrieval | VERIFIED COMPLETE | `tests/local_ai_acceptance.py`: 123 checks passed, including Mathematics, Kiswahili, custom subjects, class/school isolation, and citations. |
| Authenticated internal status and inference APIs | VERIFIED COMPLETE | Direct internal status/inference requests passed; unauthenticated internal inference returned 401 and revoked users received 403. |
| LOCAL KNOWLEDGE MODE | VERIFIED COMPLETE | Returns labelled extractive passages with authorized citations; it does not return 503 merely because generative inference is unavailable. |
| Strict generated-answer grounding | VERIFIED COMPLETE | Unsupported tiny-model text was rejected; an exact approved passage passed the lexical grounding test. |
| No external AI provider calls | VERIFIED COMPLETE | Provider, URL-open, and socket traps observed zero external calls during the tested local chat/training/revocation paths. |
| CPU PyTorch development engine | PARTIALLY VERIFIED | Real CPU training and registry loading ran with PyTorch 2.9.1; the tiny model is not a dependable educational generator. |
| Mode labels and fallback display | PARTIALLY VERIFIED | LOCAL KNOWLEDGE MODE and LOCAL AI MODEL were exercised; MODEL TRAINING and MODEL NOT READY branches are implemented but not every state was browser-tested. |
| GPU acceleration | IMPLEMENTED, NOT VERIFIED | CUDA is selected when available; this host reported `cuda=False`, and no GPU inference/training test was performed. |
| Offline operation after provisioning | PARTIALLY VERIFIED | Local AI paths passed connection traps. Supabase, fonts, synchronization, payments, and provisioning can still require network access. |
| Usable modern LLM equivalence | NOT IMPLEMENTED | The included GRU is a small development track, not a modern large language model. |

## Observed behavior

- Without a production model, chat returns `LOCAL_KNOWLEDGE_MODE` and `LOCAL KNOWLEDGE MODE` with source passages.
- With a registered model, inference runs locally. Empty, unsupported, or insufficiently grounded output is rejected and falls back to extractive knowledge rather than fabricating an answer.
- Missing evidence returns `INSUFFICIENT_SOURCES`; unrelated questions are refused. Neither path invents a source or result.
- The browser check returned HTTP 200 with `operatingMode: LOCAL KNOWLEDGE MODE`, one authorized source, and a visible citation panel.

## Exact remaining limitation

The small development model is not yet a dependable educational generator. Its loss is a development smoke metric, not evidence of answer quality. A production generative model requires a larger approved curated dataset, held-out educational evaluation, and teacher/scientific review.
