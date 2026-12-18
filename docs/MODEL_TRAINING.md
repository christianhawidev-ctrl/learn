# Model training report

Date: 2026-12-18
Branch: `arena/b4b57f4e-learn`

## Feature status

| Feature | Status | Evidence / limitation |
| --- | --- | --- |
| Encrypted versioned dataset and model registry | VERIFIED COMPLETE | Dataset payloads and weights use the LearnLive vault; registry rows are school-scoped. |
| Draft dataset and explicit approval gate | VERIFIED COMPLETE | Training before dataset approval returned 409 in the acceptance suite. |
| Source-bound custom examples | VERIFIED COMPLETE | An invented answer was rejected; an exact passage from the cited approved document was accepted as a draft. |
| Controlled CPU training batches | VERIFIED COMPLETE | Two real PyTorch CPU runs completed in the 123-check suite; registry metrics recorded 3 examples, 3 epochs, batch size 8, loss, CPU device, and vocabulary size. |
| Model versioning and staged registration | VERIFIED COMPLETE | v1 and v2 were registered as staged versions; training did not promote itself automatically. |
| Explicit promotion and rollback | VERIFIED COMPLETE | Promotion and rollback were exercised; v1 remained production and v2 was preserved as `ROLLED_BACK`. |
| Pause control | PARTIALLY VERIFIED | A controlled run persisted `PAUSED` and `pause_requested=1`; long-running batch interruption and restart recovery remain manual tests. |
| Sensitive-data exclusion | PARTIALLY VERIFIED | Conservative email/phone/identifier/mark/biometric screening and source binding are implemented; no heuristic can guarantee removal of every personal detail. |
| Educational quality evaluation | PARTIALLY VERIFIED | Loss and registry metrics exist, but there is no held-out educational quality evaluation or modern-LLM claim. |
| GPU training | IMPLEMENTED, NOT VERIFIED | CUDA selection is implemented; this environment has no available CUDA device. |
| Student uploads directly modifying production weights | NOT IMPLEMENTED | Student uploads cannot create or promote models; datasets, runs, and promotion require administrator action. |
| Production-ready generative model | BLOCKED | The tiny development model's unsupported output is rejected; more curated data, evaluation, and review are required. |

## Pipeline

Approved library passage -> conservative cleaning/deduplication -> draft dataset -> explicit administrator approval -> controlled batch run -> staged encrypted model -> explicit promotion or rollback. Custom examples must use the same subject and an exact answer passage from the cited approved document.

Document indexing does not train weights. Private notes, academic records, marks, biometric records, and unapproved submissions are not automatic training candidates.

## Hardware result

The verified registry runs used CPU PyTorch 2.9.1 with CUDA unavailable. GPU training/inference is implemented but not hardware-verified. See `LOCAL_AI_INFERENCE.md` and `LOCAL_AI_SETUP.md` for the exact small-model limitation.
