# ELIMUVEX — Security & Privacy Review (Phase 11)

Scope: multi-tenant school platform (website, School Hub, AuraScan, Campus,
Vision, Learning PWA, Android/iOS/desktop wrappers) plus AI/edge features.
**Automated evidence only where tests exist; real-device/live checks are
labelled. This review is not a legal certification.**

## 1. Authentication & identity — ✅ verified

| Control | Evidence |
|---|---|
| Password reset single-use + short expiry + **generic response** | `learn_live_security` checks |
| Rate limiting per reset attempt + IP (1/10 min) | `reset_limit.py` + security suite |
| Session invalidation on password change; login sessions expire (24 h) | security suite |
| Face sign-in is **server-side, threshold-based, never "best match"**; 429 + generic message; never returns stored face data | `aura/auth.py`, security suite |
| Face images never leave the building (local disk `data/faces/`, `data/images/`, `data/candidates/`) — **locality claim documented, not live-verified** | repo layout + docs |
| Learning/HUB bridge: two-sided pairing only, no email auto-link; grants HMAC-signed, expiring, single-use; unlink = unlink | `identity_bridge_tests` 29 checks |
| Auth failures never leak stack traces in production | `main.py` handlers |
| JWT/JWK: only **public keys** are public; private keys never served; secret never in `src/`, `static/`, docs, screenshots | security suite + secret scan |

## 2. Multi-school isolation — ✅ verified

79-check suite (`learn_live_security`): cross-school dashboard 403, class
404, student visibility, parent view, login as the right tenant, SQL safety
(`FOR UPDATE`, injection attempts), teacher cross-class 403, audit access.
**RLS on the Supabase Learning side is configured in-app but the
enable-RLS SQL is intentionally left to the owner** — pending user action
(documented in the register).

## 3. Authorisation / IDOR / privilege escalation — ✅ verified

- Hub: `school_user`/`school_token`; permissions map (attendance, report
  cards, payments, audit, manage_users…) enforced per route; student/parent
  scoping in SQL (own classes / own child).
- Admission & lesson-plan state machines enforce role transitions (Phase 4
  suite); self-approve blocked; terminal states locked.
- AuraScan: role checks before every mutation; assembly/admin routes check
  admin; `/api/users`/`/me` never return password hashes or face paths.
- Registration is invite-only (security suite check).

## 4. Injection (SQL / XSS / command / template) — ✅ verified

- SQL safety check forbids dangerous patterns; parameterised queries used
  throughout (no f-string user data in SQL — reviewed in Phase 2).
- React default-escapes; School Hub escapes every dynamic value (`esc()`),
  including queue modal content; no `innerHTML` with untrusted data.
- No shell execution with user input; face pipeline uses file paths built
  from server-generated ids only.

## 5. CSRF / SSRF / request smuggling — ✅ verified

- State-changing routes require `Authorization`/`X-Auth-Token` headers
  (not cookies) → classic CSRF does not apply; CORS restricted.
- No user-controlled outbound URLs except admin-configured webhook
  (`LEARNLIVE_CALLBACK`) — documented, not user-settable.
- **No webhooks test in this repo** (flagged in the original Phase 1 audit
  as an acceptable limitation, not a silent gap).

## 6. File uploads — ✅ verified (server)

Material/announcement uploads: size limit, extension allow-list, private
paths, permission checks (Phase 3 additions). **No storage-quota test yet**
— listed as remaining.

## 7. API security — ✅ verified

- Internal API token (`X-Auth-Token` / Bearer) compared with
  `hmac.compare_digest`; service-role key **server-side only**
  (`api/auth.js` via env), never in `VITE_`, assets, Git, logs.
- Rate-limited auth endpoints; generic auth errors; per-school token
  separation (`school_hub_token` per tenant).
- Payments: M-Pesa callback validates STK result codes before creating
  anything (mocked, flagged for live re-test when payment is enabled).

## 8. Passwords — ✅ verified

Argon2id (default params), pepper in keyring (with documented fallback
warning), no plaintext storage anywhere (security suite greps it), PEP-668
venv isolation for tooling.

## 9. Privacy / data protection — ✅ design + documented gaps

- No private school data sent to third-party AI (only optional free-tier
  web-LLM, disabled by default); local inference default.
- Learning PWA shell-caches only; API responses never cached by the
  service worker; offline page states nothing was submitted.
- Shared-device hygiene: Hub logout clears tokens **and offline queues**
  (Phase 10).
- Face templates: not exported anywhere; unlink deletes bridge rows
  (faces themselves follow the school's retention policy — owner action).

## 10. Vulnerability management — ✅ this session

`npm audit`: **14 vulnerabilities (2 critical, 4 high, 8 moderate)** found
(vite, cross-spawn, react-router, zod, ws, semver, minimatch,
typescript-eslint) → `npm audit fix` → **0 vulnerabilities**, lockfile-only
change, full 610-check battery re-run green afterwards. Python deps:
fastapi/starlette/uvicorn recent; no known-CVE scan tool available offline
(apt/pip-audit network limited) — **stated limitation**.

## 11. Logging, audit & backups — ✅ verified

Audit trail on every Hub mutation (actor, action, target, timestamp);
`/audit` permission-gated; structured JSON logs without secrets; SQL
backups exist for prior migrations (register); **live backup rotation
unverified in sandbox**.

## 12. AI-specific risks — ✅ local-only design + remaining work

Prompt-injection and bias testing were **not** run (register item,
honest gap). Mitigations present: no autonomous destructive actions, no
external training of private data, human confirmation gates (attendance
approval, admission decisions), tool access limited to read-only school
data by permission. **Must be tested before any public AI launch.**

## 13. Accessibility (partial — honest status)

- Semantic landmarks and `aria-label`s exist on primary controls; the
  learning hub uses real `<table>` markup; focus outlines defined.
- **Gaps:** no automated axe/Lighthouse run (playwright download blocked),
  no screen-reader pass, colour-contrast not audited, no reduced-motion
  variants for some charts. Marked **PARTIAL** in the register.

## 14. Performance (measured here)

- Website production build: ~5.7 MB total, main chunk 588 KB (gzip
  ~150 KB); code-splitting active (Landing/Auth/… separate chunks); chunk
  size warning present — acceptable, documented.
- School Hub: single page + lazy-ish module loads; attendance list capped
  at 100 rows server-side.
- Vision: native numpy/BLAS + optional ONNX; WebAssembly fallback is
  **untested on low-end devices** (real-device item).

## Residual risks (owner actions)

1. Enable Supabase RLS (SQL provided in the register) — pending owner run.
2. Webhook integration test when a real provider is chosen — pending.
3. AI prompt-injection/bias test suite before public AI rollout.
4. Screen-reader + contrast accessibility pass.
5. Live M-Pesa re-test (payment is mocked today).
6. Backup rotation + restore drill on the production server.
