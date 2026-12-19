# ELIMUVEX — Completion Register & Production Readiness

Statuses: `NOT STARTED` · `IN PROGRESS` · `IMPLEMENTED` · `BUILD PASSED` · `TESTED` · `LIVE VERIFIED` · `BLOCKED`
Legend: *mocked* = runs against in-process/loopback fakes · *real* = executes actual code paths offline · *live* = needs network/credentials/device.

## Baseline (Phase 1 audit — 2026-12-18, commit `f3c88bd`)

- Branch `arena/3ff3c9a6-learn`, working tree clean, HEAD == origin.
- Test battery (all executed): regression **189** · smoke **22** · security **79** · acceptance **76** · local-AI **104** · branding **54** · identity-bridge **27** (16 hub real + 11 node *mocked*) = **551 PASS**; Supabase activation checker **SKIP** (key pending, exit 0); `npm run build` **exit 0**.
- Architecture: React/Vite SPA (Learning, `/learnlive/`), School Hub vanilla-JS SPA + FastAPI (`aurascan/app/school_hub.py`, 92 endpoints, 17 roles), AuraScan Vision console (face recognition, OIDC provider), Node combined server (`server.mjs` + 23 `api/*.js`), Supabase Postgres (16 tables, SQL pending manual run), Capacitor 8 Android project (`com.learnlive.app`).
- Known gaps recorded below; no test weakened; lint baseline 240 pre-existing.

## Phase status register

| # | Area / phase | Status | Evidence / blocker |
|---|------|--------|--------------------|
| 0 | Baseline audit (Phase 1) | TESTED | table above |
| 1 | Branding (web/PWA/hub/vision/Android/emails) | TESTED | `tests/elimuvex_branding.py` 65 PASS (Android deep link, keystore config, assets); commits `dc93f3b`, `1fe2363` |
| 2 | Supabase / identity / security verification (Phase 2) | IMPLEMENTED · live checks BLOCKED | two-sided pairing only, HMAC grants, unlink; `identity_bridge_tests` 29 PASS; `supabase_activation_check` static PASS / live SKIP (supabase.co unreachable); commits `530237e` |
| 3 | Unified navigation + role dashboards (Phase 3) | TESTED | shared sidebar across Campus/Learning/Hubs, role cards; smoke checks; commit `44e4386` |
| 4 | School management completion (Phase 4) | TESTED | admissions state machine (terminal enrolled/rejected), lesson-plan approval (owner→leadership), timetables/calendar/grading/results/parents/HR/finance already live; `school_platform_tests` 32 PASS incl. Phase-4 flows; commit `44f3f2a` |
| 5 | Learning / Campus / Vision integration (Phase 5) | IMPLEMENTED | bridge + cross-nav + aura face sign-in (Phase 2/3 code); no separate commit needed |
| 6 | Android finish (Phase 6) | IMPLEMENTED · BUILD BLOCKED | regenerated icon/splash assets, `elimuvex://` BROWSABLE deep link, release signing via git-ignored `android/keystore.properties`, ELIMUVEX titles; `npm run android:sync` exit 0; **no APK/AAB built (no JDK/SDK)** — commands in INSTALL_GUIDE §2; commit `1fe2363` |
| 7 | Windows desktop (Phase 7, Tauri 2 evaluated) | IMPLEMENTED · BUILD BLOCKED | Tauri 2 chosen over Electron (rationale in `docs/DESKTOP_AND_APP_BUILDS.md`); full scaffold + icons + NSIS/MSI targets; `npx tauri build` fails HERE: `cargo: No such file or directory`; rustup/crates.io unreachable — user runs INSTALL_GUIDE §3; commit `765c8fb` |
| 8 | Linux desktop AppImage/DEB (Phase 8) | IMPLEMENTED · BUILD BLOCKED | same `src-tauri` scaffold, `--bundles appimage,deb`; system deps documented (webkit2gtk-4.1, rsvg2); commit `765c8fb` |
| 9 | macOS / iOS configuration only (Phase 9) | IMPLEMENTED · BUILD BLOCKED | macOS: Tauri bundle targets configured; iOS: `ios/` Capacitor Xcode project generated, bundle id `com.learnlive.app`, assets copied; **no Mac/Xcode here — nothing claimed built**; commit `765c8fb` |
| 10 | Offline + synchronisation (Phase 10) | TESTED | `offline-queue.js` (dedupe, replay, visible failed list), attendance optimistic concurrency (`expected_updated_at` → 409), queue UI + shared-device logout hygiene, `docs/OFFLINE_SYNC.md`; offline driver 14 PASS + conflict checks in `school_platform_tests` 32 PASS; commit `82ef461` |
| 11 | Security/privacy/a11y/perf review (Phase 11) | IMPLEMENTED (a11y PARTIAL) | `npm audit` 14 vulns (2 critical) → fixed → **0**; full 610-check battery green after fix; `docs/SECURITY_REVIEW.md`, `docs/REGULATORY_READINESS.md` (checklist ≠ compliance); commit `df34eea` |
| 12 | Release builds + guides (Phase 12) | IMPLEMENTED | `release/website/` (51 files, sha256 manifest), `docs/INSTALL_GUIDE.md`, `docs/PRODUCTION_READINESS.md`, this register; platform binaries BLOCKED by environment (see below) |
| — | Supabase activation (SQL + service key) | BLOCKED | needs user: run `docs/SUPABASE_SETUP_SQL.sql`, supply `SUPABASE_SERVICE_ROLE_KEY` (see `docs/SUPABASE_ACTIVATION.md`); sandbox cannot reach supabase.co |
| — | Live webhook / M-Pesa | BLOCKED | provider contract + network needed; callback path validated *mocked* only |
| — | Accessibility screen-reader/axe pass | BLOCKED | playwright downloads blocked in sandbox |
| — | Real device / emulator runs | BLOCKED | no JDK/SDK/KVM in sandbox |

