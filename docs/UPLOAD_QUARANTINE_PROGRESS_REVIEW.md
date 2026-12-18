# Arena Progress Review — ELIMUVEX / LearnLive Upload Quarantine
**Date:** 2026-12-18 · **Branch:** `arena/3ff3c9a6-learn` (at base commit `10180e5`, clean tree)
**Verdict: DO NOT MERGE — the reported School Hub attachment work is not in the repository.**

---

## 1. Repository state

| Check | Result |
|---|---|
| Working tree | Clean — zero uncommitted changes |
| Local branches | `arena/3ff3c9a6-learn` (= `main` = merged PR #3), nothing else |
| Remote branches | `main`, `arena/b4b57f4e-learn` (PR #3 head — already merged) |
| Open PRs | None (PRs #1–#3 all MERGED) |
| Stashes / reflog | Empty — no lost local work |

**Conclusion:** The "latest progress" you were told about (School Hub submission attachments encrypted
before validation, `PENDING_REVIEW` assignment, deferred teacher notifications, owner/reviewer-only
pending access, rejected files not downloadable) **does not exist anywhere in this repository** —
not committed, not stashed, not on any branch. Either the previous session's edits were never saved,
or the progress report was written ahead of the code. `aurascan/app/school_hub.py` (3,991 lines)
contains **zero occurrences** of `quarantine` or `PENDING_REVIEW`.

## 2. Test results (run fresh in this session, at baseline)

| Suite | Result |
|---|---|
| `tests/learn_live_smoke.py` | ✅ PASS |
| `tests/learn_live_security.py` | ✅ PASS — 79 checks |
| `tests/learn_live_regression.py` | ✅ PASS — 139 checks (incl. School Hub submissions, versions, file ACLs, grade audit) |
| `tests/learn_live_acceptance.py` | ✅ PASS — 76 checks (Brain Lab / AI) |
| `tests/local_ai_acceptance.py` | ✅ PASS — 104 checks |

**~400 checks green. This is the regression gate: every future change must keep all five green.**

## 3. What actually exists vs. what was reported

### ✅ Fully implemented and tested: LearnLive documents (AI Assistant)
- AES-GCM encryption at rest (`LLv1` format, `learn_live_core.write_private_file`)
- Workflow: `PENDING_SECURITY_SCAN → QUARANTINED → REJECTED | PENDING_REVIEW → APPROVED_*`
- Built-in signature scan (`security_scan` column), size limits, quarantine areas
- Pending/rejected documents: owner-or-admin read only; rejected not downloadable (`can_read_document`)

### ❌ Reported as done, but ABSENT from the code

| Reported work | Actual state in repo |
|---|---|
| School Hub submission attachments: encrypted before validation | **Missing.** Files written **plaintext** to `school-uploads/` (`create_submission`, school_hub.py:2630) |
| Attachments assigned `PENDING_REVIEW` | **Missing.** Only `submitted`/`late_submitted`/`graded` exist; no attachment review state |
| Teacher notifications deferred until approval | **Missing.** `_notify(teachers, "New submission…")` fires **immediately** (school_hub.py:2690) |
| Pending files: owners + authorized reviewers only | **Missing.** No pending state exists; any row-access user downloads immediately |
| Rejected files not downloadable | **Missing** on School Hub side (LearnLive document side ✅) |
| Node API authentication and private storage | **Missing.** `api/upload.js` has **no auth, no size limit, no content validation**, `Access-Control-Allow-Origin: *`, and falls back to storing arbitrary base64 as an inline `data:` URL |
| Secure music upload **and approval workflow** | Partial: admin-only + 40 MB + extension allowlist ✅, but no magic-byte check (base64 `validate=False`), **no approval workflow** |
| Spreadsheet/CSV import security | Partial: staff-only, openpyxl/csv parsing, HTML rejection ✅, but `await file.read()` is **unbounded** |
| Backup/restore archive validation | ✅ Solid: zip-slip guards, required-table checks, pre-restore safety backup |
| Update-pack archive security | ✅ Solid: allowlist plan, `..`/absolute-path refusal, `.py` compile check, rollback zip |
| Logo upload validation | ✅ Solid: admin-only, real cv2 decode, resized to ≤512 px, rewritten as PNG |
| Face-search upload controls | ✅ secret-key caller + image decode |
| Brain photo search upload controls | ✅ staff-only, 12 MB cap, data-URL decode |
| Upload limits / malware scanning status | Partial: limits exist on most paths; "malware scan" = built-in signature/magic-byte checks only — no AV engine (acceptable for local-first, but do not claim more) |

### ⚠️ Additional gap found during review
`learn_live_routes.py:1290` grants `can_review` to **all teachers**, but
`learn_live_core.can_read_document` only lets **owner or admin** read `PENDING_REVIEW` documents.
Consequence: a non-admin teacher sees review buttons in the UI but cannot open or even list
*other people's* pending documents. Tests don't cover this path (they only exercise self-owned or
admin review). **Decide intended behavior and align code + tests.**

## 4. Compatibility risks for the pending School Hub work

1. **`tests/learn_live_regression.py:106–136` encodes current behavior.** New-style pending
   attachments will change these expectations:
   - line 123 (owner downloads file → 200) — still valid ✅
   - line 125 (**parent** downloads file → 200) — **breaks** under the strict
     "owner + reviewers only" rule; must become 403 *or* parents must be classed as authorized viewers
2. **Do not overload `sh_submissions.status`.** Grading sets `status='graded'` and tests assert
   on it. Add a separate attachment-review column (e.g. `attachment_status`) on
   `sh_submissions`/`sh_submission_versions`.
3. **Legacy submissions must keep working:** rows created before the change have plaintext files
   and no review state — downloads, grading, versions, and grade events must behave exactly as
   today (`legacy`/empty attachment status → old code path).
4. **Teacher visibility:** deferring the "New submission" notification until approval means a
   teacher may not see a submission until an attachment is approved — confirm this is intended for
   *attachment* submissions (text-only submissions should keep notifying immediately).
5. **Resubmission & remove_file paths** in `create_submission` also touch `file_path` — must enter
   the same quarantine flow, with cleanup of superseded encrypted files.
6. **Encryption format:** reuse the existing AES-GCM `LLv1` vault pattern from `learn_live_core`
   (or a school-hub equivalent with its own key) — never invent a second crypto scheme casually;
   key material must come from env/config, never hardcoded.

## 5. Recommended sequencing (step by step)

1. **Step 1 (next):** School Hub submission attachment quarantine — encryption at rest,
   `attachment_status` review workflow, deferred notifications, pending/rejected download gating,
   review endpoints, tests updated + new tests, all 5 suites green.
2. **Step 2:** `api/upload.js` Node API — authentication, size limits, magic-byte validation,
   remove inline `data:` fallback (or gate it), CORS hardening.
3. **Step 3:** Remaining sweep — music magic-byte check + approval workflow, CSV import size cap,
   teacher-reviewer access alignment, final security pass.
4. **Owner Admin Console: explicitly OUT OF SCOPE (do not build).**
5. Merge only after a final completion report + all tests green + your review.
