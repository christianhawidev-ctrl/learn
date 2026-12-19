# ELIMUVEX — Completion Register & Production Readiness

Statuses: `NOT STARTED` · `IN PROGRESS` · `IMPLEMENTED` · `BUILD PASSED` · `TESTED` · `LIVE VERIFIED` · `BLOCKED`
Legend: *mocked* = runs against in-process/loopback fakes · *real* = executes actual code paths offline · *live* = needs network/credentials/device.

## Baseline (Phase 1 audit — 2026-12-18, commit `f3c88bd`)

- Branch `arena/3ff3c9a6-learn`, working tree clean, HEAD == origin.
- Test battery (all executed): regression **189** · smoke **22** · security **79** · acceptance **76** · local-AI **104** · branding **54** · identity-bridge **27** (16 hub real + 11 node *mocked*) = **551 PASS**; Supabase activation checker **SKIP** (key pending, exit 0); `npm run build` **exit 0**.
- Architecture: React/Vite SPA (Learning, `/learnlive/`), School Hub vanilla-JS SPA + FastAPI (`aurascan/app/school_hub.py`, 92 endpoints, 17 roles), AuraScan Vision console (face recognition, OIDC provider), Node combined server (`server.mjs` + 23 `api/*.js`), Supabase Postgres (16 tables, SQL pending manual run), Capacitor 8 Android project (`com.learnlive.app`).
- Known gaps recorded below; no test weakened; lint baseline 240 pre-existing.

## Register

| # | Area | Status | Evidence / blocker |
|---|------|--------|--------------------|
| 0 | Baseline audit | TESTED | table above |
| 1 | Branding (web/PWA/hub/vision/Android/emails) | TESTED | `tests/elimuvex_branding.py` 54 PASS, commit `dc93f3b` |
| 2 | Unified navigation & role dashboards | TESTED | branding suite nav checks, commit `ed531a7` |
| 3 | Supabase activation (SQL + service key) | BLOCKED | needs user: run `docs/SUPABASE_SETUP_SQL.sql`, supply `SUPABASE_SERVICE_ROLE_KEY` (see `docs/SUPABASE_ACTIVATION.md`); sandbox cannot reach supabase.co |
| 4 | School registration & onboarding (17 roles, parents, recovery) | TESTED | existing suites + smoke, endpoints verified |
| 5 | Cross-system identity bridge (Campus↔Learning) | TESTED (mocked server side) | `tests/identity_bridge_tests.py` 27 PASS; live auth = BLOCKED on #3 |
| 6 | Admissions module | see phase rows | |
| 7 | Lesson plans module | see phase rows | |
| 8 | Android debug APK | BLOCKED | no JDK/SDK/KVM in sandbox — exact commands in `docs/INSTALL_GUIDE.md` (user runs in Android Studio) |
| 9 | Android release AAB config | see phase rows | |
| 10 | Windows installer (Tauri 2 evaluated) | see phase rows | crates.io + rustup blocked in sandbox |
| 11 | Linux installer | see phase rows | |
| 12 | macOS target | BLOCKED | no macOS build environment — config + requirements documented, never claimed tested |
| 13 | iOS/iPadOS target | BLOCKED | no Xcode/Mac — config + requirements documented, never claimed tested |
| 14 | Offline & sync | see phase rows | |
| 15 | Security review + regulatory checklist | see phase rows | checklist ≠ legal compliance |
| 16 | Release docs & install guide | see phase rows | |

## Platform limitations (environment — not hidden)

- Arena sandbox network allowlist: github.com / codeload / api.github / registry.npmjs / pypi / files.pythonhosted only → **crates.io, rustup, supabase.co, gradle.org, dl.google.com unreachable**.
- No JDK, Android SDK, KVM/emulator, Xcode/macOS, Wine → Android/macOS/iOS/Windows-installer builds cannot run here; all other work continues.
- Never claim a build/test that did not execute; live items marked LIVE VERIFIED only after real runs.

## Security invariants (never violate)

No secrets in VITE_/assets/GitHub/logs · RLS untouched except enable-only SQL already provided · `vault.key` never rotated · package ID `com.learnlive.app` unchanged · no force-push/history rewrite · additive reversible DB only · no paid external AI (local AI stays local) · no Owner Admin Console · never merge without explicit approval.
