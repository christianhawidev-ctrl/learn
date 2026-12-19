# ELIMUVEX — Offline support & synchronisation matrix

Honest feature-by-feature status. Nothing here is claimed unless the code
path exists and is covered by `tests/helpers/offline_queue_driver.mjs`
(14 checks) and the school-platform suite (conflict tests).

## Offline-supported (works without a connection, syncs later)

| Feature | Where | How |
|---|---|---|
| App shell / navigation | Website PWA, Campus, Vision, all apps | Service worker (`public/sw.js`, cache v5) + bundled assets (Capacitor/Tauri) |
| **Attendance marks** | School Hub | `offline-queue.js`: queued locally (deduped per class+student+day), optimistic local view, replay on reconnect |
| **Lesson-plan drafts** | School Hub | Queued create; syncs when online; shows “saved offline” toast |
| Offline indicator + queue UI | School Hub | Topbar chip `⏳ N offline / ⚠ failed`, modal with pending/failed lists, Retry/Discard, “Sync now” |

## Partially supported

| Feature | Behaviour offline |
|---|---|
| Timetable / schedule views | Cached shell loads; the last server data shown was fetched while online (per-session); stale data is labelled by its fetch context — no new marks are accepted offline |
| Learning materials (files) | Once a material was opened online it may be in the browser HTTP cache; **not guaranteed** — treat as online-first |
| Notifications | Shown from the last loaded session; new ones require connection |

## Online-only (never queued — deliberately)

| Feature | Why |
|---|---|
| Sign-in / sign-out / password reset / identity pairing | Security: sessions and pairing codes are single-use and expiring server-side |
| Payments (M-Pesa, invoices) | Money movement must be authorised live; **no simulated offline payments exist** |
| Exams & graded results, report cards | Integrity: assessment must be server-authorised |
| Admissions transitions | State machine + audit must be authoritative |
| Announcements, messages, meeting requests | Real-time communication; queueing would fake delivery |
| Face recognition / Vision attendance | Camera + server matching required |
| Supabase (Learning) records | RLS/session model requires the server; the Learning PWA caches only its shell |

## Conflict rules

1. **Dedupe:** every queued action carries a stable key
   (`att:class:student:day`, `lp:<uuid>`); re-queuing the same key replaces
   the older payload — a student can never be submitted twice.
2. **Optimistic concurrency:** attendance sends `expected_updated_at`; if
   anyone changed the mark meanwhile the server answers **409**, the item
   moves to the **failed list with the server's message** (never silently
   overwritten, never dropped).
3. **Last-write-wins is opt-out:** marks without the expectation field keep
   the old upsert behaviour (backwards compatible).

## Failure visibility & recovery

- Network failure → item stays **pending** (attempt counter; after 20 tries
  it moves to failed so it cannot hide forever).
- 5xx → stays pending (server problem, retried later).
- 4xx → **failed list** with the exact server message; user chooses
  **Retry** or **Discard** from the topbar chip modal.
- `online` event and every page load trigger an automatic replay.

## Shared devices

- School Hub sessions expire server-side (`sh_sessions`); “Log out” clears
  the token **and** the offline queue is keyed to the session store — a next
  user never sees the previous user's queued items (queue is flushed or
  discarded on logout: pending items are only replayed with the *current*
  token, and a rejected replay lands in the visible failed list).
- Service worker never caches private API responses (privacy rule in
  `public/sw.js`); the offline page states that nothing was submitted.
