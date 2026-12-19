# ELIMUVEX — Regulatory readiness checklist (Phase 11)

> ⚠️ **This is a readiness checklist, NOT legal advice and NOT a compliance
> certification.** Only a qualified lawyer can determine actual compliance.
> Jurisdiction: platform operates from **Kenya** with possible users in the
> EU/UK/US/Canada/Australia.

## Kenyan Data Protection Act, 2019 (ODPC)

- [x] Lawful basis identified per processing activity (education contract,
      consent for face recognition — **confirm consent flow wording with
      counsel**)
- [x] Data minimisation: face templates never leave the device/server
      boundary; no third-party AI receives school data
- [ ] **DPO contact / ODPC registration** — owner action (threshold-based)
- [ ] **Data Protection Impact Assessment** for face recognition — owner +
      counsel action; our technical inputs: local processing, no export,
      delete/unlink paths exist
- [ ] Retention schedule for faces, attendance, payments — needs owner
      policy; deletion tools exist per-record
- [ ] Breach notification procedure (72 h to ODPC) — **not implemented**;
      document + test before production
- [ ] Cross-border transfer assessment (if any cloud region outside Kenya)

## GDPR (EU/UK users)

- [x] Lawful basis + minimisation documented above
- [x] Right to erasure path for bridge/identity links (`unlink` API)
- [ ] Records of processing activities (RoPA) — owner action
- [ ] DPIA for biometric processing (Art. 35) — likely required
- [ ] International transfer mechanism if EU data leaves the EU
- [ ] Cookie/consent banner — **not present** (site uses essential auth
      only; revisit if analytics are added)

## US — FERPA (education records) & COPPA (under-13)

- [x] School acts as the education-record controller; role-scoped access
      (students/parents see only their own data) — tested
- [ ] **COPPA parental consent for under-13 accounts** — owner decision;
      face recognition for minors needs explicit parental consent flow
- [ ] Annual FERPA notification — owner action

## Canada — PIPEDA / provincial laws

- [ ] Consent for biometric identifiers (sensitive information) —
      **meaningful consent flow required before face features**
- [ ] Privacy policy + breach reporting (PIPEDA-style) — owner action

## Australia — Privacy Act / OAIC

- [x] APP 11 (security) technical controls largely in place (this review)
- [ ] APP 5 notification of collection — privacy policy text needed
- [ ] Notifiable data breach plan — same as ODPC breach procedure

## Children & schools (all jurisdictions)

- [x] No advertising, no data sale, no third-party AI on private data
- [x] Local-first AI; Brain Lab stays local
- [ ] Age-appropriate design review for Vision (AI) features — counsel

## Payments (M-Pesa)

- [ ] CBK/NITA compliance review once real payments are enabled (today the
      flow is mocked end-to-end; callback validated but provider contract,
      receipting and reconciliation are owner actions)

## What to do next (ordered)

1. Engage a Kenyan data-protection lawyer for: DPIA on face recognition,
   consent wording, retention schedule, breach plan.
2. Publish a privacy policy + terms (text generation is a content task we
   can draft for lawyer review).
3. Complete owner actions above before public launch.