## Latest executed battery (Phase 11, commit `df34eea`)

**610 PASS / 0 fail**: regression 189 · smoke 22 · security 79 · acceptance 76 · local-AI 104 · branding 65 · identity-bridge 29 · school-platform 32 · offline-queue 14 (node) · `npm run build` exit 0 · activation static PASS / live SKIP.

## Per-phase report (latest)

### Phase 12 — release & guides (this commit)
- **Inspected:** dist build, prior docs.
- **Implemented:** `release/website/` production build + sha256 manifest, `docs/INSTALL_GUIDE.md` (website/Android/Windows/Linux/macOS/iOS/server + troubleshooting), `docs/PRODUCTION_READINESS.md`, register overhaul.
- **Files:** `release/**`, `docs/INSTALL_GUIDE.md`, `docs/PRODUCTION_READINESS.md`, `docs/ELIMUVEX_RELEASE_REGISTER.md`.
- **Commit:** this one. **Tests:** full 610 battery re-run before report. **Builds produced:** website only (honest).
- **Regressions:** none. **User action:** run platform builds per INSTALL_GUIDE; enable RLS; complete regulatory owner actions.
- **Remaining:** everything marked BLOCKED above.

## Platform limitations (environment — not hidden)

- Arena sandbox network allowlist: github.com / codeload / api.github / registry.npmjs / pypi / files.pythonhosted only → **crates.io, rustup, supabase.co, gradle.org, dl.google.com unreachable**.
- No JDK, Android SDK, KVM/emulator, Xcode/macOS, Wine, Rust → Android/macOS/iOS/Windows/Linux binary builds cannot run here; all other work continues.
- Never claim a build/test that did not execute; live items marked LIVE VERIFIED only after real runs.

## Security invariants (never violate)

No secrets in VITE_/assets/GitHub/logs · RLS untouched except enable-only SQL already provided · `vault.key` never rotated · package ID `com.learnlive.app` unchanged · no force-push/history rewrite · additive reversible DB only · no paid external AI (local AI stays local) · no Owner Admin Console · never merge without explicit approval.
