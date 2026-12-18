# Private local LearnLive AI setup

Date: 2026-12-18
Branch: `arena/b4b57f4e-learn`

## What is included

- `aurascan/app/local_ai.py`: project-owned extractive knowledge mode and a small from-scratch PyTorch GRU development track.
- `aurascan/app/learn_live_core.py`: encrypted storage, additive SQLite migrations, authorization-filtered retrieval, document processing, datasets, feedback linkage, backups, and retention.
- `aurascan/app/learn_live_routes.py`: authenticated school-scoped chat, internal inference/status APIs, curriculum administration, dataset approval, training control, model promotion, and rollback.
- `src/pages/AIAssistant.tsx`: existing LearnLive assistant and administration UI, with actual operating-mode and registry status.

The small GRU is a development track, **not** a modern large language model and not a claim of educational equivalence. Extractive knowledge mode is the safe default when no approved production model is available or a generated answer fails grounding checks.

## Provisioning

1. Use Python 3.11 and the existing virtual environment:

   ```bash
   python3.11 -m venv .venv
   .venv/bin/pip install -r aurascan/requirements.txt
   ```

2. Extractive knowledge mode needs no additional AI package. For the optional PyTorch development track, install a PyTorch build appropriate for the host. A CPU build is sufficient for the small development model; use the official PyTorch installation instructions for the host architecture. The optional requirement is in `aurascan/requirements-local-ai.txt`.

   ```bash
   .venv/bin/pip install -r aurascan/requirements-local-ai.txt
   .venv/bin/python -c "import torch; print(torch.__version__, torch.cuda.is_available())"
   ```

   Package installation is a provisioning network operation, not inference. After installation and model provisioning, training and inference use local files and do not contact an AI provider.

3. Set private data locations and start the existing combined application:

   ```bash
   export AURASCAN_DATA=/secure/aurascan-data
   export LEARNLIVE_DATA=/secure/learn-live-data
   export SCHOOL_HUB_RATE_LIMIT=1000
   npm run build:combined
   npm run start:combined
   ```

   For a standalone backend, use `PYTHONPATH=aurascan` with the existing AuraScan entry point. Do not put vault keys, model keys, or school records in frontend or Android environment files.

## Hardware and operating limits

- **Extractive knowledge mode:** modest CPU and RAM are practical; it uses local SQLite feature hashing and encrypted passages.
- **Tiny GRU development track:** the verified fixture used CPU PyTorch 2.9.1 with CUDA unavailable. A production deployment should size CPU/RAM for its dataset and batch size; GPU acceleration is selected when CUDA is available but was not hardware-verified here.
- **Not verified:** a usable modern LLM, large-scale training, GPU inference, certified malware scanning, or OCR without a local Tesseract installation.
- The strict grounding gate may reject small-model output and return `LOCAL KNOWLEDGE MODE`; this is intentional, not a successful generative answer.

## Administrator workflow

1. Sign in as an authorized school administrator and open **Administration** in LearnLive AI.
2. Add each school's subjects and configure grade, curriculum, syllabus, topics, objectives, class IDs, and teacher account IDs. New schools are not given a hardcoded Biology/Mathematics curriculum.
3. Upload material through the protected library workflow. It is scanned and held in teacher review; only authorized approval makes it searchable.
4. Review **Training datasets**. A draft dataset is not trainable until an administrator approves it.
5. Start a controlled run. Training produces a **STAGED** model, never an automatic production update.
6. Review metrics and explicitly **Promote** or **Roll back** a version. Previous versions remain in the registry.
7. Use **Pause** to stop a queued/running run between controlled batches. Revoke user access from the existing account-access table.

Approved material is indexed immediately for authorized retrieval; indexing does not retrain weights. Student private notes, academic records, marks, biometric data, and unapproved submissions are not automatic training data.

## Protected storage

Under `LEARNLIVE_DATA/storage`, separate permission-scoped areas are used:

| Area | Purpose |
| --- | --- |
| `quarantine` | Untrusted uploads awaiting checks |
| `teacher-review` | Teacher material awaiting approval |
| `student-notes` | Owner-private notes |
| `approved-knowledge` | Approved shared learning passages |
| `academic-records` | Restricted official records; never AI knowledge |
| `training-data` | Encrypted approved dataset payloads |
| `model-weights` | Encrypted versioned model weights |
| `audit-logs` | Encrypted append-only security events |

Directories are mode `0700`; private files and the database are mode `0600`. Documents, messages, extracted text, datasets, weights, and audit files use the LearnLive AES-GCM vault. Backend authorization, not folder naming, is the access control.

## Backup and recovery

1. As an authorized administrator, choose **Create encrypted backup**. The archive contains the LearnLive SQLite DB and protected storage, including registry/model files.
2. Store the backup and the original `LEARNLIVE_DATA/vault.key` separately and securely. The key is deliberately not embedded in the archive.
3. To recover, restore the DB and storage into an equivalent private `LEARNLIVE_DATA` directory with the original vault key, then apply the same additive migrations and verify file permissions.
4. Test decryption and school isolation in a staging environment before production restore. There is no unauthenticated restore endpoint.
5. Documented deletion is best-effort secure deletion; SSD wear-leveling and backups can retain copies until their retention schedule expires.

## Network and offline boundary

AI retrieval, extractive answers, local model inference, and local training do not call external AI APIs. The wider platform is **not claimed to be entirely offline**: existing Supabase authentication when configured, Google Fonts, package/model provisioning, AuraScan synchronization, payments, and other integrations can require network access. Use HTTPS in deployment and keep model administration behind authentication.

## Verification commands

```bash
PYTHONPATH=aurascan .venv/bin/python tests/learn_live_acceptance.py
PYTHONPATH=aurascan .venv/bin/python tests/learn_live_security.py
PYTHONPATH=aurascan .venv/bin/python tests/local_ai_acceptance.py
PYTHONPATH=aurascan .venv/bin/python tests/learn_live_regression.py
PYTHONPATH=aurascan .venv/bin/python tests/learn_live_smoke.py
.venv/bin/python tests/model_contract.py
npm run build
npm run build:combined
npm run build:android
npx cap sync android
```

See the six reports in `docs/` for feature-by-feature evidence and limitations.
