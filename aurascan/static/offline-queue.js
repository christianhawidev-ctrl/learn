/* ELIMUVEX offline queue (School Hub) — Phase 10.
 *
 * Queues PERMITTED offline actions (attendance marks, lesson-plan drafts)
 * when the network is unavailable, deduplicates them by key (no duplicate
 * submissions), replays them when connectivity returns, and keeps failed
 * items VISIBLE and recoverable (server rejections such as conflicts are
 * never silently dropped).
 *
 * Pure logic with injected storage/fetch so it can be unit-tested offline
 * (tests/helpers/offline_queue_driver.mjs). Not used for: payments, auth,
 * identity pairing, or anything the server must authorise in real time.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.ELIMUVEXQueue = factory();
})(typeof self !== 'undefined' ? self : (typeof globalThis !== 'undefined' ? globalThis : {}), function () {
  const PENDING_KEY = 'elimuvex_offline_queue_v1';
  const FAILED_KEY = 'elimuvex_offline_failed_v1';
  const MAX_ATTEMPTS = 20;

  function makeQueue(opts) {
    const storage = opts.storage || (typeof localStorage !== 'undefined' ? localStorage : null);
    const now = opts.now || (() => Date.now());

    function read(key) {
      try { return JSON.parse(storage.getItem(key) || '[]'); } catch { return []; }
    }
    function write(key, list) { storage.setItem(key, JSON.stringify(list)); }

    function pending() { return read(PENDING_KEY); }
    function failed() { return read(FAILED_KEY); }

    function enqueue(item) {
      if (!item || !item.key || !item.url || !item.method) throw new Error('queue item missing key/url/method');
      const list = pending();
      const idx = list.findIndex((x) => x.key === item.key);
      const entry = {
        key: item.key, method: item.method, url: item.url,
        body: item.body === undefined ? null : item.body,
        meta: item.meta || {}, attempts: 0, queued_at: now(),
      };
      // Dedupe by key: a newer mark for the same record REPLACES the queued
      // one (prevents duplicate/conflicting submissions).
      if (idx >= 0) { entry.attempts = list[idx].attempts; list[idx] = entry; }
      else list.push(entry);
      if (list.length > 200) list.splice(0, list.length - 200);
      write(PENDING_KEY, list);
      return entry;
    }

    function discard(key) {
      write(PENDING_KEY, pending().filter((x) => x.key !== key));
    }

    function moveToFailed(entry, message) {
      const list = failed().filter((x) => x.key !== entry.key);
      list.push({ ...entry, failed_at: now(), error: String(message || 'Rejected by server') });
      write(FAILED_KEY, list.slice(-50));
      write(PENDING_KEY, pending().filter((x) => x.key !== entry.key));
    }

    function retryFailed(key) {
      const list = failed();
      const i = list.findIndex((x) => x.key === key);
      if (i < 0) return null;
      const entry = list[i];
      list.splice(i, 1);
      write(FAILED_KEY, list);
      return enqueue(entry);
    }

    function discardFailed(key) {
      write(FAILED_KEY, failed().filter((x) => x.key !== key));
    }

    // Replay pending items in order. Returns {synced, kept, failed} where
    // kept = still offline (network error), failed = server rejected.
    async function flush(doFetch) {
      const list = pending();
      const results = { synced: 0, kept: 0, failed: 0, errors: [] };
      for (const entry of list) {
        let resp;
        try {
          resp = await doFetch(entry);
        } catch (e) {
          // Network-level failure: keep queued, count the attempt.
          entry.attempts = (entry.attempts || 0) + 1;
          if (entry.attempts >= MAX_ATTEMPTS) {
            moveToFailed(entry, 'Kept failing while offline — moved to failed list');
            results.failed += 1;
          } else {
            const remaining = pending().map((x) => (x.key === entry.key ? entry : x));
            write(PENDING_KEY, remaining);
            results.kept += 1;
          }
          break; // still offline — stop trying the rest
        }
        if (resp && resp.status >= 200 && resp.status < 300) {
          write(PENDING_KEY, pending().filter((x) => x.key !== entry.key));
          results.synced += 1;
        } else if (resp && resp.status >= 500) {
          // Server problem: keep and retry later.
          results.kept += 1;
        } else {
          // 4xx = real rejection (validation/conflict/permission): visible failure.
          let msg = 'Rejected by server';
          try { const d = await resp.json(); msg = d.detail || d.error || msg; } catch { /* noop */ }
          moveToFailed(entry, msg);
          results.failed += 1;
          results.errors.push(msg);
        }
      }
      return results;
    }

    return { enqueue, pending, failed, discard, retryFailed, discardFailed, flush };
  }

  return { makeQueue, PENDING_KEY, FAILED_KEY };
});
